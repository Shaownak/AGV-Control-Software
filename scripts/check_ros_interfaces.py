"""Static syntax check of a ROS 2 interface package (.msg/.srv/.action), runnable without ROS.

It catches the mistakes that would otherwise only show up in `colcon build` inside Docker:
bad field/constant names, unknown types, local types that do not exist, missing package.xml
dependencies, wrong section counts in .srv/.action, and interface files missing from CMakeLists.txt.

Usage: python scripts/check_ros_interfaces.py robot/agv_interfaces
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PRIMITIVES = {
    "bool", "byte", "char", "float32", "float64", "int8", "uint8", "int16", "uint16",
    "int32", "uint32", "int64", "uint64", "string", "wstring",
}
FIELD_RE = re.compile(r"^[a-z]([a-z0-9_]*[a-z0-9])?$")
CONST_RE = re.compile(r"^[A-Z]([A-Z0-9_]*[A-Z0-9])?$")
TYPE_RE = re.compile(
    r"^(?:(?P<pkg>[a-z][a-z0-9_]*)/)?(?P<name>[A-Za-z][A-Za-z0-9]*)"
    r"(?P<bound><=\d+)?(?P<array>\[(?:<=)?\d*\])?$"
)
INTERFACE_NAME_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")
CONST_LINE_RE = re.compile(r"^(?P<type>\S+)\s+(?P<name>[A-Za-z0-9_]+)\s*=\s*(?P<value>\S.*)$")
SECTIONS = {".msg": 1, ".srv": 2, ".action": 3}


def _deps(package_xml: Path) -> set[str]:
    root = ET.parse(package_xml).getroot()
    tags = ("depend", "build_depend", "exec_depend")
    return {e.text.strip() for t in tags for e in root.iter(t) if e.text}


def check_line(line: str, local: set[str], deps: set[str], pkg_name: str) -> str | None:
    text = line.split("#", 1)[0].strip()
    if not text:
        return None
    const = CONST_LINE_RE.match(text)
    if const:
        typ, name = const["type"], const["name"]
        if typ not in PRIMITIVES:
            return f"constant {name!r} must have a primitive type, got {typ!r}"
        if not CONST_RE.match(name):
            return f"constant name {name!r} must be UPPER_CASE"
        return None
    parts = text.split()
    if len(parts) < 2:
        return f"cannot parse {text!r}"
    typ, name = parts[0], parts[1]
    m = TYPE_RE.match(typ)
    if not m:
        return f"bad type {typ!r}"
    base, pkg = m["name"], m["pkg"]
    if pkg is None:
        if base not in PRIMITIVES and base not in local:
            return f"unknown local type {base!r}"
        if m["bound"] and base not in ("string", "wstring"):
            return f"bounded type {typ!r} is only valid for strings"
    elif pkg != pkg_name and pkg not in deps:
        return f"package {pkg!r} used but not declared in package.xml"
    if not FIELD_RE.match(name) or "__" in name:
        return f"field name {name!r} must be lower_snake_case"
    return None


def check_package(pkg_dir: Path) -> list[str]:
    errors: list[str] = []
    package_xml = pkg_dir / "package.xml"
    cmake = pkg_dir / "CMakeLists.txt"
    if not package_xml.exists() or not cmake.exists():
        return [f"{pkg_dir}: package.xml and CMakeLists.txt are required"]
    pkg_name = ET.parse(package_xml).getroot().findtext("name", "").strip()
    deps = _deps(package_xml)
    cmake_text = cmake.read_text(encoding="utf-8")
    files = sorted(p for ext in SECTIONS for p in pkg_dir.glob(f"*/*{ext}"))
    local = {p.stem for p in files if p.suffix == ".msg"}
    if not files:
        errors.append(f"{pkg_dir}: no interface files")
    for path in files:
        rel = path.relative_to(pkg_dir).as_posix()
        if not INTERFACE_NAME_RE.match(path.stem):
            errors.append(f"{rel}: interface name must be CamelCase")
        if f'"{rel}"' not in cmake_text:
            errors.append(f"{rel}: not listed in CMakeLists.txt")
        lines = path.read_text(encoding="utf-8").splitlines()
        sections = 1 + sum(1 for ln in lines if ln.strip() == "---")
        if sections != SECTIONS[path.suffix]:
            errors.append(f"{rel}: expected {SECTIONS[path.suffix]} section(s), found {sections}")
        seen: set[str] = set()
        for no, line in enumerate(lines, 1):
            if line.strip() == "---":
                seen = set()
                continue
            err = check_line(line, local, deps, pkg_name)
            if err:
                errors.append(f"{rel}:{no}: {err}")
                continue
            text = line.split("#", 1)[0].strip()
            if text:
                const = CONST_LINE_RE.match(text)
                ident = const["name"] if const else text.split()[1]
                if ident in seen:
                    errors.append(f"{rel}:{no}: duplicate name {ident!r}")
                seen.add(ident)
    for match in re.findall(r'"((?:msg|srv|action)/[A-Za-z0-9]+\.(?:msg|srv|action))"', cmake_text):
        if not (pkg_dir / match).exists():
            errors.append(f"CMakeLists.txt lists missing file {match}")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    pkg_dir = Path(argv[0])
    errors = check_package(pkg_dir)
    for e in errors:
        print(f"ERROR {e}", file=sys.stderr)
    count = sum(1 for ext in SECTIONS for _ in pkg_dir.glob(f"*/*{ext}"))
    print(f"{pkg_dir}: {count} interface files, {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
