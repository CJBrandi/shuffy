"""Static checks of install.sh and the files in etc/, plus its music section run inside a temp folder.

The whole installer runs in tests/device, on a started Raspberry Pi OS.
"""

import grp
import os
import pathlib
import pwd
import re
import stat
import subprocess
import tomllib

import pytest

import shuffy
from shuffy import bootconfig, system_setup

ROOT = pathlib.Path(__file__).resolve().parent.parent
INSTALL = (ROOT / "install.sh").read_text()
CODE = "\n".join(line for line in INSTALL.splitlines() if not line.lstrip().startswith("#"))
UNIT = (ROOT / "etc/systemd/system/shuffy.service").read_text()


def test_install_script_is_valid_sh():
    for script in ("install.sh", "etc/shuffy-command", "etc/shuffy-latch"):
        subprocess.run(["sh", "-n", str(ROOT / script)], check=True)


def test_everything_the_code_imports_is_installed():
    packages = CODE.split('PACKAGES="')[1].split('"')[0].split()
    for name in ["python3-pil", "python3-spidev", "python3-lgpio", "python3-evdev", "python3-luma.oled", "python3-jeepney", "python3-pip",
                 "mpd", "bluez-alsa-utils", "libasound2-plugin-bluez", "raspi-utils"]:
        assert name in packages


def test_nothing_is_changed_before_the_checks():
    first_change = min(CODE.index(word) for word in ("mkdir", "rm -rf", "apt-get", "dpkg --force-confold"))
    assert max(CODE.index(word) for word in ("Nothing was changed.\"\nfi", "1 GB of free space", "is not complete")) < first_change


def test_it_never_restarts_and_never_touches_the_latch():
    assert not re.search(r"\breboot\b|shutdown|systemctl (poweroff|restart)", CODE.split("cat <<END")[0])
    assert "pinctrl 24" not in CODE and "GPIO24" not in CODE


def test_the_service_starts_shuffy_os():
    assert "ExecStart=/usr/bin/python3 -m shuffy.core --sandbox\n" in UNIT and "mpd" not in UNIT
    assert "Type=notify" in UNIT and "StartLimitIntervalSec=0" in UNIT and "KillMode=mixed" in UNIT
    seconds = float(UNIT.split("WatchdogSec=")[1].split()[0])
    from shuffy.core.__main__ import WATCHDOG_S
    assert 2 * WATCHDOG_S < seconds


def test_latch_hook_and_boot_settings_are_installed():
    targets = {to: mode for _, to, mode in system_setup.FILES}
    assert targets["/usr/lib/systemd/system-shutdown/shuffy-latch"] == 0o755
    assert ("/boot/firmware/config.txt", "config.txt") in system_setup.EDITED
    assert all((ROOT / "etc" / name).is_file() for name, _, _ in system_setup.FILES)


def test_mpd_config_and_sound_card():
    mpd = (ROOT / "etc/mpd-os.conf").read_text().split()
    assert mpd[mpd.index("music_directory") + 1] == '"/srv/music"'
    assert mpd[mpd.index("user") + 1] == '"mpd"' and mpd[mpd.index("bind_to_address") + 1] == '"127.0.0.1"'
    asound = (ROOT / "etc/asound-os.conf").read_text()
    cards = {line.split()[1] for line in asound.splitlines() if line.split()[:1] == ["card"]}
    assert cards == {"sndrpihifiberry"}
    assert "dtoverlay=hifiberry-dac" in bootconfig.BLOCK          # the driver that makes a card of that name


def test_version(tmp_path, monkeypatch):
    here = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    line = re.search(r'VERSION="\$\((.*)\)"', INSTALL)[1].replace("$SRC", str(ROOT))
    assert subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout.strip() == here
    (tmp_path / "shuffy").mkdir()
    monkeypatch.setattr(shuffy, "__file__", str(tmp_path / "shuffy/__init__.py"))
    (tmp_path / "VERSION").write_text("7.8.9\n")
    assert shuffy.version() == "7.8.9"


def run_music_section(tmp_path, owner=True, path=None, check=True):
    section = "set -eu\n" + INSTALL[INSTALL.index('if [ ! -d "$MUSIC" ]'):INSTALL.index("# -- what is not needed")]
    env = dict(os.environ, GROUP=grp.getgrgid(os.getgid()).gr_name, MUSIC=str(tmp_path / "srv/music"), SHARED=str(tmp_path / "srv/shuffy"),
               FILES_GROUP=grp.getgrgid(os.getgid()).gr_name, HOME_DIR=str(tmp_path / "home") if owner else "",
               OWNER=pwd.getpwuid(os.getuid()).pw_name if owner else "")
    (tmp_path / "srv").mkdir(exist_ok=True)
    (tmp_path / "home").mkdir(exist_ok=True)
    if path:
        env["PATH"] = f"{path}:{env['PATH']}"
    subprocess.run(["sh", "-c", section], env=env, check=check, capture_output=True)
    return tmp_path / "srv/music", tmp_path / "home/Music"


def test_music_folder_is_for_the_group_and_linked(tmp_path):
    music, link = run_music_section(tmp_path)
    assert stat.S_IMODE(music.stat().st_mode) == 0o2775       # who copies music by SSH need not be root
    assert os.readlink(link) == str(music)


@pytest.mark.parametrize("cut", ["chown", "chmod"])
def test_music_folder_after_a_power_cut(tmp_path, cut):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / cut).write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "bin" / cut).chmod(0o755)
    run_music_section(tmp_path, path=tmp_path / "bin", check=False)
    music, _ = run_music_section(tmp_path)
    assert stat.S_IMODE(music.stat().st_mode) == 0o2775 and sorted(os.listdir(tmp_path / "srv")) == ["music", "shuffy"]


def test_a_cut_off_installation_never_waits_for_an_answer():
    """dpkg asks about settings somebody has changed, and nobody is there to answer."""
    lines = [line for line in CODE.splitlines() if "dpkg" in line and "--configure" in line]
    assert lines and all("--force-confold" in line for line in lines)


def test_the_shared_folder_has_the_music_that_was_there(tmp_path):
    (tmp_path / "srv/music/album").mkdir(parents=True)
    (tmp_path / "srv/music/album/song.mp3").write_text("mine")
    music, _ = run_music_section(tmp_path)
    run_music_section(tmp_path)                                 # again: nothing changes
    shared = tmp_path / "srv/shuffy"
    assert stat.S_IMODE(shared.stat().st_mode) == 0o2775 and os.readlink(shared / "music") == str(music)
    assert (shared / "music/album/song.mp3").read_text() == "mine"
    assert (music / "album").stat().st_mode & stat.S_IWGRP


def test_music_folder_without_a_user(tmp_path):
    music, link = run_music_section(tmp_path, owner=False)
    assert music.is_dir() and not link.is_symlink()


@pytest.mark.parametrize("kind", ["folder", "file", "dangling link"])
def test_existing_home_music_is_never_replaced(tmp_path, kind):
    home = tmp_path / "home"
    home.mkdir()
    link = home / "Music"
    if kind == "folder":
        link.mkdir()
        (link / "song.mp3").write_text("x")
    elif kind == "file":
        link.write_text("x")
    else:
        link.symlink_to(tmp_path / "gone")
    run_music_section(tmp_path)
    if kind == "folder":
        assert not link.is_symlink() and [p.name for p in link.iterdir()] == ["song.mp3"]
    elif kind == "file":
        assert link.read_text() == "x"
    else:
        assert os.readlink(link) == str(tmp_path / "gone")
