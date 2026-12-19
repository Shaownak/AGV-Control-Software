"""P4.3 Pi scripts: setup.sh dry run (argument checks, planned steps), backup.sh + restore.sh round trip in temp
folders (no docker). Needs bash (Git Bash on Windows, any Linux); skipped otherwise."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PI = ROOT / "deploy" / "pi"


def _find_bash() -> str | None:
    """A real bash: on Windows Git's (System32\bash.exe is the WSL launcher, maybe without a distro)."""
    import os

    if os.name == "nt":
        git = shutil.which("git")
        if git:
            base = Path(git).resolve().parent.parent
            for cand in (base / "bin" / "bash.exe", base / "usr" / "bin" / "bash.exe"):
                if cand.exists():
                    return str(cand)
        found = shutil.which("bash")
        return found if found and "system32" not in found.lower() else None
    return shutil.which("bash")


BASH = _find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def posix(p: Path) -> str:
    """Path as bash sees it (Git Bash on Windows: /c/..., or GNU tar takes "C:" for a remote host)."""
    s = p.as_posix()
    if len(s) > 1 and s[1] == ":":
        return f"/{s[0].lower()}{s[2:]}"
    return s


def bash(script: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    import os

    full_env = {**os.environ, **(env or {})}
    return subprocess.run([BASH or "bash", script.as_posix(), *args], capture_output=True, text=True, env=full_env,
                          timeout=120, check=False)


def test_setup_dry_run_plans_every_step() -> None:
    r = bash(PI / "setup.sh", "--agv-id", "3", "--image-tar", "img.tar", "--pc-ntp", "10.0.0.2",
             "--hailort-deb", "hailort.deb", "--dry-run")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    for step in ("docker-compose-plugin", "99-fcs-agv.rules", "dtparam=pciex1_gen=3", "dtparam=watchdog=on",
                 "fcs-watchdog.conf", "hailort.deb", "/etc/chrony/conf.d/fcs.conf", "/opt/fcs/.env",
                 "docker load -i img.tar", "up -d"):
        assert step in out, f"{step!r} missing from the plan:\n{out}"
    assert "reboot needed" in r.stderr


@pytest.mark.parametrize("args", [[], ["--agv-id", "0"], ["--agv-id", "3", "--nav-mode", "fly"]])
def test_setup_refuses_bad_arguments(args: list[str]) -> None:
    r = bash(PI / "setup.sh", *args, "--dry-run")
    assert r.returncode != 0 and "ERROR" in r.stderr


@pytest.mark.parametrize("lidar", ["true", "false"])
def test_setup_testbot_lidar_choice(lidar: str) -> None:
    r = bash(PI / "setup.sh", "--agv-id", "1", "--robot-type", "testbot", "--lidar", lidar, "--dry-run")
    assert r.returncode == 0, r.stderr
    assert f"test bot LiDAR: {lidar}" in r.stdout


def test_setup_agv_cannot_drop_its_lidar() -> None:
    r = bash(PI / "setup.sh", "--agv-id", "1", "--lidar", "false", "--dry-run")
    assert r.returncode != 0 and "only for the test bot" in r.stderr


def test_usb_devices_come_from_the_live_dev() -> None:
    """A device listed under `devices:` is frozen at start and lost after a USB drop (it returns as another ttyUSB)."""
    text = (ROOT / "robot" / "docker" / "pi.compose.yaml").read_text(encoding="utf-8")
    assert "- /dev:/dev\n" in text
    for major in (81, 166, 188):
        assert f'"c {major}:* rmw"' in text
    assert "/dev/agv_lidar:/dev" not in text and "/dev/agv_mega:/dev" not in text


def test_setup_leaves_a_missing_hailo_out_of_a_valid_compose_file(tmp_path: Path) -> None:
    """Compose refuses an empty `devices:`, so the whole key must go (USB devices are not listed at all)."""
    import re

    compose = tmp_path / "pi.compose.yaml"
    shutil.copy(ROOT / "robot" / "docker" / "pi.compose.yaml", compose)
    assert re.search(r"^    devices:", compose.read_text(encoding="utf-8"), re.MULTILINE)
    sed = next(line.strip() for line in (PI / "setup.sh").read_text(encoding="utf-8").splitlines()
               if line.strip().startswith("run sed") and "devices" in line)
    script = tmp_path / "s.sh"
    loop = 'for dev in /dev/agv_rs485 /dev/video2 /dev/hailo0; do\n' + sed.removeprefix("run ") + "\ndone\n"
    script.write_text(loop, encoding="utf-8", newline="\n")
    r = bash(script, env={"OPT": posix(tmp_path)})
    assert r.returncode == 0, r.stderr
    assert not re.search(r"^\s*devices:", compose.read_text(encoding="utf-8"), re.MULTILINE)


def test_entrypoint_reads_per_robot_launch_arguments(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "launch_args").write_text(
        "# measured\nlidar_x_m:=0.11  # ahead\n\nlidar_z_m:=0.18 track_m:=0.255\n", encoding="utf-8")
    entry = (ROOT / "robot" / "docker" / "pi_entrypoint.sh").read_text(encoding="utf-8")
    script = tmp_path / "entry.sh"  # without ROS: no setup files, print the command instead of running it
    lines = [line for line in entry.splitlines() if not line.startswith("source ")]
    script.write_text("\n".join(lines).replace("exec ros2 launch", "echo ros2 launch"), encoding="utf-8", newline="\n")
    r = bash(script, "launch", "extra:=1", env={"FCS_DATA": posix(tmp_path), "AGV_ID": "1", "NAV_MODE": "auto", "MAP_YAML": ""})
    first = r.stdout.splitlines()[0]
    assert first.endswith("lidar_x_m:=0.11 lidar_z_m:=0.18 track_m:=0.255 extra:=1"), r.stdout + r.stderr


def test_backup_and_restore_round_trip(tmp_path: Path) -> None:
    data, opt, out = tmp_path / "data", tmp_path / "opt", tmp_path / "out"
    (data / "config").mkdir(parents=True)
    (data / "journal").mkdir()
    (data / "config" / "roster.json").write_text('{"v": 1}', encoding="utf-8")
    (data / "journal" / "seg_000000000001.jsonl").write_text("{}\n", encoding="utf-8")
    opt.mkdir()
    (opt / ".env").write_text("AGV_ID=7\n", encoding="utf-8")
    env = {"FCS_DATA": posix(data), "FCS_OPT": posix(opt)}
    r = bash(PI / "backup.sh", posix(out), env=env)
    assert r.returncode == 0, r.stderr
    (archive,) = out.glob("agv_7_*.tar.gz")
    assert (out / (archive.name + ".sha256")).exists()

    (data / "config" / "roster.json").write_text('{"v": 2}', encoding="utf-8")  # changed after the backup
    r = bash(PI / "restore.sh", posix(archive), env=env)
    assert r.returncode == 0, r.stderr
    assert (data / "config" / "roster.json").read_text(encoding="utf-8") == '{"v": 1}'
    assert not (data / "journal").exists()  # journal not in a default backup (the PC holds the upload)
    (kept,) = tmp_path.glob("data.pre-restore-*")
    assert (kept / "config" / "roster.json").read_text(encoding="utf-8") == '{"v": 2}'

    bad = tmp_path / "bad.tar.gz"
    bad.write_bytes(archive.read_bytes()[:-20] + b"x" * 20)
    (tmp_path / "bad.tar.gz.sha256").write_text((out / (archive.name + ".sha256")).read_text().replace(
        archive.name, "bad.tar.gz"), encoding="utf-8")
    assert bash(PI / "restore.sh", posix(bad), env=env).returncode != 0
