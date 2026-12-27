import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from conftest import SOFTWARE, differences, install, picture, run, until

VERSIONS = Path("/opt/shuffy/versions")


def state(unit):
    return run("systemctl", "is-enabled", unit, check=False).strip()


@pytest.mark.parametrize("wrong", ["bookworm", "computer"])
def test_wrong_system_changes_nothing(before, wrong, tmp_path):
    """In a mount namespace of its own the files look like those of another system."""
    release = tmp_path / "os-release"
    release.write_text(Path("/etc/os-release").read_text().replace("trixie", "bookworm"))
    hide = f"mount --bind {release} /etc/os-release" if wrong == "bookworm" else "umount /boot/firmware"
    result = subprocess.run(["unshare", "-m", "sh", "-c", f"{hide} && sh {SOFTWARE}/install.sh"], capture_output=True, text=True)
    assert result.returncode == 1 and result.stderr.strip().endswith("Nothing was changed.") and len(result.stderr.strip().splitlines()) == 1
    assert differences(before[0], picture()[0]) == {}


def test_not_root():
    result = subprocess.run(["runuser", "-u", "nobody", "--", "sh"], stdin=open(SOFTWARE / "install.sh"), capture_output=True, text=True)
    assert result.returncode == 1 and "sudo" in result.stderr


def test_cut_off_and_run_again(before):
    """Killed at many places, as when the power goes. The next run finishes it, and the originals are the originals (test_9_uninstall)."""
    for wait in (0.1, 0.3, 0.6, 1, 1.5, 2, 3, 4):
        process = subprocess.Popen(["sh", str(SOFTWARE / "install.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            process.wait(wait)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            break
        process.wait()


def test_install_twice(installed):
    before = picture()
    folders = os.listdir(VERSIONS)
    again = install()
    assert again.returncode == 0, again.stderr
    after = picture()
    assert differences(before[0], after[0]) == {} and differences(before[1], after[1]) == {} and os.listdir(VERSIONS) == folders


def test_units(installed):
    for unit in ("shuffy.service", "bluealsa.service", "shuffy-first-start.service", "NetworkManager.service"):
        assert state(unit) == "enabled", unit
    for unit in ("mpd.service", "bluealsa-aplay.service", "apt-daily.timer", "apt-daily-upgrade.timer", "man-db.timer", "udisks2.service", "NetworkManager-wait-online.service"):
        assert state(unit) == "disabled", unit
    for unit in ("mpd.socket", "serial-getty@ttyS0.service", "serial-getty@ttyAMA0.service"):
        assert state(unit) == "masked", unit
    files = ["shuffy.service", "shuffy-first-start.service", "bluealsa.service", "userconfig.service"]
    result = subprocess.run(["systemd-analyze", "verify", *files], capture_output=True, text=True)
    assert "shuffy" not in result.stderr and "bluealsa" not in result.stderr, result.stderr


def test_boot_files(installed):
    line = Path("/boot/firmware/cmdline.txt").read_text()
    assert line.count("\n") <= 1 and "cgroup_enable=memory" in line.split() and "rootwait" in line.split()
    config = Path("/boot/firmware/config.txt").read_text()
    assert "gpio=24=op,dh" in config and "dtparam=spi=on" in config


def test_the_user_may_use_the_command(installed):
    assert "shuffy" in run("id", "-nG", "pi").split()
    assert Path("/srv/music").owner() == "pi" and os.readlink("/home/pi/Music") == "/srv/music"
    assert "part of shuffy" in run("runuser", "-u", "pi", "--", "shuffy", "list")


def test_who_may_use_the_running_shuffy(shuffy):
    assert "shuffy is running" in run("runuser", "-u", "pi", "--", "shuffy", "status")
    for user, line, word in (("nobody", "status", "sudo"), ("pi", "uninstall", "sudo"), ("pi", "remove x", "sudo")):
        result = subprocess.run(["runuser", "-u", user, "--", "shuffy", *line.split()], capture_output=True, text=True)
        assert result.returncode == 1 and word in result.stderr, result


def test_push_over_ssh(shuffy, tmp_path):
    """To this same system, as root."""
    run("systemctl", "start", "ssh")
    key = Path("/root/.ssh/id_ed25519")
    key.parent.mkdir(mode=0o700, exist_ok=True)
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
    (key.parent / "authorized_keys").write_text(key.with_suffix(".pub").read_text())
    (key.parent / "config").write_text("StrictHostKeyChecking no\nLogLevel ERROR\n")
    game = tmp_path / "my game's"
    shutil.copytree(SOFTWARE / "apps/breakout", game)
    toml = game / "shuffy.toml"
    toml.write_text(toml.read_text().replace("shuffy.breakout", "com.example.breakout").replace('"Breakout"', '"My; Breakout"'))
    result = subprocess.run(["shuffy", "push", str(game), "root@localhost"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    until(lambda: "My; Breakout is open" in run("shuffy", "status"), 15)
    assert not list(Path("/tmp").glob("shuffy-push*"))
    run("shuffy", "remove", "--yes", "--delete-data", "com.example.breakout")
    shutil.rmtree(key.parent)
    run("systemctl", "stop", "ssh")


def test_what_is_imported_is_there(installed):
    run("/usr/bin/python3", "-c", "import luma.oled.device, luma.core.interface.serial, spidev, evdev, lgpio, PIL, jeepney", cwd="/")


def test_shuffy_starts_and_answers(shuffy):
    until(lambda: run("systemctl", "is-active", "shuffy", check=False).strip() == "active", 10)
    pid = run("systemctl", "show", "-P", "MainPID", "shuffy").strip()
    assert int(Path(f"/proc/{pid}/oom_score_adj").read_text()) == -900
    kb = int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())[1])
    print(f"core: {kb / 1024:.0f} MB")
    assert kb < 60 * 1024
    ticks = lambda: sum(int(x) for x in Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13])
    first = ticks()
    time.sleep(8)
    print(f"core: {(ticks() - first) / os.sysconf('SC_CLK_TCK') / 8 * 100:.1f} % of one core when nothing happens")


def test_no_port_is_open_to_the_network(shuffy):
    run("systemctl", "start", "mpd")
    until(lambda: ":6600" in run("ss", "-ltnH"), 15, "MPD did not start")
    ports = [line.split()[3] for line in run("ss", "-ltnH").splitlines()]
    assert all(p.startswith(("127.0.0.1", "[::1]")) for p in ports), ports


def test_update_and_the_version_before_stays(shuffy, tmp_path):
    copy = tmp_path / "software"
    shutil.copytree(SOFTWARE, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    toml = copy / "pyproject.toml"
    ours = re.search(r'(?m)^version = "(.*)"', toml.read_text())[1]
    assert os.readlink("/opt/shuffy/current").startswith(f"versions/{ours}-")
    for version in ("0.9.1", "0.9.2"):
        toml.write_text(re.sub(r'(?m)^version = ".*"', f'version = "{version}"', toml.read_text()))
        assert subprocess.run(["sh", str(copy / "install.sh")], capture_output=True).returncode == 0
    assert os.readlink("/opt/shuffy/current") == "versions/0.9.2-1"
    assert sorted(os.listdir(VERSIONS)) == ["0.9.1-1", "0.9.2-1"]
    run("systemctl", "restart", "shuffy")
    until(lambda: "shuffy is running" in run("shuffy", "status", check=False), 20)
    assert install().returncode == 0
