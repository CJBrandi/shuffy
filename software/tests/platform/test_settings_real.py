"""The Settings app with all real services. Only the parts of Linux under them are pretend."""

import functools
import subprocess

import pytest
from fakes import COMPANY, OPEN, WPA2, WPA3, Buds, Card, FakeBluez, FakeLinux, FakeMPD, FakeNM, Net
from helpers import APPS, Person
from test_system_service import FakeHost

from shuffy.core.settings import Settings
from shuffy.manifest import load_manifest
from shuffy.mpd import MPDClient
from shuffy.services.bluetooth import BluetoothService
from shuffy.services.country import Country
from shuffy.services.library import Song
from shuffy.services.music import MusicService
from shuffy.services.system import SystemService
from shuffy.services.volume import CONTROLS, VolumeService, level
from shuffy.services.wifi import WifiService

PASSWORD = "shuffy123"
NETWORKS = {b"Home": Net(90, WPA2, PASSWORD), b"Cafe": Net(70, OPEN), b"School": Net(60, COMPANY),
            b"New Kind": Net(40, WPA3, PASSWORD), b"Far Away": Net(10, WPA2, PASSWORD, False)}
POCKET, BIG, LOST = "00:00:00:00:00:11", "00:00:00:00:00:12", "00:00:00:00:00:13"
AROUND = {POCKET: Buds("Pocket Buds"), BIG: Buds("Big Cans"), LOST: Buds("Lost Buds", answers=False)}
NM = "org.freedesktop.NetworkManager"


@pytest.fixture
def start(rig, tmp_path):
    ends = []

    def go(app="settings", networks=NETWORKS, saved=(), paired=(), without=(), country=None):
        linux, card, mpd = FakeLinux(), Card(), FakeMPD([Song(f"{i}.mp3", f"Track {i}", "Ann", 300.0) for i in range(3)])
        nm, bluez, host = FakeNM(networks, saved), FakeBluez(AROUND, paired), FakeHost()
        for name, program in {NM: nm, "org.bluez": bluez, "org.bluealsa": bluez.alsa, "org.freedesktop.hostname1": host}.items():
            if name not in without:
                linux.add(name, program)
        volume = VolumeService(run=card)
        music = MusicService(volume, start=lambda: None, connect=functools.partial(MPDClient, port=mpd.port), again_s=0.2)
        apps = [load_manifest(APPS / "music"), load_manifest(APPS / "settings")]
        bluetooth = BluetoothService(linux, volume, music, search_s=0.2, connect_s=0.5)
        bluetooth.begin()
        services = [volume, music, bluetooth, WifiService(linux, join_s=1.5, scan_s=0.3, country=country),
                    SystemService(Settings(tmp_path / "device"), lambda: apps, linux)]
        ends.extend([bluetooth.close, linux.close, mpd.stop])
        p = Person(rig, tmp_path, app, *[a for a in apps if a.id != f"shuffy.{app}"], more=services)
        p.linux, p.card, p.mpd, p.nm, p.bluez, p.host = linux, card, mpd, nm, bluez, host
        return p
    yield go
    for end in ends:
        end()


# -- Wi-Fi ---------------------------------------------------------------------------------------
def test_wrong_password_then_the_right_one(start, caplog):
    p = start()
    p.sees("not connected", chosen="Bluetooth")
    p.choose("Wi-Fi"), p.choose(" Home")
    p.type("shuffy12")
    p.sees("Wrong password")
    p.click()
    p.sees("Password for Home", "shuffy12")
    p.type("3")
    p.sees("Connected to Home.")
    p.click()
    p.sees(chosen="*Home")
    p.back()
    p.sees(chosen="Wi-Fi"), p.turn(4)
    p.choose("About")
    p.sees("10.0.0.7")
    assert "shuffy12" not in caplog.text + "".join(p.r.runner.log())


def test_wrong_password_of_the_newest_kind(start):
    p = start()
    p.choose("Wi-Fi"), p.choose(" New Kind")
    p.type("shuffy12")
    p.sees("Wrong password")


def test_a_known_network_with_a_new_password(start):
    """It was changed at the router. The user can type the new one at once."""
    p = start(saved=[(b"Home", "oldoldold")])
    p.choose("Wi-Fi"), p.choose(" Home")
    p.sees(chosen="Connect")
    p.click()
    p.sees("Wrong password")
    p.click()
    p.sees("Password for Home")
    p.type(PASSWORD)
    p.sees("Connected to Home.")
    assert [s["secret"] for s in p.nm.saved.values()] == [PASSWORD]


def test_other_networks(start):
    p = start()
    p.choose("Wi-Fi"), p.choose(" School")
    p.sees("shuffy cannot join")
    p.click(), p.choose(" Far Away")
    p.type(PASSWORD)
    p.sees("No answer")
    p.click(), p.choose(" Cafe (open)")
    p.sees("Connected to Cafe.")
    p.click()
    p.sees(chosen="*Cafe (open)")
    p.click(), p.choose("Forget")
    p.sees("Forget Cafe?"), p.turn(1), p.click()
    p.sees(chosen=" Cafe (open)")
    assert not p.nm.saved


def test_wifi_off_and_on(start):
    p = start(saved=[(b"Home", PASSWORD)])
    p.choose("Wi-Fi"), p.choose("Turn Wi-Fi off")
    p.turn(1), p.click()
    p.sees(chosen="Turn Wi-Fi on")
    p.back()
    p.sees(chosen="Wi-Fi"), p.turn(-1)
    p.sees("off")
    p.choose("Wi-Fi"), p.choose("Turn Wi-Fi on")
    p.sees("Cafe (open)", chosen="*Home")        # it joins a known one by itself


def test_wifi_program_dies_and_comes_back(start):
    p = start()
    p.choose("Wi-Fi")
    p.sees(chosen=" Home")
    p.linux.remove(NM)
    p.sees("Wi-Fi is not", "available")
    p.click()
    p.sees(chosen="Wi-Fi")
    p.turn(1)
    p.sees("unavailable")
    p.linux.add(NM, p.nm)
    p.sees("not connected")


def typed_name(p, name):
    p.choose("Wi-Fi"), p.choose("Other network")
    p.sees("Network name")
    p.type(name)


def test_hidden_network(start):
    p = start(networks={**NETWORKS, b"attic": Net(80, WPA2, PASSWORD, hidden=True)})
    typed_name(p, "atti")
    p.type("shuffy12")
    p.sees("No answer", "Check the name")
    assert not p.nm.saved
    p.click()
    p.sees("Network name", "atti")
    p.type("c")
    p.sees("Password for attic", "shuffy12")
    p.type("")
    p.sees("Wrong password")
    p.click()
    p.type("3")
    p.sees("Connected to attic.")
    p.click()
    p.sees(chosen="*attic")
    p.choose("Search again")
    p.sees(chosen=" Home")
    p.choose("*attic"), p.choose("Forget")
    p.sees("Forget attic?", "SSH"), p.turn(1), p.click()
    p.sees(chosen=" attic")
    assert not p.nm.saved


def test_a_forgotten_hidden_network_does_not_show_its_password(start):
    """The one typed before "No answer" must not come back after the network was forgotten."""
    p = start(networks={**NETWORKS, b"attic": Net(80, WPA2, PASSWORD, hidden=True)})
    typed_name(p, "atti")
    p.type(PASSWORD)
    p.sees("Check the name")
    p.click(), p.type("c")
    p.sees("Password for attic", PASSWORD)
    p.type("")
    p.sees("Connected to attic.")
    p.click(), p.click(), p.choose("Forget")
    p.sees("Forget attic?"), p.turn(1), p.click()
    p.sees(chosen=" attic")
    p.click()
    p.sees("Password for attic")
    p.past(PASSWORD)


def test_a_hidden_network_joined_after_leaving_the_screen(start):
    """The user did not wait, but it worked: it is in the list all the same."""
    p = start(networks={**NETWORKS, b"attic": Net(80, WPA2, PASSWORD, hidden=True)})
    typed_name(p, "attic")
    p.type(PASSWORD)
    p.back()
    p.sees(chosen="*attic")


class Pi:
    """raspi-config and iw of a fresh card."""
    def __init__(self, tmp_path, fails=False):
        self.ran, self.fails = [], fails
        names = tmp_path / "iso3166.tab"
        names.write_text("# x\nDE\tGermany\nGR\tGreece\nAX\t\u00c5land Islands\nGB\tBritain (UK)\n"
                         "GS\tSouth Georgia & the South Sandwich Islands\n", encoding="utf-8")
        self.country = Country(self.run, lambda name: name, tmp_path / "none", names)

    def run(self, command, **_):
        self.ran.append(command)
        done = subprocess.CompletedProcess(command, 0, "global\ncountry 00: DFS-UNSET\n", "")
        if command[0] == "raspi-config" and self.fails:
            done.returncode = 1
        return done


def test_country_on_a_fresh_card(start, tmp_path):
    pi = Pi(tmp_path)
    p = start(country=pi.country)
    p.nm.on = False
    p.choose("Wi-Fi")
    p.sees("Your country", chosen="A")
    p.click(), p.sees("Your country", chosen="land Islands"), p.back()
    p.sees(chosen="A")
    p.choose("G"), p.choose("Germany")
    p.sees("Cafe (open)", chosen=" Home")
    assert pi.ran[-1] == ["raspi-config", "nonint", "do_wifi_country", "DE"] and p.nm.on


def test_country_that_cannot_be_set(start, tmp_path):
    p = start(country=Pi(tmp_path, fails=True).country)
    p.nm.on = False
    p.choose("Wi-Fi"), p.choose("G"), p.choose("Germany")
    p.sees("It did not work")
    p.click()
    p.sees(chosen="Wi-Fi")
    p.click()
    p.sees("Your country", chosen="A")          # it can be tried again


# -- Bluetooth ------------------------------------------------------------------------------------
def test_headphones_and_their_volume(start):
    p = start()
    p.choose("Bluetooth"), p.choose("Find headphones")
    p.sees("Found")
    p.choose("Pocket Buds")
    p.sees("Sound now comes from", "Pocket Buds.")
    p.click()
    p.sees(chosen="*Pocket Buds")
    p.back()
    p.sees("20%", chosen="Bluetooth")
    p.choose("Volume")
    p.sees("Bluetooth")
    p.turn(2)
    assert p.card.controls[CONTROLS["bluetooth"]] == level(24, "bluetooth")
    p.back(), p.choose("Bluetooth")
    p.sees(chosen="*Pocket Buds")
    p.click(), p.choose("Disconnect")
    p.sees(chosen=" Pocket Buds")
    p.back()
    p.sees("30%")
    p.click(), p.click(), p.choose("Forget")
    p.turn(1), p.click()
    p.sees(chosen="Find headphones")
    assert not p.bluez.paired


def test_headphones_that_do_not_answer(start):
    p = start()
    p.choose("Bluetooth"), p.choose("Find headphones"), p.choose("Lost Buds")
    p.sees("No answer", "pairing mode")
    p.click()
    p.sees("Found", chosen="Lost Buds")


def test_known_headphones_that_are_off(start):
    """Pairing mode is not what they need."""
    p = start(paired=[LOST])
    p.choose("Bluetooth"), p.choose(" Lost Buds"), p.choose("Connect")
    p.sees("No answer", "Are they switched on?")
    assert not p.now("pairing mode")


def test_an_error_that_is_not_about_the_headphones(start):
    p = start()
    p.card.broken = "amixer"
    p.choose("Bluetooth"), p.choose("Find headphones"), p.choose("Pocket Buds")
    p.sees("No sound:")
    assert not p.now("pairing mode")


def test_known_headphones_come_by_themselves_and_go(start):
    p = start(paired=[POCKET])
    p.sees(chosen="Bluetooth")
    p.bluez.arrive(POCKET)
    p.sees("20%")
    p.choose("Bluetooth")
    p.sees(chosen="*Pocket Buds")
    p.bluez.lose(POCKET)
    p.sees(chosen=" Pocket Buds")
    p.back()
    p.sees("30%")


def test_without_bluetooth_everything_else_works(start):
    p = start(without=["org.bluez", "org.bluealsa"])
    p.sees("not connected")
    p.click()
    p.sees("Bluetooth is not", "available")
    p.click(), p.choose("Wi-Fi")
    p.sees(chosen=" Home")


def test_music_pauses_when_the_headphones_go(start):
    p = start("music", paired=[POCKET])
    p.bluez.arrive(POCKET)
    p.r.until(lambda: p.state("volume")["output"] == "bluetooth")
    p.choose("Shuffle all")
    p.sees("playing", "BT 20%")
    p.bluez.lose(POCKET)
    p.sees("paused", "30%")
    p.r.run_for(0.2)
    assert not p.now("BT") and p.mpd.state == "pause"


# -- the device ---------------------------------------------------------------------------------------
def test_name_start_app_and_about(start):
    p = start()
    p.choose("Device name"), p.type("2")
    p.sees("shuffy2.local"), p.turn(1), p.click()
    p.sees(chosen="Device name")
    assert ("now", "shuffy2", False) in p.host.names
    p.choose("Start app"), p.choose("Menu")
    p.sees(chosen="Start app")
    p.turn(1)
    p.sees("Menu")
    p.choose("About")
    p.sees("shuffy2.local")
    p.choose("Check for updates")
    p.sees("No answer.")
