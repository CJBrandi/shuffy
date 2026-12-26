"""The finished SD card image, not started: SHUFFY_IMAGE_AT=<where it is mounted> SHUFFY_IMAGE_DISK=<the file or disk>, as root."""

import os
import re
import subprocess
from pathlib import Path

AT, DISK = Path(os.environ.get("SHUFFY_IMAGE_AT", "/")), os.environ.get("SHUFFY_IMAGE_DISK", "")


def read(path):
    return (AT / path).read_text()


def test_partitions_and_start_line():
    table = subprocess.run(["sfdisk", "-d", DISK], capture_output=True, text=True, check=True).stdout
    assert len(re.findall(r"type=", table)) == 2
    disk = re.search(r"label-id: 0x(\w+)", table)[1]
    words = read("boot/firmware/cmdline.txt").split()
    assert f"root=PARTUUID={disk}-02" in words and "resize" in words and read("boot/firmware/cmdline.txt").count("\n") <= 1
    assert f"PARTUUID={disk}-02" in read("etc/fstab")
    config = read("boot/firmware/config.txt")
    assert "gpio=24=op,dh" in config and "dtoverlay=hifiberry-dac" in config
    free = os.statvfs(AT)
    assert free.f_bavail * free.f_frsize > 150e6        # if the enlarging ever fails, it still starts


def test_no_secrets_and_no_identity():
    assert not list((AT / "etc/ssh").glob("ssh_host_*")) and read("etc/machine-id").strip() in ("", "uninitialized")
    for line in read("etc/shadow").splitlines():
        assert line.split(":")[1][:1] in ("!", "*"), "a user has a password"
    wants = AT / "etc/systemd/system/multi-user.target.wants"
    assert not (wants / "ssh.service").is_symlink() and (wants / "shuffy.service").is_symlink()
    assert (AT / "etc/systemd/system/cloud-final.service.wants/shuffy-first-start.service").is_symlink()
    for place in ("root", "home/pi", "tmp", "var/tmp"):
        assert {p.name for p in (AT / place).iterdir()} <= {".bashrc", ".profile", ".bash_logout", ".ssh", "Music"}, place
    assert not list((AT / "etc/NetworkManager/system-connections").iterdir()) and not (AT / "var/lib/systemd/random-seed").exists()
    assert not (AT / "root/.ssh/authorized_keys").exists() or read("root/.ssh/authorized_keys") == ""


def test_nothing_left_from_building():
    assert not list((AT / "var/cache/apt/archives").glob("*.deb")) and not [p for p in (AT / "var/lib/apt/lists").glob("*") if p.is_file()]
    assert sum(p.stat().st_size for p in (AT / "var/log").rglob("*") if p.is_file() and not p.is_symlink()) < 1000
    assert read("etc/resolv.conf") == "nameserver 8.8.8.8\n"      # as in the official image, not that of the computer that built it


def test_shuffy_is_there():
    assert (AT / "opt/shuffy/current/shuffy/core/__main__.py").exists() and (AT / "usr/local/bin/shuffy").exists() and (AT / "etc/shuffy-device").exists()
    assert not list((AT / "var/lib").glob("shuffy")) or not list((AT / "var/lib/shuffy").iterdir())
    music = (AT / "srv/music").stat()
    assert music.st_mode & 0o7777 == 0o2775 and f"shuffy-files:x:{music.st_gid}:" in read("etc/group")
