import subprocess
import zipfile
from pathlib import Path

import pytest

from shuffy_emulator import firmware, paths

SOFTWARE = Path(__file__).resolve().parents[2] / "software"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "FIRMWARE", tmp_path / "home" / "firmware")


def make(folder, exec_start="/opt/shuffy/venv/bin/python -m shuffy.app", extra=""):
    (folder / "shuffy").mkdir(parents=True)
    (folder / "shuffy" / "__init__.py").write_text("")
    (folder / "shuffy" / "app.py").write_text(extra)
    unit = folder / firmware.UNIT
    unit.parent.mkdir(parents=True)
    unit.write_text(f"[Service]\nExecStart={exec_start}\nRestart=on-failure\nWatchdogSec=20\n")
    return folder


def test_todays_firmware():
    name = firmware.install(str(SOFTWARE))
    root = paths.FIRMWARE / name
    s = firmware.read_service(root)
    assert s.module in (firmware.PLAYER, firmware.OS)
    assert (s.restart, s.restart_s, s.watchdog_s, s.stop_s) == (True, 2, 20, 15)
    assert firmware.read_config((root / "config.txt").read_text()) == firmware.Pins(True, True, True)
    assert firmware.install(str(SOFTWARE)) == name and firmware.versions() == [name]
    assert not list(root.rglob("__pycache__"))
    assert firmware.find(name[:4]) == name


def test_changed_firmware_is_another_version(tmp_path):
    folder = make(tmp_path / "fw")
    a = firmware.install(str(folder))
    (folder / "shuffy" / "app.py").write_text("x = 1")
    b = firmware.install(str(folder))
    assert a != b and set(firmware.versions()) == {a, b}
    with pytest.raises(firmware.FirmwareError, match="2 versions"):
        firmware.find("fw")


def test_git_version():
    head = subprocess.run(["git", "-C", str(paths.REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert firmware.install("git:HEAD") == f"HEAD-{head}"
    for bad in ("git:", "git:--help", "git:no-such-version"):
        with pytest.raises(firmware.FirmwareError):
            firmware.install(bad)


def test_zip_with_a_folder_around_it(tmp_path):
    make(tmp_path / "shuffy-main" / "software")
    with zipfile.ZipFile(tmp_path / "v2.zip", "w") as z:
        for p in (tmp_path / "shuffy-main").rglob("*"):
            z.write(p, p.relative_to(tmp_path))
    assert firmware.install(str(tmp_path / "v2.zip")).startswith("v2-")


@pytest.mark.parametrize("name", ["../evil.py", "/tmp/evil-shuffy.py"])
def test_zip_that_writes_elsewhere(tmp_path, name):
    with zipfile.ZipFile(tmp_path / "bad.zip", "w") as z:
        z.writestr(name, "x")
    with pytest.raises(firmware.FirmwareError, match="outside"):
        firmware.install(str(tmp_path / "bad.zip"))


def test_broken_ones_are_refused(tmp_path):
    (tmp_path / "junk.zip").write_bytes(b"not a zip")
    (tmp_path / "empty").mkdir()
    make(tmp_path / "gone", "/x/python -m shuffy.nothere")
    make(tmp_path / "other", "/usr/bin/bash run.sh")
    for bad in ("junk.zip", "empty", "gone", "other", "missing"):
        with pytest.raises(firmware.FirmwareError):
            firmware.install(str(tmp_path / bad))
    assert firmware.versions() == []


@pytest.mark.parametrize("text,latch", [
    ("[all]\ngpio=24=op,dh\n", True), ("gpio=24=op,dl", False), ("", False), ("# gpio=24=op,dh", False),
    ("[pi4]\ngpio=24=op,dh", False), ("[pi4]\nx\n[all]\ngpio=5,24=op,dh # hold", True), ("gpio=24=ip", False)])
def test_latch_in_config(text, latch):
    assert firmware.read_config(text).latch is latch
