"""The Linux under Shuffy OS: programs that use it as the real services do, on the emulated device."""

import shutil
import textwrap
import time

import pytest

from shuffy_emulator import mpd, paths, sound
from test_device import SOFTWARE, emu, log, until  # noqa: F401

HELP = '''
import os, socket, subprocess, sys, threading, time, traceback
from pathlib import Path
from jeepney import DBusAddress, MatchRule, new_method_call, new_method_return, message_bus, Properties, HeaderFields, MessageType
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import unwrap_msg, DBusErrorResponse
NM, NMP = "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager"
bus = open_dbus_connection("SYSTEM")
def call(name, path, interface, method, types="", *args):
    return unwrap_msg(bus.send_and_get_reply(new_method_call(DBusAddress(path, name, interface), method, types or None, args), timeout=10))
def get(name, path, interface, prop):
    return call(name, path, "org.freedesktop.DBus.Properties", "Get", "ss", interface, prop)[0][1]
def put(name, path, interface, prop, value):
    call(name, path, "org.freedesktop.DBus.Properties", "Set", "ssv", interface, prop, value)
def error(*args):
    try: call(*args)
    except DBusErrorResponse as exc: return exc.name
    raise AssertionError("no error")
def until(fn, seconds=10):
    end = time.monotonic() + seconds
    while not (v := fn()):
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)
    return v
def mpd(*lines):
    s = socket.create_connection(("127.0.0.1", 6600), timeout=5); f = s.makefile("r", encoding="utf-8"); f.readline(); out = []
    for line in lines:
        s.sendall(line.encode() + b"\\n")
        while True:
            l = f.readline()
            if not l: raise ConnectionError("MPD hung up")
            l = l.rstrip("\\n"); out.append(l)
            if l == "OK" or l.startswith("ACK"): break
    s.close(); return out
'''

ASOUND = """
pcm.shuffy { type plug slave.pcm "volume" }
pcm.volume { type softvol slave.pcm "mix" control { name "Shuffy Playback Volume" card sndrpihifiberry } min_dB -60.0 max_dB -9.0 resolution 256 }
pcm.mix { type dmix ipc_key 4711 slave.pcm "hw:sndrpihifiberry" }
pcm.shuffy_bluetooth { type plug slave.pcm "ears" }
pcm.ears { type softvol slave.pcm "bluealsa" control { name "Shuffy Bluetooth Playback Volume" card sndrpihifiberry } min_dB -60.0 max_dB -9.0 resolution 256 }
"""
MPD = """
music_directory "/srv/music"
playlist_directory "/srv/music/playlists"
audio_output { type "alsa" name "wired" device "shuffy" mixer_type "none" }
audio_output { type "alsa" name "bluetooth" device "shuffy_bluetooth" mixer_type "none" enabled "no" }
"""


@pytest.fixture
def linux(emu, tmp_path):
    """Runs a program as the firmware, with Linux around it. It says "fine" at the end."""
    def run(code):
        folder = tmp_path / "linux"
        shutil.copytree(SOFTWARE, folder, ignore=shutil.ignore_patterns("__pycache__", ".venv", "tests", "apps"))
        code = HELP + "try:\n" + textwrap.indent(textwrap.dedent(code), "    ") + "\n    print('fine', flush=True)\n" \
            "except BaseException: traceback.print_exc(); print('failed', flush=True)\ntime.sleep(600)\n"
        (folder / "shuffy" / "core" / "__main__.py").write_text(code, encoding="utf-8")
        (folder / "etc" / "asound-os.conf").write_text(ASOUND)
        (folder / "etc" / "mpd-os.conf").write_text(MPD)
        emu.ask("load", source=str(folder))
        emu.ask("on")
        return emu
    yield run


def fine(emu, seconds=40):
    until(lambda: "fine" in log(emu).splitlines() or "failed" in log(emu).splitlines(), seconds)
    assert "failed" not in log(emu).splitlines() and "emulator: " not in log(emu), log(emu)


WIFI = '''
devices = call(NM, NMP, NM, "GetDevices")[0]
wlan = next(d for d in devices if get(NM, d, NM + ".Device", "DeviceType") == 2)
state = lambda: get(NM, wlan, NM + ".Device", "State")
until(lambda: state() == 100)                                       # home is known
config = get(NM, wlan, NM + ".Device", "Ip4Config")
assert get(NM, config, NM + ".IP4Config", "AddressData")[0]["address"] == ("s", "192.168.1.23")
last = get(NM, wlan, NM + ".Device.Wireless", "LastScan")
call(NM, wlan, NM + ".Device.Wireless", "RequestScan", "a{sv}", {})
call(NM, wlan, NM + ".Device.Wireless", "RequestScan", "a{sv}", {})      # fine, although it is searching
until(lambda: get(NM, wlan, NM + ".Device.Wireless", "LastScan") != last)
points = {}
for p in call(NM, wlan, NM + ".Device.Wireless", "GetAllAccessPoints")[0]:
    points.setdefault(bytes(get(NM, p, NM + ".AccessPoint", "Ssid")).decode(), []).append(p)
assert len(points["Home"]) == 2 and "" in points and get(NM, points["School"][0], NM + ".AccessPoint", "RsnFlags") & 0x200

bus.send_and_get_reply(message_bus.AddMatch(MatchRule(type="signal", interface=NM + ".Device", member="StateChanged", path=wlan)))
def join(name, password=None):
    """The reason it failed, or None."""
    settings = {"802-11-wireless": {"ssid": ("ay", name.encode())}}
    if password is not None: settings["802-11-wireless-security"] = {"key-mgmt": ("s", "wpa-psk"), "psk": ("s", password)}
    path, active = call(NM, NMP, NM, "AddAndActivateConnection", "a{sa{sv}}oo", settings, wlan, points[name][0])
    while True:
        m = bus.receive(timeout=10)
        if m.header.message_type is MessageType.signal and m.header.fields[HeaderFields.member] == "StateChanged":
            new, old, reason = m.body
            if new == 100: return path, None
            if new == 120: return path, reason
path, reason = join("Büro 5", "wrong password"); assert reason == 53, reason       # WPA3: as if it did not answer
call(NM, path, NM + ".Settings.Connection", "Delete")
until(lambda: state() == 100)
path, reason = join("Home", "wrong password"); assert reason == 7, reason           # WPA2
call(NM, path, NM + ".Settings.Connection", "Delete")
until(lambda: state() == 100)                                       # back home by itself
assert get(NM, get(NM, get(NM, wlan, NM + ".Device", "ActiveConnection"), NM + ".Connection.Active", "Connection"), NM + ".Settings.Connection", "Unsaved") is False
assert join("Far Away", "shuffy123")[1] == 53
assert error(NM, NMP, NM, "AddAndActivateConnection", "a{sa{sv}}oo", {"802-11-wireless": {"ssid": ("ay", b"Home")},
             "802-11-wireless-security": {"psk": ("s", "short")}}, wlan, points["Home"][0]) == NM + ".Settings.Connection.InvalidProperty"
assert error(NM, NMP, NM, "AddAndActivateConnection", "s", "x") == "org.freedesktop.DBus.Error.InvalidArgs"
path, reason = join("Büro 5", "kaese & brot"); assert reason is None
assert "psk" not in call(NM, path, NM + ".Settings.Connection", "GetSettings")[0].get("802-11-wireless-security", {})
assert join("Cafe")[1] is None
put(NM, NMP, NM, "WirelessEnabled", ("b", False)); assert state() == 20
try: socket.getaddrinfo("example.org", 80); raise AssertionError("online")
except socket.gaierror: pass
put(NM, NMP, NM, "WirelessEnabled", ("b", True)); assert state() == 20                  # not ready yet
assert error(NM, wlan, NM + ".Device.Wireless", "RequestScan", "a{sv}", {}) == NM + ".Device.NotAllowed"
last = get(NM, wlan, NM + ".Device.Wireless", "LastScan"); until(lambda: state() == 30)
call(NM, wlan, NM + ".Device.Wireless", "RequestScan", "a{sv}", {})
assert not call(NM, wlan, NM + ".Device.Wireless", "GetAllAccessPoints")[0] and get(NM, wlan, NM + ".Device.Wireless", "LastScan") == last
until(lambda: get(NM, wlan, NM + ".Device.Wireless", "LastScan") != last); assert call(NM, wlan, NM + ".Device.Wireless", "GetAllAccessPoints")[0]
until(lambda: state() == 100)
print("saved", len(call(NM, NMP + "/Settings", NM + ".Settings", "ListConnections")[0]), flush=True)
until(lambda: state() != 100, 20)                                   # the test takes the network away
until(lambda: error(NM, NMP, NM, "GetDevices") == "org.freedesktop.DBus.Error.ServiceUnknown" if not alive() else False, 20)
until(alive, 20)
until(lambda: state() == 100)
'''
ALIVE = '''
def alive():
    return call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", "s", NM)[0]
'''


def test_wifi(linux):
    emu = linux(ALIVE + WIFI)
    until(lambda: "saved" in log(emu) or "failed" in log(emu), 40)
    assert "saved 4" in log(emu), log(emu)      # home, far away, the office, the cafe
    for n in ("Home", "Cafe", "Büro 5"):
        emu.ask("break", what=n)
    until(lambda: emu.ask("status")["network"] is None)
    until(lambda: not emu.ask("world")["online"])
    emu.ask("mend", what="Home")
    until(lambda: emu.ask("status")["network"] == "Home")
    emu.ask("break", what="NetworkManager")
    time.sleep(0.5)
    emu.ask("mend", what="networkmanager")
    fine(emu)


BLUETOOTH = '''
B, HCI, D = "org.bluez", "/org/bluez/hci0", "org.bluez.Device1"
objects = lambda name="org.bluez", path="/": call(name, path, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]
find = lambda name: next((p for p, o in objects().items() if D in o and o[D]["Alias"][1] == name), None)
until(lambda: get(B, HCI, "org.bluez.Adapter1", "Powered")); assert not find("Big Cans")      # BlueZ switches it on itself
call(B, "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", "os", "/agent", "NoInputNoOutput")
call(B, "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", "o", "/agent")
assert error(B, HCI, "org.bluez.Adapter1", "StopDiscovery") == "org.bluez.Error.Failed"
call(B, HCI, "org.bluez.Adapter1", "SetDiscoveryFilter", "a{sv}", {"Transport": ("s", "bredr")})
call(B, HCI, "org.bluez.Adapter1", "StartDiscovery")
cans, lost = until(lambda: find("Big Cans")), until(lambda: find("Lost Buds"))
board = until(lambda: find("Desk Keyboard")); call(B, HCI, "org.bluez.Adapter1", "StopDiscovery")
audio = lambda p: get(B, p, D, "Class") >> 8 & 31 == 4
assert audio(cans) and not audio(board) and get(B, cans, D, "UUIDs") == []          # these say what they can do only later
assert error(B, lost, D, "Pair") == "org.bluez.Error.ConnectionAttemptFailed"
print("pair", flush=True); until(lambda: Path("/var/tmp/go").exists())
assert error(B, cans, D, "Pair") == "org.bluez.Error.AuthenticationRejected"
print("refused", flush=True); until(lambda: not Path("/var/tmp/go").exists())
call(B, cans, D, "Pair"); assert "0000110b-0000-1000-8000-00805f9b34fb" in get(B, cans, D, "UUIDs"); assert error(B, cans, D, "Pair") == "org.bluez.Error.AlreadyExists"
put(B, cans, D, "Trusted", ("b", True)); call(B, cans, D, "Connect")
pcms = lambda: [o["org.bluealsa.PCM1"]["Device"][1] for o in objects("org.bluealsa", "/org/bluealsa").values() if "org.bluealsa.PCM1" in o]
until(pcms); assert pcms() == [cans]
call(B, HCI, "org.bluez.Adapter1", "StartDiscovery"); buds = until(lambda: find("Pocket Buds")); call(B, HCI, "org.bluez.Adapter1", "StopDiscovery")
call(B, buds, D, "Pair"); call(B, buds, D, "Connect"); until(lambda: len(pcms()) == 2); assert get(B, cans, D, "Connected")      # two at once
call(B, buds, D, "Disconnect"); assert pcms() == [cans]
print("connected", flush=True)
until(lambda: not get(B, cans, D, "Connected"), 20); assert not pcms()
print("lost", flush=True)
until(lambda: get(B, cans, D, "Connected"), 20)                     # comes back by itself, because it is trusted
put(B, HCI, "org.bluez.Adapter1", "Powered", ("b", False))
assert not get(B, cans, D, "Connected") and error(B, cans, D, "Connect") == "org.bluez.Error.NotReady"
put(B, HCI, "org.bluez.Adapter1", "Powered", ("b", True)); until(lambda: get(B, cans, D, "Connected"))
call(B, HCI, "org.bluez.Adapter1", "RemoveDevice", "o", cans); assert not find("Big Cans")
'''


def test_bluetooth(linux):
    emu = linux(BLUETOOTH)
    says = lambda text: until(lambda: text in log(emu).splitlines() or "failed" in log(emu).splitlines(), 40)
    go = paths.CARD / "var/tmp/go"
    says("pair")
    emu.ask("break", what="pairing")
    go.touch()
    says("refused")
    emu.ask("mend", what="pairing")
    go.unlink()
    says("connected")
    assert emu.ask("status")["headphones"] == "Big Cans"
    emu.ask("break", what="big cans")
    says("lost")
    emu.ask("mend", what="Big Cans")
    fine(emu)


SOUND = '''
ALSA = "name='Shuffy Playback Volume'"
def amixer(*args): return subprocess.run(["amixer", "-c", "sndrpihifiberry", *args], capture_output=True, text=True)
silent = lambda device: subprocess.run(["aplay", "-q", "-D", device, "-t", "raw", "-f", "S32_LE", "-r", "48000", "-c", "2", "-"], input=bytes(8), capture_output=True)
assert amixer("cget", ALSA).returncode == 1                         # no control before a device was opened
assert silent("shuffy").returncode == 0 and "  : values=255,255" in amixer("cget", ALSA).stdout
assert amixer("cset", ALSA, "144").returncode == 0 and "  : values=144,144" in amixer("cget", ALSA).stdout
assert silent("shuffy_bluetooth").returncode == 1                   # no headphones
assert subprocess.run(["systemctl", "start", "mpd"]).returncode == 0       # as Shuffy OS does. The older shuffy.service has started it already
until(lambda: mpd("ping") == ["OK"])
songs = [l[6:] for l in mpd("listallinfo") if l.startswith("file: ")]
assert "demo/über.wav" in songs and "Title: Über" in mpd("listallinfo") and "Artist: Émile Noir" in mpd("listallinfo")
said = mpd("command_list_begin\\nupdate\\nstatus\\ncommand_list_end"); assert sum(l.startswith("updating_db: ") for l in said) == 2, said
until(lambda: not any(l.startswith("updating_db") for l in mpd("status")))
lists = Path("/srv/music/playlists"); lists.rename(Path("/srv/music/away")); assert mpd("listplaylists")[-1].startswith("ACK [52@0]"); Path("/srv/music/away").rename(lists)
assert mpd("listplaylists")[0] == "playlist: Evening" and "file: gone/not here.wav" in mpd('listplaylist "Evening"')
assert mpd('listplaylist "no"') == ["ACK [50@0] {listplaylist} No such playlist"]
assert "outputname: bluetooth" in mpd("outputs") and mpd("setvol 5") == ["ACK [52@0] {setvol} problems setting volume"]
news = socket.create_connection(("127.0.0.1", 6600)); inp = news.makefile("r"); inp.readline(); news.settimeout(10)
news.sendall(b"idle player output database\\n")
assert mpd("command_list_begin\\nclear\\nadd \\"demo/untitled.wav\\"\\nadd \\"demo/night bus.wav\\"\\nplay 0\\ncommand_list_end") == ["OK"]
assert inp.readline() == "changed: player\\n" and inp.readline() == "OK\\n"
news.sendall(b"idle player output database\\n"); news.sendall(b"noidle\\n")
assert inp.readline() in ("changed: player\\n", "OK\\n")
assert "state: play" in mpd("status")
(Path("/srv/music") / "new.wav").write_bytes((Path("/srv/music") / "demo/untitled.wav").read_bytes())
news2 = socket.create_connection(("127.0.0.1", 6600)); inp2 = news2.makefile("r"); inp2.readline(); news2.settimeout(10)
news2.sendall(b"idle database\\n"); time.sleep(0.5); (Path("/srv/music") / "newer.wav").touch()
assert inp2.readline() == "changed: database\\n" and "file: newer.wav" in mpd("listall")
assert mpd("command_list_begin\\nping\\nadd nothing\\ncommand_list_end") == ["ACK [50@1] {add} No such directory"]
mpd("pause 1", "disableoutput 0", "enableoutput 1", "play"); s = mpd("status")
assert "state: pause" in s and any(l.startswith("error: Failed to open") for l in s), s
mpd("disableoutput 1", "enableoutput 0", "play"); assert "state: play" in mpd("status")
print("playing", flush=True); until(lambda: "state: pause" in mpd("status"), 20)       # the sound card goes
print("broken", flush=True)
def gone():
    try: mpd("ping")
    except OSError: return True
until(gone, 20)
assert subprocess.run(["systemctl", "start", "mpd"]).returncode == 1
print("gone", flush=True); until(lambda: subprocess.run(["systemctl", "start", "mpd"]).returncode == 0, 20)
s = mpd("status"); assert "state: pause" in s and "playlistlength: 2" in s, s
import shutil; assert shutil.disk_usage("/srv/music").free > 10**9
print("full", flush=True); until(lambda: shutil.disk_usage("/srv/music").free == 0, 20)
for write in (lambda: Path("/var/tmp/x").write_text("x"), lambda: Path("/var/tmp/y").mkdir()):
    try: write(); raise AssertionError("there was room")
    except OSError as exc: assert exc.errno == 28
call("org.freedesktop.hostname1", "/org/freedesktop/hostname1", "org.freedesktop.hostname1", "SetStaticHostname", "sb", "my-shuffy", False)
assert Path("/etc/hostname").read_text() == "my-shuffy\\n"
assert "PRETTY_NAME" in open("/etc/os-release").read() and "bookworm" in Path("/etc/os-release").read_text()
'''


def test_sound_music_and_card(linux):
    emu = linux(SOUND)
    says = lambda text: until(lambda: text in log(emu).splitlines() or "failed" in log(emu).splitlines(), 40)
    says("playing")
    assert "wired at -31.2 dB" in emu.ask("status")["sound"]
    emu.ask("break", what="dac")
    says("broken")
    emu.ask("mend", what="dac")
    emu.ask("break", what="mpd")
    says("gone")
    emu.ask("mend", what="mpd")
    says("full")
    emu.ask("break", what="card")
    fine(emu)


def test_sound_settings_of_the_firmware():
    pcms = sound.read('''
        pcm.shuffy { type plug slave.pcm "volume" }   # comment }
        pcm.volume { type softvol slave.pcm "fixed" control { name "Some Playback Volume" card sndrpihifiberry } min_dB -60.0 max_dB -9.0 resolution 256 }
        pcm.fixed { type hw card sndrpihifiberry }
        pcm.ears { type plug slave.pcm "bluealsa:DEV=00:00" }
        pcm.pair { type softvol slave.pcm "ears" control.name "Ears" max_dB -3 }''')
    assert pcms["shuffy"] == sound.Pcm("Some Playback Volume", False, -60, -9, 255)
    assert pcms["pair"].bluetooth and pcms["pair"].control == "Ears" and pcms["pair"].high == -3
    settings = mpd.Settings.read((SOFTWARE / "etc/mpd.conf.shuffy").read_text())
    assert settings.outputs == [mpd.Output()] and settings.playlists == "/var/lib/mpd/playlists"


@pytest.mark.parametrize("line, found", [('add "a \\"b\\" \\\\ c.mp3"', ["add", 'a "b" \\ c.mp3']), ("add Don't.mp3", ["add", "Don't.mp3"]),
                                         ('listplaylist ""', ["listplaylist", ""])])
def test_words_of_mpd(line, found):
    assert mpd.words(line) == found
