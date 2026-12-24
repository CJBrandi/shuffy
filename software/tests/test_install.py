"""Static checks of install.sh, plus its music section run inside a temp folder."""

import os
import pathlib
import pwd
import stat
import subprocess

import pytest

from shuffy import bootconfig

ROOT = pathlib.Path(__file__).resolve().parent.parent
INSTALL = (ROOT / "install.sh").read_text()


def test_install_script_is_valid_sh():
    subprocess.run(["sh", "-n", str(ROOT / "install.sh")], check=True)


def test_everything_the_code_imports_is_installed():
    packages = INSTALL.split("apt-get install -y")[1].split("\nif ")[0].split()
    for name in ["python3-venv", "python3-pil", "python3-spidev", "python3-lgpio",
                 "python3-evdev", "mpd", "raspi-utils"]:
        assert name in packages
    assert "luma.oled" in INSTALL and "--system-site-packages" in INSTALL


def test_mpd_socket_is_disabled_after_mpd_is_enabled():
    assert INSTALL.index("systemctl enable mpd.service") < INSTALL.index("systemctl disable mpd.socket")


def test_mpd_config_and_sound_card():
    mpd = (ROOT / "etc/mpd.conf.shuffy").read_text().split()
    assert mpd[mpd.index("music_directory") + 1] == '"/srv/music"'
    assert mpd[mpd.index("user") + 1] == '"mpd"'
    asound = (ROOT / "etc/asound.conf").read_text()
    cards = [line.split()[1] for line in asound.splitlines() if line.split()[:1] == ["card"]]
    assert cards == ["sndrpihifiberry"]
    assert "dtoverlay=hifiberry-dac" in bootconfig.BLOCK          # the driver that makes a card of that name
    assert 'mixer_type "software"' in " ".join(mpd)


def run_music_section(tmp_path):
    section = "set -eu\n" + INSTALL[INSTALL.index('echo "== music'):INSTALL.index("if [ -e /etc/mpd.conf ]")]
    env = dict(os.environ, MUSIC=str(tmp_path / "srv/music"), HOME_DIR=str(tmp_path / "home"),
               USER_NAME=pwd.getpwuid(os.getuid()).pw_name)
    (tmp_path / "srv").mkdir(exist_ok=True)
    (tmp_path / "home").mkdir(exist_ok=True)
    subprocess.run(["sh", "-c", section], env=env, check=True, capture_output=True)
    return tmp_path / "srv/music", tmp_path / "home/Music"


def test_music_folder_is_0755_and_linked(tmp_path):
    music, link = run_music_section(tmp_path)
    assert stat.S_IMODE(music.stat().st_mode) == 0o755
    assert os.readlink(link) == str(music)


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
