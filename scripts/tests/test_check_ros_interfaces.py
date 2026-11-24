import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_ros_interfaces import check_package  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

PACKAGE_XML = """<?xml version="1.0"?>
<package format="3"><name>demo_if</name><depend>std_msgs</depend></package>
"""


def make_pkg(tmp_path: Path, files: dict[str, str]) -> Path:
    (tmp_path / "package.xml").write_text(PACKAGE_XML)
    listed = "\n".join(f'  "{name}"' for name in files)
    (tmp_path / "CMakeLists.txt").write_text(f"rosidl_generate_interfaces(x\n{listed}\n)\n")
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def test_real_package_is_clean() -> None:
    assert check_package(REPO / "robot" / "agv_interfaces") == []


def test_valid_minimal(tmp_path: Path) -> None:
    pkg = make_pkg(tmp_path, {
        "msg/Foo.msg": "uint8 A_B=1\nstd_msgs/Header header\nfloat32[2] v\nstring<=10 s\nBar[] bars\n",
        "msg/Bar.msg": "int32 x 5  # default value\n",
        "srv/Do.srv": "Foo foo\n---\nbool ok\n",
    })
    assert check_package(pkg) == []


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("uint8 badConst=1\n", "UPPER_CASE"),
        ("float32 BadField\n", "lower_snake_case"),
        ("float32 bad__field\n", "lower_snake_case"),
        ("Missing thing\n", "unknown local type"),
        ("nav_msgs/Odometry odom\n", "not declared"),
        ("std_msgs/Header CONST=1\n", "primitive type"),
        ("uint8 a\nuint8 a\n", "duplicate"),
        ("int32<=5 a\n", "only valid for strings"),
    ],
)
def test_errors_detected(tmp_path: Path, text: str, needle: str) -> None:
    errors = check_package(make_pkg(tmp_path, {"msg/Foo.msg": text}))
    assert any(needle in e for e in errors), errors


def test_section_counts(tmp_path: Path) -> None:
    errors = check_package(make_pkg(tmp_path, {"srv/Do.srv": "bool a\n", "action/Act.action": "bool a\n---\nbool b\n"}))
    assert sum("section" in e for e in errors) == 2


def test_cmake_listing(tmp_path: Path) -> None:
    pkg = make_pkg(tmp_path, {"msg/Foo.msg": "bool a\n"})
    (pkg / "msg" / "Extra.msg").write_text("bool b\n")
    (pkg / "CMakeLists.txt").write_text('rosidl_generate_interfaces(x\n "msg/Foo.msg"\n "msg/Gone.msg"\n)\n')
    errors = check_package(pkg)
    assert any("Extra.msg: not listed" in e for e in errors)
    assert any("missing file msg/Gone.msg" in e for e in errors)
