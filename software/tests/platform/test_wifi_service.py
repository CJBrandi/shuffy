"""Wi-Fi. The first part runs with the simulator's pretend Wi-Fi and with the real service on a pretend NetworkManager."""

import logging
import subprocess
import threading
import time

import pytest
from fakes import COMPANY, OPEN, WEP, WPA2, WPA3, FakeLinux, FakeNM, Net

from shuffy.bus import BusError
from shuffy.core.services import ServiceError
from shuffy.services.country import Country
from shuffy.services.wifi import WifiService
from shuffy.sim.pretend import PretendWifi

NM = "org.freedesktop.NetworkManager"
PASSWORD = "shuffy123"
NETWORKS = {b"Home": Net(90, WPA2, PASSWORD), b"Cafe": Net(70, OPEN), b"School": Net(40, COMPANY), b"Far Away": Net(10, WPA2, PASSWORD, False),
            b"secretlab": Net(80, WPA2, PASSWORD, hidden=True), b"quietcafe": Net(80, OPEN, hidden=True)}


class FakeCountry(Country):
    def __init__(self, code):
        self.code, self.ran = code, []

    def get(self):
        return self.code

    def set(self, code):
        self.ran.append(code)
        self.code = code


class World:
    def __init__(self, kind, networks=None, saved=(), country="DE"):
        self.changes = 0
        if kind == "pretend":
            self.wifi = PretendWifi(lambda s: None, country=country)
        else:
            self.linux, self.nm = FakeLinux(), FakeNM(networks or NETWORKS, saved)
            self.linux.add(NM, self.nm)
            self.country = FakeCountry(country)
            self.nm.on = country is not None        # as on a fresh Raspberry Pi OS
            self.wifi = WifiService(self.linux, join_s=1.0, scan_s=0.3, country=self.country)
        self.wifi.changed = self._changed

    def _changed(self):
        self.changes += 1

    def do(self, call, /, **args):
        return self.wifi.calls[call].run(args)

    def state(self):
        return self.wifi.state()

    def network(self, name):
        return next(n for n in self.do("scan") if n["name"] == name)

    def fails(self, text, call, /, **args):
        with pytest.raises(ServiceError) as caught:
            self.do(call, **args)
        assert str(caught.value) == text

    def until(self, condition):
        end = time.monotonic() + 3
        while not condition():
            assert time.monotonic() < end, "it did not happen"
            time.sleep(0.005)

    def close(self):
        self.wifi.close()
        if hasattr(self, "linux"):
            self.linux.close()


def maker(*kinds):
    @pytest.fixture(params=kinds)
    def make(request):
        worlds = []

        def go(*args, **options):
            worlds.append(World(request.param, *args, **options))
            return worlds[-1]
        yield go
        for w in worlds:
            w.close()
    return make


both, real = maker("pretend", "nm"), maker("nm")


def test_scan(both):
    w = both()
    found = w.do("scan")
    assert [n["name"] for n in found] == ["Home", "Cafe", "School", "Far Away"]
    assert [n["strength"] for n in found] == [4, 3, 2, 1]
    assert [n["secure"] for n in found] == [True, False, True, True] and [n["supported"] for n in found] == [True, True, False, True]
    assert not any(n["known"] or n["connected"] for n in found)
    assert w.state() == {"on": True, "name": None, "address": None, "country": "DE"}


def test_join_and_forget(both):
    w = both()
    home = w.network("Home")["id"]
    w.fails("It needs a password", "join", id=home)
    w.fails("Wrong password", "join", id=home, password="wrong one")
    assert w.state()["name"] is None and not w.network("Home")["known"]
    before = w.changes
    w.do("join", id=home, password=PASSWORD)
    assert w.state()["name"] == "Home" and w.state()["address"] and w.changes > before
    assert w.network("Home")["connected"] and w.network("Home")["known"]
    w.do("join", id=w.network("Cafe")["id"])
    assert w.state()["name"] == "Cafe" and not w.network("Home")["connected"]
    w.do("join", id=home)               # known by now
    assert w.state()["name"] == "Home"
    w.do("forget", id=home)
    assert w.state()["name"] is None and not w.network("Home")["known"]


def test_joins_that_do_not_work(both):
    w = both()
    w.fails("No answer", "join", id=w.network("Far Away")["id"], password=PASSWORD)
    w.fails("shuffy cannot join this kind of network", "join", id=w.network("School")["id"], password=PASSWORD)
    assert not any(n["known"] for n in w.do("scan"))


def test_a_wrong_password_for_a_known_network_keeps_the_old_one(both):
    w = both()
    home = w.network("Home")["id"]
    w.do("join", id=home, password=PASSWORD)
    w.fails("Wrong password", "join", id=home, password="wrong one")
    assert w.network("Home")["known"]
    w.do("join", id=home)
    assert w.state()["name"] == "Home"


def test_off_and_on(both):
    w = both()
    w.do("join", id=w.network("Cafe")["id"])
    w.do("power", on=False)
    assert w.state() == {"on": False, "name": None, "address": None, "country": "DE"}
    w.fails("Wi-Fi is off", "scan")
    w.fails("Wi-Fi is off", "join", id="Cafe")
    w.do("power", on=True)
    w.until(lambda: w.state()["name"] == "Cafe")        # known networks are joined by themselves


@pytest.mark.parametrize("args", [{}, {"id": 5}, {"id": "Home", "password": 7}])
def test_bad_arguments(both, args):
    with pytest.raises(ServiceError):
        both().do("join", **args)


def test_country_is_asked_once(both):
    w = both(country=None)
    assert w.state()["country"] is None and not w.state()["on"]
    countries = w.do("countries")
    assert {"id": "DE", "name": "Germany"} in countries and [c["name"] for c in countries] == sorted((c["name"] for c in countries), key=str.casefold)
    w.do("set_country", id="DE")
    w.until(lambda: w.state()["country"] == "DE" and w.state()["on"])
    assert w.network("Home")


@pytest.mark.parametrize("bad", ["XX", "DE; reboot", "de", "", "-h"])
def test_a_country_that_does_not_exist(both, bad):
    w = both(country=None)
    w.fails("There is no such country", "set_country", id=bad)
    assert w.state()["country"] is None and not getattr(getattr(w, "country", None), "ran", [])


def test_join_a_hidden_network(both):
    w = both()
    assert not any(n["name"] in ("secretlab", "quietcafe") for n in w.do("scan"))
    w.fails("No answer", "join", id="secretlab", hidden=True)       # there is no open one with this name
    w.fails("Wrong password", "join", id="secretlab", password="wrong one", hidden=True)
    w.do("join", id="secretlab", password=PASSWORD, hidden=True)
    assert w.state()["name"] == "secretlab"
    w.do("join", id="quietcafe", hidden=True)
    assert w.state()["name"] == "quietcafe"
    w.do("join", id="secretlab", hidden=True)          # known by now
    assert w.state()["name"] == "secretlab"


@pytest.mark.parametrize("name", ["Nowhere", "x" * 33, ""])
def test_hidden_network_that_is_not_there(both, name):
    w = both()
    w.do("join", id=w.network("Cafe")["id"])
    w.fails("No answer", "join", id=name, password=PASSWORD, hidden=True)
    assert [n["name"] for n in w.do("scan") if n["known"]] == ["Cafe"]


# -- only the real one ------------------------------------------------------------------------------

def test_a_new_password_replaces_the_old_one(real):
    w = real(saved=[(b"Home", "old password")])
    w.fails("Wrong password", "join", id=w.network("Home")["id"])
    w.do("join", id="Home", password=PASSWORD)
    assert [s["secret"] for s in w.nm.saved.values()] == [PASSWORD] and w.state()["name"] == "Home"


@pytest.mark.parametrize("net, text", [
    (Net(60, WPA3, PASSWORD), "Wrong password"), (Net(60, (1, 0, 0x588), PASSWORD), "Wrong password"),
    (Net(10, WPA3, PASSWORD), "No answer"),             # so weak that it may just be too far away
    (Net(60, WPA2, PASSWORD, False), "No answer"), (Net(60, OPEN, None, False), "No answer")])
def test_what_not_found_means(real, net, text):
    """NetworkManager says "not found" for a wrong WPA3 password as well."""
    w = real({b"X": net})
    w.do("scan")
    w.fails(text, "join", id="X", password="wrong one" if net.flags != OPEN else None)


def test_nothing_of_a_failed_join_is_left(real):
    w = real()
    w.do("scan")
    w.fails("Wrong password", "join", id="Home", password="wrong one")
    w.fails("No answer", "join", id="Far Away", password=PASSWORD)
    w.nm.silent = True
    w.fails("No answer", "join", id="Home", password=PASSWORD)
    assert not w.nm.saved


def test_password_is_nowhere_else(real, caplog):
    caplog.set_level(logging.DEBUG)
    w = real()
    w.do("scan")
    w.fails("Wrong password", "join", id="Home", password="my secret 1")

    def broken(*args):
        raise BusError("org.freedesktop.NetworkManager.Settings.Connection.InvalidProperty")
    w.nm.do_AddAndActivateConnection = broken
    with pytest.raises(ServiceError) as caught:
        w.do("join", id="Home", password="my secret 1")
    assert "secret" not in caplog.text + str(caught.value) + repr(w.wifi.__dict__)


@pytest.mark.parametrize("password", ["\"q'uo\\te\" $(x) %s", " spaces ", "x" * 63, "a" * 64, "12345678"])
def test_odd_passwords(real, password):
    w = real({b"Home": Net(90, WPA2, password)})
    w.do("scan")
    w.do("join", id="Home", password=password)
    assert w.state()["name"] == "Home"


@pytest.mark.parametrize("password", ["", "short", "x" * 64, "пароль123", "tab\there1"])
def test_a_password_that_cannot_be_right_is_not_even_sent(real, password):
    w = real()
    w.do("scan")
    w.fails("Wrong password", "join", id="Home", password=password)
    assert not any("Activate" in method for _, method, _ in w.linux.said)


def test_names(real):
    w = real({b"Twice": [Net(20, WPA2, PASSWORD), Net(80, WPA2, PASSWORD)], b"": Net(99, OPEN), b"\0\0\0": Net(99, OPEN),
              "Café さくら".encode(): Net(60, OPEN), b"\xff\xfe": Net(50, OPEN), b"line\nbreak": Net(30, OPEN)})
    found = w.do("scan")
    assert [(n["name"], n["strength"]) for n in found] == [("Twice", 4), ("Café さくら", 3), ("\ufffd\ufffd", 3), ("line break", 2)]
    for n in found[1:]:
        w.do("join", id=n["id"])
        assert w.state()["name"] == n["name"] and w.network(n["name"])["connected"]


@pytest.mark.parametrize("flags, secure, supported, key", [
    (OPEN, False, True, None), (WPA2, True, True, "wpa-psk"), (WPA3, True, True, "sae"), ((1, 0, 0x588), True, True, "wpa-psk"),
    ((1, 0x144, 0), True, True, "wpa-psk"), (WEP, True, False, None), (COMPANY, True, False, None), ((0, 0, 0x888), True, False, None)])
def test_kinds_of_network(real, flags, secure, supported, key):
    w = real({b"X": Net(50, flags, PASSWORD if secure else None)})
    found = w.network("X")
    assert (found["secure"], found["supported"]) == (secure, supported)
    if supported:
        w.do("join", id="X", password=PASSWORD if secure else None)
        [saved] = w.nm.saved.values()
        assert saved["802-11-wireless-security"]["key-mgmt"] == key


def test_at_most_30(real):
    w = real({f"N{i}".encode(): Net(i, OPEN) for i in range(50)})
    found = w.do("scan")
    assert len(found) == 30 and found[0]["name"] == "N49"


def test_the_connected_one_is_in_the_list_even_if_it_is_weak(real):
    w = real({f"N{i}".encode(): Net(50 + i, OPEN) for i in range(40)} | {b"Mine": Net(5, OPEN)}, saved=[(b"Mine", None)])
    w.do("join", id="Mine")
    assert w.network("Mine")["connected"]


def test_the_first_event_of_the_bus_comes_late(real):
    """It always sends one. In the middle of joining it does not mean that NetworkManager was started again."""
    w = real(saved=[(b"Home", PASSWORD)])
    late = threading.Event()
    w.linux._work.put(late.wait)
    threading.Timer(0.1, late.set).start()
    w.do("join", id="Home")
    assert w.state()["name"] == "Home"


def test_a_search_right_after_switching_on(real):
    """The radio needs a second. Seen with the real one: until then a search ends at once, with nothing."""
    w = real()
    w.nm.warm = False

    def warm():
        w.nm.warm = True
        w.nm._to(30, 42)
    threading.Timer(0.15, warm).start()
    assert len(w.do("scan")) == 4


def test_a_search_that_is_refused_shows_what_is_known(real):
    w = real()
    w.nm.scan_refused = True
    assert len(w.do("scan")) == 4


def test_a_search_that_is_refused_before_anything_was_found(real):
    """Because one is going on already: wait for that one, and do not say that there is nothing."""
    w = real()
    w.nm.scan_refused = w.nm.blind = True

    def ends():
        w.nm.blind = False
        w.nm.scans += 1
    threading.Timer(0.12, ends).start()
    assert len(w.do("scan")) == 4


def test_a_search_that_is_refused_where_there_is_nothing(real):
    w = real()
    w.nm.networks, w.nm.scan_refused = {}, True
    assert w.do("scan") == []


def test_the_connection_is_lost(real):
    w = real(saved=[(b"Home", PASSWORD)])
    w.do("join", id="Home")
    before = w.changes
    w.nm.active = None
    w.nm._to(30, 42)
    w.until(lambda: w.state()["name"] is None and w.changes > before)


def test_networkmanager_missing_and_restarting(real):
    w = real(saved=[(b"Home", PASSWORD)])
    w.do("join", id="Home")
    before = w.changes
    w.linux.remove(NM)

    def gone():
        try:
            w.state()
        except ServiceError as exc:
            return str(exc) == "Wi-Fi is not\navailable"
    w.until(gone)
    assert w.changes > before
    for call, args in (("scan", {}), ("join", {"id": "Home"}), ("power", {"on": True}), ("forget", {"id": "Home"})):
        w.fails("Wi-Fi is not\navailable", call, **args)
    before = w.changes
    w.linux.add(NM, w.nm)
    w.until(lambda: not gone() and w.changes > before)
    assert w.state()["name"] == "Home"


def test_networkmanager_dies_while_joining(real):
    w = real()
    w.do("scan")
    w.nm.silent = True
    threading.Timer(0.05, w.linux.remove, [NM]).start()
    begin = time.monotonic()
    w.fails("Wi-Fi is not\navailable", "join", id="Home", password=PASSWORD)
    assert time.monotonic() - begin < 0.5


def test_a_device_without_wifi(real):
    w = real()
    w.nm.do_GetDevices = lambda path: [FakeNM.ROOT + "/Devices/1"]
    with pytest.raises(ServiceError, match="Wi-Fi is not\navailable"):
        w.state()


def test_known_networks_out_of_reach_can_be_joined_and_forgotten(real):
    w = real(saved=[(b"Away", "x"), (b"Home", PASSWORD), (b"Home", "twice")])
    w.fails("No answer", "join", id="Away")
    assert len(w.nm.saved) == 3
    w.do("forget", id="Home"), w.do("forget", id="Never seen")
    assert len(w.nm.saved) == 1


def test_only_real_news_are_told(real):
    w = real()
    w.state()
    w.until(lambda: w.changes >= 1)
    before = w.changes
    for _ in range(20):
        w.linux.signal(NM, FakeNM.RADIO, "org.freedesktop.DBus.Properties", "PropertiesChanged", NM + ".AccessPoint", {"Strength": 5}, [])
    time.sleep(0.1)
    assert w.changes == before


def test_hidden_networks_are_kept_as_hidden(real):
    """Otherwise NetworkManager would not find them again after the next start."""
    w = real()
    w.do("join", id="secretlab", password=PASSWORD, hidden=True)
    w.do("join", id=w.network("Cafe")["id"])
    assert [s["802-11-wireless"].get("hidden", False) for s in w.nm.saved.values()] == [True, False]


# -- the country -------------------------------------------------------------------------------------

class System:
    """raspi-config and iw."""

    def __init__(self, tmp, there=True, cmdline="root=x rootwait\n", iw="global\ncountry 00: DFS-UNSET\n"):
        self.ran, self.iw, self.works = [], iw, True
        self.cmdline = tmp / "cmdline.txt"
        self.cmdline.write_text(cmdline)
        names = tmp / "iso3166.tab"
        names.write_text("#comment\nDE\tGermany\nAX\t\u00c5land Islands\nUS\tUnited States\nGB\tBritain (UK)\n", encoding="utf-8")
        self.country = Country(run=self.run, which=lambda name: name if there else None, cmdline=self.cmdline, names=names)

    def run(self, command, **options):
        self.ran.append(command)
        out = self.iw if command[0] == "iw" else ""
        return subprocess.CompletedProcess(command, 0 if self.works else 1, stdout=out)


def test_country_of_the_system(tmp_path):
    assert System(tmp_path).country.get() is None
    assert System(tmp_path, cmdline="a cfg80211.ieee80211_regdom=GB b\n").country.get() == "GB"
    assert System(tmp_path, iw="global\ncountry FR: DFS-ETSI\n\tx\nphy#0\ncountry 99: x\n").country.get() == "FR"      # Imager's way
    assert System(tmp_path, there=False).country.get() == ""       # no Raspberry Pi OS: nothing to ask
    assert System(tmp_path, iw="").country.get() is None


def test_country_is_set_with_raspi_config(tmp_path):
    s = System(tmp_path)
    assert [c["id"] for c in s.country.all()] == ["DE", "GB", "US", "AX"]
    s.country.set("GB")
    assert s.ran == [["raspi-config", "nonint", "do_wifi_country", "GB"]] and s.country.get() == "GB"
    s.works = False
    with pytest.raises(ServiceError, match="did not work"):
        s.country.set("US")
