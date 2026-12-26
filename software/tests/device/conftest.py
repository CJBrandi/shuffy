"""Tests of the installed shuffy on a started Raspberry Pi OS.

They install and remove it, and run as root. So only on a system that is thrown away afterwards: a card or
a virtual machine, and SHUFFY_THROWAWAY=1. Otherwise they are left out. The pins are pretended (pins/lgpio.py).
"""

import hashlib
import os
import subprocess
import time
from pathlib import Path

import pytest

if os.environ.get("SHUFFY_IMAGE_AT"):
    collect_ignore_glob = ["test_[0-9]*.py", "test_image_started.py"]
elif os.environ.get("SHUFFY_THROWAWAY") == "image":
    collect_ignore_glob = ["test_[0-9]*.py", "test_image.py"]
elif os.environ.get("SHUFFY_THROWAWAY") == "1":
    collect_ignore_glob = ["test_image*.py"]
else:
    collect_ignore_glob = ["test_*.py"]

SOFTWARE = Path(__file__).parents[2]
BUTTON = Path("/run/shuffy-test/button")


def run(*args, check=True, timeout=60, **options):
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=timeout, **options).stdout


def until(condition, seconds=10.0, what="it did not happen"):
    end = time.monotonic() + seconds
    while not (result := condition()):
        assert time.monotonic() < end, what
        time.sleep(0.05)
    return result


def install(**env):
    return subprocess.run(["sh", str(SOFTWARE / "install.sh")], env={**os.environ, **env}, capture_output=True, text=True, timeout=400)


def picture():
    """Every file of the system that is not data, and what each service does at the start."""
    files = {}
    for place in ("/etc", "/usr/local", "/usr/lib/systemd", "/opt", "/boot/firmware", "/var/lib/shuffy-setup"):
        for p in sorted(Path(place).rglob("*")):
            if str(p) == "/etc/resolv.conf" or str(p).startswith("/etc/rc"):    # written by the network; links for a start without systemd
                continue
            info = p.lstat()
            what = os.path.realpath(p) if p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""
            files[str(p)] = (oct(info.st_mode), info.st_uid, info.st_gid, what)
    units = dict(line.split()[:2] for line in run("systemctl", "list-unit-files", "--no-legend", "--no-pager").splitlines() if ".mount" not in line)
    return files, units


def differences(a: dict, b: dict) -> dict:
    return {k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


@pytest.fixture(scope="session")
def before():
    """The system before shuffy. The tests use the first installation, so this comes first."""
    assert not Path("/opt/shuffy").exists(), "shuffy is installed already"
    run("systemctl", "daemon-reload")
    return picture()


@pytest.fixture(scope="session")
def installed(before):
    result = install()
    assert result.returncode == 0, result.stdout + result.stderr
    return result


@pytest.fixture(scope="session")
def shuffy(installed):
    """It is running, with pretended pins."""
    folder = Path("/run/systemd/system/shuffy.service.d")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test.conf").write_text(f"[Service]\nEnvironment=PYTHONPATH=/opt/shuffy/current:{SOFTWARE / 'tests/device/pins'}\n")
    BUTTON.parent.mkdir(exist_ok=True)
    BUTTON.write_text("0")
    run("systemctl", "daemon-reload")
    run("systemctl", "start", "shuffy")
    until(lambda: "shuffy is running" in run("shuffy", "status", check=False), 20, "shuffy did not start")
    yield
    run("systemctl", "stop", "shuffy", check=False)     # it may be uninstalled by now
