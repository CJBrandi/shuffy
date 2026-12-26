"""The name in the network, with the real systemd-hostnamed."""

import socket
from pathlib import Path

from conftest import run

from shuffy.bus import Bus
from shuffy.core.settings import Settings
from shuffy.services.system import SystemService


def test_rename(tmp_path):
    bus, settings = Bus(), Settings(tmp_path / "settings.json")
    try:
        SystemService(settings, lambda: [], bus).calls["rename"].run({"name": "Käthe's shuffy"})
    finally:
        bus.close()
    host = Path("/etc/hostname").read_text().strip()
    assert host.isascii() and host == socket.gethostname() == run("hostname").strip() and "shuffy" in host and " " not in host
    assert settings.device_name == "Käthe's shuffy"
