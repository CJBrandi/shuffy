import os
import stat
import subprocess

import pytest

HOOK = os.path.join(os.path.dirname(__file__), "..", "etc", "shuffy-latch")


def fake_tool(path, log):
    path.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexit 0\n')
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def run_hook(verb, env_extra, tmp_path):
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run(["sh", HOOK, verb], env=env, capture_output=True, text=True)


@pytest.fixture
def tools(tmp_path):
    log = tmp_path / "calls.log"
    pinctrl = fake_tool(tmp_path / "pinctrl", log)
    raspi = fake_tool(tmp_path / "raspi-gpio", log)
    return {"log": log, "pinctrl": pinctrl, "raspi": raspi}


def calls(tools):
    return tools["log"].read_text().splitlines() if tools["log"].exists() else []


@pytest.mark.parametrize("verb", ["poweroff", "halt"])
def test_poweroff_and_halt_drive_gpio24_low_via_pinctrl(tools, tmp_path, verb):
    r = run_hook(verb, {"SHUFFY_PINCTRL": tools["pinctrl"], "SHUFFY_RASPI_GPIO": tools["raspi"]}, tmp_path)
    assert r.returncode == 0
    assert calls(tools) == ["24 op dl"]


@pytest.mark.parametrize("verb", ["reboot", "kexec", "", "something"])
def test_reboot_and_others_do_not_touch_latch(tools, tmp_path, verb):
    r = run_hook(verb, {"SHUFFY_PINCTRL": tools["pinctrl"], "SHUFFY_RASPI_GPIO": tools["raspi"]}, tmp_path)
    assert r.returncode == 0
    assert calls(tools) == []


def test_falls_back_to_raspi_gpio_when_pinctrl_missing(tools, tmp_path):
    r = run_hook("poweroff", {"SHUFFY_PINCTRL": str(tmp_path / "nope"),
                              "SHUFFY_RASPI_GPIO": tools["raspi"]}, tmp_path)
    assert r.returncode == 0
    assert calls(tools) == ["set 24 op dl"]


def test_failure_is_reported_with_nonzero_exit(tmp_path):
    bad = tmp_path / "bad"
    bad.write_text("#!/bin/sh\nexit 1\n")
    bad.chmod(0o755)
    r = run_hook("poweroff", {"SHUFFY_PINCTRL": str(bad), "SHUFFY_RASPI_GPIO": str(bad)}, tmp_path)
    assert r.returncode == 1


def test_script_is_valid_sh():
    r = subprocess.run(["sh", "-n", HOOK], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
