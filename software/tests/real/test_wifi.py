"""Real NetworkManager on one pretend radio, a real access point (hostapd) with a few networks on another."""

import subprocess
import time
from pathlib import Path

import pytest
from conftest import run, until

from shuffy.bus import Bus
from shuffy.core.services import ServiceError
from shuffy.services.wifi import WifiService

PASSWORD = "it's \"quoted\" & 1"
NETWORKS = f"""
interface=wlan1
driver=nl80211
hw_mode=g
channel=1
ssid=Home
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase={PASSWORD}
bss=wlan1_1
ssid2=P"Caf\\xc3\\xa9"
bss=wlan1_2
ssid=School
wpa=2
wpa_key_mgmt=WPA-EAP
rsn_pairwise=CCMP
ieee8021x=1
auth_server_addr=127.0.0.1
auth_server_port=1812
auth_server_shared_secret=x
bss=wlan1_3
ssid=New Kind
wpa=2
wpa_key_mgmt=SAE
rsn_pairwise=CCMP
ieee80211w=2
sae_password={PASSWORD}
bss=wlan1_4
ssid=Hidden
ignore_broadcast_ssid=1
bss=wlan1_5
ssid=Both Kinds
wpa=2
wpa_key_mgmt=WPA-PSK SAE
rsn_pairwise=CCMP
ieee80211w=1
wpa_passphrase={PASSWORD}
bss=wlan1_6
ssid=No Address
bss=wlan1_7
ssid=Hidden Safe
ignore_broadcast_ssid=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase={PASSWORD}
"""


class AccessPoint:
    def __init__(self, folder):
        self.folder = folder

    def start(self):
        with open(self.folder / "log", "w") as log:
            self.program = subprocess.Popen(["ip", "netns", "exec", "ap", "hostapd", str(self.folder / "hostapd.conf")],
                                            stdout=log, stderr=subprocess.STDOUT)
        until(lambda: "AP-ENABLED" in (self.folder / "log").read_text())

    def stop(self):
        self.program.terminate()
        self.program.wait(10)


def ap(*args, **options):
    return run("ip", "netns", "exec", "ap", *args, **options)


@pytest.fixture(scope="module", autouse=True)
def around(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ap")
    run("modprobe", "mac80211_hwsim", "radios=2")
    until(lambda: Path("/sys/class/net/wlan1").exists())
    run("ip", "netns", "add", "ap")
    phy = Path("/sys/class/net/wlan1/phy80211").resolve().name
    run("iw", "phy", phy, "set", "netns", "name", "ap")
    (folder / "hostapd.conf").write_text(NETWORKS)
    point = AccessPoint(folder)
    point.start()
    programs = []
    names = ["wlan1"] + [f"wlan1_{i}" for i in (1, 3, 5, 4, 7)]
    for i, name in enumerate(names):
        ap("ip", "address", "add", f"10.9.{i}.1/24", "dev", name)
        programs.append(subprocess.Popen(["ip", "netns", "exec", "ap", "dnsmasq", "-k", "--port=0", f"--interface={name}", "--bind-interfaces",
                                          f"--dhcp-range=10.9.{i}.10,10.9.{i}.99", "--conf-file=/dev/null", f"--dhcp-leasefile={folder}/{name}",
                                          f"--pid-file={folder}/{name}.pid"]))
    Path("/etc/NetworkManager/conf.d/test.conf").write_text("[keyfile]\nunmanaged-devices=interface-name:en*;interface-name:eth*\n")
    run("systemctl", "restart", "NetworkManager")
    yield point
    point.stop()
    for p in programs:
        p.kill()


@pytest.fixture
def wifi():
    for path in Path("/etc/NetworkManager/system-connections").glob("*"):
        run("nmcli", "connection", "delete", "path", "x", check=False)
    bus = Bus()
    service = WifiService(bus)
    until(lambda: alive(service), 15)
    for n in names(run("nmcli", "-t", "-f", "UUID,TYPE", "connection")):
        run("nmcli", "connection", "delete", "uuid", n)
    yield service
    service.close(), bus.close()


def names(text):
    return [line.split(":")[0] for line in text.splitlines() if "wireless" in line]


def alive(service):
    try:
        return service.state()
    except ServiceError:
        return None


def do(service, call, **args):
    return service.calls[call].run(args)


def fails(service, text, call, **args):
    begin = time.monotonic()
    with pytest.raises(ServiceError) as caught:
        do(service, call, **args)
    assert str(caught.value) == text, f"after {time.monotonic() - begin:.1f} s"


def scan(service, want="Home"):
    return until(lambda: (f := {n["name"]: n for n in do(service, "scan")}) and want in f and f, 25)


def test_search(wifi):
    found = scan(wifi)
    assert set(found) == {"Home", "Café", "School", "New Kind", "Both Kinds", "No Address"}
    assert {n for n, f in found.items() if not f["secure"]} == {"Café", "No Address"}
    assert {n for n, f in found.items() if not f["supported"]} == {"School"}
    assert all(f["strength"] == 4 and not f["known"] and not f["connected"] for f in found.values())


@pytest.mark.parametrize("name, password", [("Home", PASSWORD), ("Café", None), ("New Kind", PASSWORD), ("Both Kinds", PASSWORD)], ids=["wpa2", "open", "wpa3", "both"])
def test_join(wifi, name, password):
    scan(wifi, name)
    told = []
    wifi.changed = lambda: told.append(1)
    do(wifi, "join", id=name, password=password)
    assert wifi.state()["name"] == name and wifi.state()["address"].startswith("10.9.") and told
    found = scan(wifi, name)[name]
    assert found["connected"] and found["known"]
    do(wifi, "forget", id=name)
    until(lambda: wifi.state()["name"] is None)
    assert not scan(wifi, name)[name]["known"]


HIDDEN = pytest.mark.parametrize("name, password", [("Hidden", None), ("Hidden Safe", PASSWORD)], ids=["open", "wpa2"])


@HIDDEN
def test_hidden_network(wifi, name, password):
    scan(wifi)
    if password:
        fails(wifi, "Wrong password", "join", id=name, password="not the password", hidden=True)
    do(wifi, "join", id=name, password=password, hidden=True)
    assert wifi.state()["name"] == name and wifi.state()["address"].startswith("10.9.")


@HIDDEN
def test_hidden_network_is_found_again(wifi, name, password):
    """As at the next start of the device."""
    do(wifi, "join", id=name, password=password, hidden=True)
    run("systemctl", "stop", "NetworkManager"), run("systemctl", "restart", "wpa_supplicant"), run("systemctl", "start", "NetworkManager")
    begin = time.monotonic()
    until(lambda: (alive(wifi) or {}).get("name") == name, 50)
    print(f"back after {time.monotonic() - begin:.0f} s")


def test_hidden_network_that_is_not_there(wifi):
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    fails(wifi, "No answer", "join", id="Not There", password=PASSWORD, hidden=True)
    until(lambda: wifi.state()["name"] == "Home", 20)       # NetworkManager goes back by itself
    assert len(names(run("nmcli", "-t", "-f", "UUID,TYPE", "connection"))) == 1


@pytest.mark.parametrize("name", ["Home", "New Kind", "Both Kinds"], ids=["wpa2", "wpa3", "both"])
def test_wrong_password(wifi, name):
    scan(wifi, name)
    fails(wifi, "Wrong password", "join", id=name, password="not the password")
    assert names(run("nmcli", "-t", "-f", "UUID,TYPE", "connection")) == []
    do(wifi, "join", id=name, password=PASSWORD)            # the next try works
    assert wifi.state()["name"] == name


def test_wrong_password_for_a_known_network_keeps_the_old_one(wifi):
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    fails(wifi, "Wrong password", "join", id="Home", password="not the password")
    assert len(names(run("nmcli", "-t", "-f", "UUID,TYPE", "connection"))) == 1
    until(lambda: wifi.state()["name"] == "Home", 20)       # NetworkManager goes back by itself


def test_from_one_to_the_other(wifi):
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    do(wifi, "join", id="Café")
    assert wifi.state()["name"] == "Café"
    do(wifi, "join", id="Home")
    assert wifi.state()["name"] == "Home"


def test_nobody_gives_an_address(wifi):
    wifi._join_s = 6.0
    scan(wifi, "No Address")
    fails(wifi, "No answer", "join", id="No Address")
    assert names(run("nmcli", "-t", "-f", "UUID,TYPE", "connection")) == []


def test_off_and_on(wifi, around):
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    do(wifi, "power", on=False)
    until(lambda: wifi.state() == {"on": False, "name": None, "address": None, "country": ""})
    fails(wifi, "Wi-Fi is off", "scan")
    around.stop()           # "off" is for every radio of a computer, so also for the one of the access point
    do(wifi, "power", on=True)
    around.start()
    until(lambda: wifi.state()["name"] == "Home" and wifi.state()["address"], 25)


def test_networkmanager_restarts(wifi):
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    told = []
    wifi.changed = lambda: told.append(alive(wifi))
    run("systemctl", "stop", "NetworkManager")
    until(lambda: told and told[-1] is None)
    run("systemctl", "start", "NetworkManager")
    until(lambda: told[-1] and told[-1]["name"] == "Home", 25)


def test_out_of_range(wifi, around):
    """The last one: the access point goes off."""
    scan(wifi)
    do(wifi, "join", id="Home", password=PASSWORD)
    around.stop()
    until(lambda: wifi.state()["name"] is None, 30)
    fails(wifi, "No answer", "join", id="Home")
