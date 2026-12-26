"""What an app may do on the device, as told to systemd. That systemd keeps to it: tests/device/test_2_sandbox.py."""

from itertools import combinations
from pathlib import Path

import pytest

from shuffy.core.sandbox import SandboxRunner, properties
from shuffy.manifest import PERMISSION_WORDS, Manifest


def app(*permissions):
    return Manifest(id="com.example.app", name="App", version="1.0.0", api=1, run="main.py", permissions=permissions, requires=(), folder=Path("/apps/app"))


def test_always():
    p = properties(app())
    for line in ("DynamicUser=yes", "StateDirectory=shuffy-apps/com.example.app", "ProtectSystem=strict", "ProtectHome=yes", "PrivateDevices=yes",
                 "PrivateTmp=yes", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "MemoryMax=350M", "MemorySwapMax=0", "TasksMax=128", "OOMScoreAdjust=500"):
        assert line in p, line
    hidden = " ".join(line for line in p if line.startswith("InaccessiblePaths="))
    for place in ("/run/dbus", "/boot/firmware", "/var/lib/shuffy-setup", "/srv/music"):
        assert place in hidden


@pytest.mark.parametrize("permission, there, gone", [
    ("network", "IPAddressDeny=localhost", "PrivateNetwork=yes"),
    ("files", None, "/srv/music"),
    ("files-write", None, "/srv/music"),
    ("files", None, "/srv/shuffy"),
    ("files-write", "SupplementaryGroups=shuffy-files", "/srv/shuffy"),
])
def test_what_a_permission_changes(permission, there, gone):
    without, with_it = properties(app()), properties(app(permission))
    def shut(properties):
        return [line for line in properties if not line.startswith("ReadWritePaths=")]
    assert any(gone in line for line in shut(without)) and not any(gone in line for line in shut(with_it))
    assert there is None or there in with_it


@pytest.mark.parametrize("permission", ["sound", "music", "wifi"])
def test_permissions_that_the_core_checks_itself(permission):
    assert properties(app(permission)) == properties(app())


def test_no_permission_opens_pins_devices_or_bluetooth():
    for n in range(len(PERMISSION_WORDS) + 1):
        for some in combinations(PERMISSION_WORDS, n):
            p = properties(app(*some))
            text = " ".join(p)
            assert "PrivateDevices=yes" in p and "DeviceAllow" not in text and "/dev" not in text
            groups = [line for line in p if line.startswith("SupplementaryGroups=")]
            assert groups == (["SupplementaryGroups=shuffy-files"] if "files-write" in some else [])    # never "shuffy"
            assert ("ReadWritePaths=" in text) == ("files-write" in some)
            families = next(line for line in p if line.startswith("RestrictAddressFamilies="))
            assert "AF_BLUETOOTH" not in families and "AF_PACKET" not in families


def test_only_processes_of_the_unit_belong_to_the_app(tmp_path, monkeypatch):
    import shuffy.core.sandbox as sandbox
    monkeypatch.setattr(sandbox, "PROC", tmp_path)
    UNIT = "shuffy-app-9-1.service"
    for pid, group in (("1", f"0::/system.slice/{UNIT}"), ("2", "0::/system.slice/shuffy.service"), ("3", f"0::/user.slice/system.slice/{UNIT}"),
                       ("4", f"0::/system.slice/{UNIT}/inner"), ("5", f"0::/system.slice/x{UNIT}")):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cgroup").write_text(group + "\n")
    runner = SandboxRunner(tmp_path, clean=False)
    assert not runner.owns(1)       # nothing was started
    runner._process, runner.unit = object(), UNIT
    assert [runner.owns(pid) for pid in (1, 2, 3, 4, 5, 6)] == [True, False, False, True, False, False]
