"""The finished SD card image at its first start, with settings from Imager if SHUFFY_USER is set. Pins do not exist here."""

import os
import subprocess
from pathlib import Path

import pytest
from conftest import run, until

USER = os.environ.get("SHUFFY_USER", "")


def state(unit):
    return dict(line.split("=", 1) for line in run("systemctl", "show", unit, "-p", "ActiveState,SubState,Result,NRestarts,ExecMainStatus").splitlines())


def test_it_starts_by_itself():
    until(lambda: run("systemctl", "is-active", "multi-user.target", check=False).strip() == "active", 60)
    log = run("journalctl", "-b", "-u", "shuffy.service", "--no-pager")
    assert "Starting shuffy.service" in log and "ModuleNotFoundError" not in log and "ImportError" not in log, log


def test_no_restart_at_the_first_start():
    assert not Path("/run/reboot-required").exists() and not Path("/run/systemd/shutdown/scheduled").exists()
    assert "reboot" not in run("systemctl", "list-jobs", "--no-legend", "--no-pager")


def test_every_service_has_its_place():
    log = run("journalctl", "-b", "--no-pager")
    assert "ordering cycle" not in log, [line for line in log.splitlines() if "cycle" in line]


def test_only_shuffy_misses_its_pins():
    failed = {line.split()[0] for line in run("systemctl", "list-units", "--state=failed", "--no-legend", "--plain", "--no-pager").splitlines()}
    assert failed <= {"shuffy.service", "systemd-modules-load.service", "rpi-eeprom-update.service"}, failed


def test_cloud_init_is_done_and_off():
    until(lambda: Path("/etc/cloud/cloud-init.disabled").exists(), 60)
    until(lambda: state("shuffy-first-start.service")["ActiveState"] == "inactive", 10)
    assert state("shuffy-first-start.service")["Result"] == "success"


@pytest.mark.skipif(not USER, reason="without settings from Imager")
def test_the_user_from_imager_may_use_shuffy():
    until(lambda: Path("/etc/cloud/cloud-init.disabled").exists(), 60)
    assert "shuffy" in run("id", "-nG", USER).split() and os.readlink(f"/home/{USER}/Music") == "/srv/music"
    run("runuser", "-u", USER, "--", "touch", "/srv/music/song.mp3")
    assert run("hostname").strip() == "myshuffy" and state("ssh.service")["ActiveState"] == "active"


@pytest.mark.skipif(bool(USER), reason="with settings from Imager")
def test_without_settings_nobody_can_come_in():
    listening = subprocess.run(["ss", "-tulnH"], capture_output=True, text=True).stdout
    assert ":22 " not in listening and ":6600 " not in listening, listening


def test_what_it_uses():
    """No limit here: to compare with the official image."""
    memory = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
    used = (int(memory["MemTotal"].split()[0]) - int(memory["MemAvailable"].split()[0])) // 1024
    print(f"\nused: {used} MB, processes: {len([p for p in Path('/proc').iterdir() if p.name.isdigit() and (p / 'cmdline').read_bytes()])}")
