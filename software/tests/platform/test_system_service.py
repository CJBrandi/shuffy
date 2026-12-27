"""The device's own settings, and all real services together."""

import threading
import time
from pathlib import Path

import pytest
from fakes import FakeBluez, FakeLinux, FakeNM

from shuffy.core.services import ServiceError, Services
from shuffy.core.settings import Settings
from shuffy.manifest import load_manifest
from shuffy.services import real_services
from shuffy.services.system import SystemService
from shuffy.sim.pretend import PretendSystem, pretend_services

APPS = [load_manifest(p) for p in sorted((Path(__file__).parents[2] / "apps").iterdir()) if (p / "shuffy.toml").exists()]


class FakeHost:
    def __init__(self):
        self.names = []

    def do_SetStaticHostname(self, path, name, ask):
        self.names.append(("static", name, ask))

    def do_SetHostname(self, path, name, ask):
        self.names.append(("now", name, ask))


@pytest.fixture
def linux():
    fake = FakeLinux()
    yield fake
    fake.close()


@pytest.fixture(params=["pretend", "real"])
def system(request, tmp_path, linux):
    linux.add("org.freedesktop.hostname1", FakeHost())
    settings = Settings(tmp_path)
    if request.param == "pretend":
        return PretendSystem(settings, lambda: APPS, lambda s: None)
    return SystemService(settings, lambda: APPS, linux)


def test_start_app_name_and_about(system):
    assert APPS and system.state() == {"name": "shuffy", "host": "shuffy", "start_app": "shuffy.music", "start_name": "Music"}
    assert {"id": "shuffy.music", "name": "Music"} in system.calls["apps"].run({})
    system.calls["start_app"].run({"id": None})
    assert system.state()["start_name"] == "Menu"
    with pytest.raises(ServiceError, match="That app is gone"):
        system.calls["start_app"].run({"id": "not.there"})
    system.calls["rename"].run({"name": " My Shuffy "})
    assert system.state()["name"] == "My Shuffy" and system.state()["host"] == "my-shuffy"
    for bad in ("", " ", "x" * 21, "a\nb"):
        with pytest.raises(ServiceError):
            system.calls["rename"].run({"name": bad})
    about = system.calls["about"].run({})
    assert set(about) == {"version", "system", "storage"} and all(isinstance(v, str) and v for v in about.values())
    assert about["storage"].endswith(" free")
    text = system.calls["check_update"].run({})
    assert isinstance(text, str) and text


def test_rename_also_in_the_network(tmp_path, linux):
    host = FakeHost()
    linux.add("org.freedesktop.hostname1", host)
    SystemService(Settings(tmp_path), lambda: APPS, linux).calls["rename"].run({"name": "Kitchen Radio"})
    assert host.names == [("static", "kitchen-radio", False), ("now", "kitchen-radio", False)]


def test_rename_without_the_network_part_is_kept(tmp_path, linux):
    system = SystemService(Settings(tmp_path), lambda: APPS, linux)
    system.calls["rename"].run({"name": "Kitchen"})
    assert Settings(tmp_path).device_name == "Kitchen"


def test_a_new_app_can_be_the_start_app(tmp_path, linux):
    apps = []
    system = SystemService(Settings(tmp_path), lambda: apps, linux)
    assert system.calls["apps"].run({}) == [] and system.state()["start_name"] == "Menu"
    apps.extend(APPS)
    assert system.state()["start_name"] == "Music"


def test_texts_of_update_fit_the_screen(tmp_path, linux):
    lines = SystemService(Settings(tmp_path), lambda: APPS, linux).calls["check_update"].run({}).split("\n")
    assert len(lines) <= 5 and all(len(line) <= 21 for line in lines)


# -- all of them --------------------------------------------------------------------------------------

def test_real_and_pretend_have_the_same_calls_and_states(tmp_path, linux):
    linux.add("org.freedesktop.NetworkManager", FakeNM({}))
    bluez = FakeBluez({})
    linux.add("org.bluez", bluez), linux.add("org.bluealsa", bluez.alsa)
    settings = Settings(tmp_path)
    real = {s.name: s for s in real_services(settings, lambda: APPS, linux)}
    pretend = {s.name: s for s in pretend_services(settings, lambda: APPS, wait=lambda s: None)}
    assert real.keys() == pretend.keys() == {"music", "volume", "sound", "wifi", "bluetooth", "system"}
    for name, service in pretend.items():
        assert real[name].permission == service.permission
        assert {n: (c.own, c.quick) for n, c in real[name].calls.items()} == {n: (c.own, c.quick) for n, c in service.calls.items()}, name
        if name != "music":         # needs an MPD: test_music_service.py compares it
            assert real[name].state().keys() == service.state().keys()
    for service in (*real.values(), *pretend.values()):
        service.close()


def test_every_part_is_missing_and_switching_off_is_quick(tmp_path, linux):
    """A bus where nothing answers at all. The core starts, and ends in time."""
    release = threading.Event()

    def hang(*args, **options):
        release.wait(20)
        raise ServiceError("late")
    linux.call = linux.get = linux.get_all = linux.objects = hang
    begin = time.monotonic()
    services = Services(real_services(Settings(tmp_path), lambda: APPS, linux), lambda: None)
    assert time.monotonic() - begin < 0.5
    for name in ("wifi", "bluetooth"):
        services.request(1, f"{name}.watch", {}, (), True)
    services.request(2, "system.watch", {}, (), True)
    end = time.monotonic() + 2
    while not (answers := services.answers()):
        assert time.monotonic() < end
        time.sleep(0.01)
    assert answers[0].asked == 2 and answers[0].ok
    begin = time.monotonic()
    services.close(2.0)
    assert time.monotonic() - begin < 2.2
    release.set()


@pytest.mark.parametrize("call, args", [("start_app", {"id": None}), ("rename", {"name": "Kitchen"})])
def test_full_card_does_not_commit_a_failed_change_later(system, tmp_path, monkeypatch, call, args):
    before = system.state()

    def full(*args):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(system._settings._data, "save", full)
        with pytest.raises(ServiceError, match="Check the SD card"):
            system.calls[call].run(args)
    assert system.state() == before
    if call == "start_app":
        system.calls["rename"].run({"name": "Desk"})
        assert Settings(tmp_path).start_app == before["start_app"]
    else:
        system.calls["start_app"].run({"id": None})
        assert Settings(tmp_path).device_name == before["name"]
