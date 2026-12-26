"""NetworkManager, BlueZ, BlueALSA and hostnamed on the emulated bus, and the made-up air around the shuffy.

What they say follows their documentation, and what the framework's tests saw on a real Debian 13 with
pretend radios (software/tests/real). It has not been compared with a real Pi. The times are shorter than real ones. No radio of this computer is used.
"""

import asyncio
import contextlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .bus import ERROR, Bus, Fault, Interface, Method, Property, Service

NM, NM_PATH = "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager"
DEVICE, WIRELESS, AP = NM + ".Device", NM + ".Device.Wireless", NM + ".AccessPoint"
SETTINGS, CONNECTION, ACTIVE, IP4 = NM + ".Settings", NM + ".Settings.Connection", NM + ".Connection.Active", NM + ".IP4Config"
WLAN = NM_PATH + "/Devices/2"
BLUEZ, HCI = "org.bluez", "/org/bluez/hci0"
BLUEALSA = "org.bluealsa"
A2DP_SINK = "0000110b-0000-1000-8000-00805f9b34fb"
PSK, SAE, EAP = 0x188, 0x488, 0x288         # key management bits of an access point, with CCMP
SCAN_S, STEP_S, LOST_S, PAIR_S, FOUND_S = 1.5, 0.15, 2.5, 0.8, 0.4
WAKE_S = 0.6            # a radio that was just switched on is not ready at once
GONE_S = 30.0           # an unpaired device is forgotten this long after the search ended


@dataclass
class Network:
    name: str
    strength: int
    rsn: int = PSK
    password: str = "shuffy123"
    address: str = "192.168.1.23"
    answers: bool = True        # False: it is seen, but too far away to join
    times: int = 1              # access points with this name


@dataclass
class Gadget:
    address: str
    name: str
    uuids: tuple[str, ...] = (A2DP_SINK, "0000111e-0000-1000-8000-00805f9b34fb")
    icon: str = "audio-headphones"
    kind: int = 0x240404        # Class: headphones
    shy: bool = False           # says what it can do only when it is paired
    answers: bool = True

    @property
    def path(self) -> str:
        return f"{HCI}/dev_{self.address.replace(':', '_')}"


NETWORKS = [Network("Home", 82, times=2), Network("Cafe", 61, 0, "", "10.0.0.7"), Network("School", 45, EAP),
            Network("Büro 5", 38, PSK | SAE, "kaese & brot"), Network("", 30), Network("Far Away", 12, answers=False)]
GADGETS = [Gadget("00:1B:66:00:00:01", "Pocket Buds"), Gadget("00:1B:66:00:00:02", "Big Cans", shy=True),
           Gadget("00:1B:66:00:00:03", "Lost Buds", answers=False),
           Gadget("00:1B:66:00:00:04", "Desk Keyboard", ("00001124-0000-1000-8000-00805f9b34fb",), "input-keyboard", 0x002540)]

# what `emu break` can break here, besides the name of a network or of headphones
BREAKS = {
    "networkmanager": "NetworkManager is not running",
    "internet": "Wi-Fi connects, but there is no internet behind it",
    "bluez": "BlueZ is not running",
    "pairing": "headphones refuse to pair",
    "a2dp": "headphones connect, but never get a sound connection",
    "busy": "another app is using the headphones for its sound",
}


class Radios:
    def __init__(self, bus: Bus, say, broken: set[str]):
        self.bus, self.say, self.broken = bus, say, broken
        self.on_change = lambda: None           # the network or the headphones are others now
        self.on_headphones_gone = lambda: None
        self.nm = Service(bus, NM, "/org/freedesktop")
        self.bluez = Service(bus, BLUEZ, "/")
        self.bluealsa = Service(bus, BLUEALSA, "/org/bluealsa")
        self.host = Service(bus, "org.freedesktop.hostname1")
        self.profiles: dict[str, dict] = {}     # NetworkManager's saved connections: object path -> settings
        self.paired: dict[str, dict] = {}       # address -> {"trusted": bool}
        self.wifi_on = True
        self.network: Network | None = None     # the one shuffy is connected to
        self.connected: list[str] = []          # addresses of the headphones and the like, those that came last at the end
        self._file: Path | None = None
        self._hostname_file: Path | None = None
        self._number = 0
        self._join: asyncio.Task | None = None
        self._scan: asyncio.Task | None = None
        self._last_scan = 0.0
        self._waking: asyncio.Task | None = None
        self._switching = False                 # the Bluetooth radio is being switched on or off
        self._searching: set[str] = set()
        self._agent: tuple[str, str] | None = None
        self._tasks: set[asyncio.Task] = set()
        bus.on_left.append(self._client_left)

    # -- Linux starts and ends ----------------------------------------------------------------
    def start(self, card: Path):
        """The services start. What they saved is on the card."""
        self._file = card / "var" / "lib" / "emulator-radios.json"
        self._hostname_file = card / "etc" / "hostname"
        try:
            saved = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):       # a new card: set up at home, as with Raspberry Pi Imager
            saved = {"wifi_on": True, "profiles": [["Home", self._home()]], "paired": {}}
        self._number = 0
        self.profiles = {f"{NM_PATH}/Settings/{self._next()}": _unpack(settings) for _, settings in saved["profiles"]}
        self.wifi_on, self.paired = saved["wifi_on"], saved["paired"]
        self._start_host()
        if "networkmanager" not in self.broken:
            self._start_nm()
        if "bluez" not in self.broken:
            self._start_bluez()

    def stop(self):
        for task in list(self._tasks):
            task.cancel()
        self._join = self._scan = self._waking = None
        self._switching = False
        self.network = self._agent = None
        self.connected = []
        self._searching.clear()
        for service in (self.nm, self.bluez, self.bluealsa, self.host):
            service.stop()

    def _home(self) -> dict:
        return _pack({"connection": {"id": ("s", "Home"), "uuid": ("s", str(uuid.uuid4())), "type": ("s", "802-11-wireless"), "autoconnect": ("b", True)},
                      "802-11-wireless": {"ssid": ("ay", b"Home"), "mode": ("s", "infrastructure")},
                      "802-11-wireless-security": {"key-mgmt": ("s", "wpa-psk"), "psk": ("s", NETWORKS[0].password)}})

    def _save(self):
        if self._file and self.host.owner:
            content = {"wifi_on": self.wifi_on, "paired": self.paired,
                       "profiles": [[_ssid(p).decode("utf-8", "replace"), _pack(p)] for p in self.profiles.values()]}
            self._file.write_text(json.dumps(content), encoding="utf-8")

    def _next(self) -> int:
        self._number += 1
        return self._number

    def _run(self, work) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _here(self, name: str) -> bool:
        return name.casefold() not in self.broken

    def online(self) -> bool:
        return self.network is not None and "internet" not in self.broken

    # -- things break and are mended ----------------------------------------------------------
    def changed(self, what: str, broken: bool):
        """`what` was just put into self.broken, or taken out."""
        if not self.host.owner:         # Linux is not running
            return
        if what == "networkmanager":
            if broken:
                self._cancel_join()
                self.nm.stop()
            else:
                self._start_nm()
        elif what == "bluez":
            if broken:
                self._lose_headphones()
                self.bluez.stop()
                self._searching.clear()
                self._agent = None
            else:
                self._start_bluez()
        elif network := next((n for n in NETWORKS if n.name and n.name.casefold() == what), None):
            if self.nm.owner:
                if broken and self.network is network:
                    self._disconnect(reason=8)
                    self._run(self._autoconnect())
                self._show_networks()
                if not broken and self.network is None:
                    self._run(self._autoconnect())
        elif gadget := next((g for g in GADGETS if g.name.casefold() == what), None):
            if self.bluez.owner:
                if broken:
                    self._lose_headphones(gadget)
                elif not broken:
                    self._run(self._come_back(gadget))
        self.on_change()

    # == NetworkManager ========================================================================
    def _start_nm(self):
        nm = self.nm
        nm.start()
        nm.add(NM_PATH, {NM: Interface({
            "GetDevices": Method("", "ao", lambda s: ([NM_PATH + "/Devices/1", WLAN],)),
            "GetAllDevices": Method("", "ao", lambda s: ([NM_PATH + "/Devices/1", WLAN],)),
            "AddAndActivateConnection": Method("a{sa{sv}}oo", "oo", self._add_and_activate),
            "ActivateConnection": Method("ooo", "o", self._activate),
            "DeactivateConnection": Method("o", "", self._deactivate),
        }, {
            "WirelessEnabled": Property("b", self.wifi_on, self._set_wifi), "WirelessHardwareEnabled": Property("b", True),
            "State": Property("u", 20), "Connectivity": Property("u", 1), "Version": Property("s", "1.42.4"),
            "Devices": Property("ao", [NM_PATH + "/Devices/1", WLAN]), "ActiveConnections": Property("ao", []),
            "PrimaryConnection": Property("o", "/"),
        })})
        nm.add(NM_PATH + "/Settings", {SETTINGS: Interface({
            "ListConnections": Method("", "ao", lambda s: (list(self.profiles),)),
            "AddConnection": Method("a{sa{sv}}", "o", lambda s, settings: (self._add_profile(settings),)),
        }, {"Connections": Property("ao", list(self.profiles)), "Hostname": Property("s", self.hostname())})})
        nm.add(NM_PATH + "/Devices/1", {DEVICE: _device("lo", 32, 100)})
        nm.add(WLAN, {DEVICE: _device("wlan0", 2, 30 if self.wifi_on else 20), WIRELESS: Interface({
            "RequestScan": Method("a{sv}", "", self._request_scan),
            "GetAccessPoints": Method("", "ao", lambda s: (self._points(hidden=False),)),
            "GetAllAccessPoints": Method("", "ao", lambda s: (self._points(),)),
        }, {"AccessPoints": Property("ao", []), "ActiveAccessPoint": Property("o", "/"), "LastScan": Property("x", -1),
            "Mode": Property("u", 2), "Bitrate": Property("u", 0), "HwAddress": Property("s", "B8:27:EB:00:00:01"),
            "PermHwAddress": Property("s", "B8:27:EB:00:00:01"), "WirelessCapabilities": Property("u", 0x7FF)})})
        for path in self.profiles:
            self._show_profile(path)
        if self.wifi_on:
            self._show_networks()
            self._run(self._autoconnect())

    # -- saved connections -----------------------------------------------------------------------
    def _show_profile(self, path: str):
        def settings(sender):
            return ({group: {k: v for k, v in values.items() if k != "psk"} for group, values in self.profiles[path].items()},)

        def secrets(sender, group):
            return ({group: {k: v for k, v in self.profiles[path].get(group, {}).items() if k == "psk"}},)

        def update(sender, new):
            self.profiles[path] = _checked(new, self.profiles[path])
            self._save()
            self.nm.signal(path, CONNECTION, "Updated")

        def delete(sender):
            active = self._active_path()
            uses = active and self.nm.get(active, ACTIVE, "Connection") == path
            del self.profiles[path]
            self._save()
            if uses:
                self._cancel_join()
                self._disconnect(reason=38)
                self._run(self._autoconnect())
            self.nm.signal(path, CONNECTION, "Removed")
            self.nm.signal(NM_PATH + "/Settings", SETTINGS, "ConnectionRemoved", "o", path)
            self.nm.remove(path)
            self.nm.set(NM_PATH + "/Settings", SETTINGS, Connections=list(self.profiles))

        self.nm.add(path, {CONNECTION: Interface({
            "GetSettings": Method("", "a{sa{sv}}", settings), "GetSecrets": Method("s", "a{sa{sv}}", secrets),
            "Update": Method("a{sa{sv}}", "", update), "Delete": Method("", "", delete),
        }, {"Unsaved": Property("b", False), "Flags": Property("u", 0), "Filename": Property("s", "")})})

    def _add_profile(self, settings: dict) -> str:
        settings = _checked(settings)
        path = f"{NM_PATH}/Settings/{self._next()}"
        self.profiles[path] = settings
        self._save()
        self._show_profile(path)
        self.nm.set(NM_PATH + "/Settings", SETTINGS, Connections=list(self.profiles))
        self.nm.signal(NM_PATH + "/Settings", SETTINGS, "NewConnection", "o", path)
        return path

    # -- access points -----------------------------------------------------------------------------
    def _points(self, hidden=True) -> list[str]:
        return [p for p, i in self.nm.objects.items() if AP in i and (hidden or i[AP].properties["Ssid"].value)]

    def _show_networks(self):
        """What is in the air now. Networks that went away disappear, new ones appear."""
        there = {}
        for i, n in enumerate(NETWORKS):
            for k in range(n.times if self.wifi_on and self._here(n.name) else 0):
                there[f"{NM_PATH}/AccessPoint/{i * 10 + k + 1}"] = (n, k)
        wireless = self.nm.objects[WLAN][WIRELESS]
        for path in [p for p in self._points() if p not in there]:
            self.nm.remove(path)
            self.nm.signal(WLAN, WIRELESS, "AccessPointRemoved", "o", path)
        for path, (n, k) in there.items():
            if path not in self.nm.objects:
                self.nm.add(path, {AP: Interface({}, {
                    "Flags": Property("u", 1 if n.rsn else 0), "WpaFlags": Property("u", 0), "RsnFlags": Property("u", n.rsn),
                    "Ssid": Property("ay", n.name.encode()), "Frequency": Property("u", 5180 if k else 2437),
                    "HwAddress": Property("s", f"02:00:00:00:{NETWORKS.index(n):02X}:{k:02X}"), "Mode": Property("u", 2),
                    "MaxBitrate": Property("u", 130000), "Strength": Property("y", max(5, n.strength - 17 * k)),
                    "LastSeen": Property("i", int(time.monotonic()))})})
                self.nm.signal(WLAN, WIRELESS, "AccessPointAdded", "o", path)
        if wireless.properties["AccessPoints"].value != self._points(hidden=False):
            self.nm.set(WLAN, WIRELESS, AccessPoints=self._points(hidden=False))

    def _request_scan(self, sender, options):
        if not self.wifi_on:
            raise Fault(DEVICE + ".NotAllowed", "Scanning not allowed while unavailable")
        if self._waking:                # ends at once, and has found nothing
            self.nm.set(WLAN, WIRELESS, LastScan=int(time.monotonic() * 1000))
            return
        if self._scan and not self._scan.done():
            raise Fault(DEVICE + ".NotAllowed", "Scanning not allowed while already scanning")
        if time.monotonic() - self._last_scan < 1.0:
            raise Fault(DEVICE + ".NotAllowed", "Scanning not allowed immediately following previous scan")

        self._scan = self._run(self._look_around())

    async def _look_around(self):
        await asyncio.sleep(SCAN_S)
        if not self.nm.owner:
            return
        self._last_scan = time.monotonic()
        self._show_networks()
        self.nm.set(WLAN, WIRELESS, LastScan=int(time.monotonic() * 1000))

    def _set_wifi(self, on: bool):
        if on == self.wifi_on:
            return
        self.wifi_on = on
        self._save()
        self.nm.set(NM_PATH, NM, WirelessEnabled=on)
        self._cancel_join()
        if self._waking:
            self._waking.cancel()
            self._waking = None
        if on:
            async def wake():
                await asyncio.sleep(WAKE_S)
                self._waking = None
                if not self.nm.owner:
                    return
                self._state(30, 42)
                self._scan = self._run(self._look_around())
                await self._scan
                await self._autoconnect()
            self._waking = self._run(wake())
        else:
            if self._scan:
                self._scan.cancel()
            self._disconnect(reason=None)
            self._state(20, 2)
            self._show_networks()

    # -- connecting ----------------------------------------------------------------------------------
    def _state(self, new: int, reason: int = 0):
        old = self.nm.get(WLAN, DEVICE, "State")
        if old != new:
            self.nm.set(WLAN, DEVICE, State=new, StateReason=(new, reason))
            self.nm.signal(WLAN, DEVICE, "StateChanged", "uuu", new, old, reason)
            self.nm.set(NM_PATH, NM, State=70 if new == 100 else 40 if 40 <= new < 100 else 20,
                        Connectivity=(4 if self.online() else 3) if new == 100 else 1)

    def _active_path(self) -> str | None:
        path = self.nm.get(WLAN, DEVICE, "ActiveConnection") if self.nm.owner else "/"
        return None if path == "/" else path

    def _cancel_join(self):
        if self._join:
            self._join.cancel()
            self._join = None

    def _disconnect(self, reason: int | None):
        """End the connection there is, or the attempt. `reason` None: the caller sets the state."""
        self.network = None
        active, config = self._active_path(), self.nm.get(WLAN, DEVICE, "Ip4Config")
        self.nm.set(WLAN, DEVICE, ActiveConnection="/", Ip4Config="/")
        self.nm.set(WLAN, WIRELESS, ActiveAccessPoint="/")
        self.nm.set(NM_PATH, NM, ActiveConnections=[], PrimaryConnection="/")
        if active:
            self.nm.set(active, ACTIVE, State=4)
            self.nm.signal(active, ACTIVE, "StateChanged", "uu", 4, 0)
            self.nm.remove(active)
        if config != "/":
            self.nm.remove(config)
        if reason is not None:
            self._state(30, reason)
        self.on_change()

    def _add_and_activate(self, sender, settings, device, point):
        self._usable(device)
        settings = {group: dict(values) for group, values in settings.items()}
        wireless = settings.setdefault("802-11-wireless", {})
        if point != "/" and "ssid" not in wireless:         # NetworkManager completes what is missing
            if point not in self.nm.objects:
                raise Fault(DEVICE + ".InvalidArgument", "The access point is not there")
            wireless["ssid"] = ("ay", self.nm.get(point, AP, "Ssid"))
        if "ssid" not in wireless:
            raise Fault(SETTINGS + ".Connection.MissingProperty", "802-11-wireless.ssid: property is missing")
        network = next((n for n in NETWORKS if n.name.encode() == bytes(wireless["ssid"][1])), None)
        security = settings.get("802-11-wireless-security")
        if security is not None:
            security.setdefault("key-mgmt", ("s", "wpa-psk"))
        elif network and network.rsn:
            settings["802-11-wireless-security"] = {"key-mgmt": ("s", "wpa-psk")}
        name = bytes(wireless["ssid"][1]).decode("utf-8", "replace")
        settings["connection"] = {"id": ("s", name), "uuid": ("s", str(uuid.uuid4())), "type": ("s", "802-11-wireless"),
                                  "autoconnect": ("b", True), **settings.get("connection", {})}
        path = self._add_profile(settings)
        return path, self._begin(path)

    def _activate(self, sender, connection, device, point):
        if connection == "/":
            connection = next((c for c in self.profiles if point != "/" and _ssid(self.profiles[c]) == bytes(self.nm.get(point, AP, "Ssid"))), "/")
        if connection not in self.profiles:
            raise Fault(NM + ".UnknownConnection", "Connection could not be found.")
        self._usable(device)
        return (self._begin(connection),)

    def _usable(self, device: str):
        if device not in ("/", WLAN):
            raise Fault(NM + ".UnknownDevice", "Device not found")
        if not self.wifi_on or self._waking:
            raise Fault(NM + ".UnknownDevice", "No suitable device found for this connection (device wlan0 not available because device is not available).")

    def _deactivate(self, sender, active):
        if active != self._active_path():
            raise Fault(NM + ".ConnectionNotActive", "The connection was not active.")
        self._cancel_join()
        self._disconnect(reason=39)     # by the user: does not connect again by itself

    def _begin(self, connection: str) -> str:
        self._cancel_join()
        if self._active_path():
            self._state(110, 60)
            self._disconnect(reason=60)
        active = f"{NM_PATH}/ActiveConnection/{self._next()}"
        profile = self.profiles[connection]
        self.nm.add(active, {ACTIVE: Interface({}, {
            "Connection": Property("o", connection), "SpecificObject": Property("o", "/"), "Id": Property("s", profile["connection"]["id"][1]),
            "Uuid": Property("s", profile["connection"]["uuid"][1]), "Type": Property("s", "802-11-wireless"),
            "State": Property("u", 1), "Devices": Property("ao", [WLAN]), "Default": Property("b", False), "Ip4Config": Property("o", "/")})})
        self.nm.set(WLAN, DEVICE, ActiveConnection=active)
        self.nm.set(NM_PATH, NM, ActiveConnections=[active])
        self._join = self._run(self._connect(connection, active))
        return active

    async def _connect(self, connection: str, active: str):
        settings = self.profiles[connection]
        ssid, security = _ssid(settings), settings.get("802-11-wireless-security")
        for state in (40, 50):
            self._state(state)
            await asyncio.sleep(STEP_S)
        network = next((n for n in NETWORKS if n.name.encode() == ssid and self._here(n.name)), None)
        if network is None or not network.answers or bool(network.rsn) != (security is not None) or network.rsn == EAP:
            await asyncio.sleep(LOST_S)
            return self._fail(53)
        if security is not None:
            password = security.get("psk", ("s", ""))[1]
            if password and password != network.password and network.rsn & 0x400:       # knows WPA3
                # with WPA3 a wrong password looks like a network that does not answer. Seen on a real NetworkManager
                for state in (60, 40, 50):
                    self._state(state)
                await asyncio.sleep(LOST_S)
                return self._fail(53)
            if password:
                await asyncio.sleep(3 * STEP_S)     # the network refuses it, and NetworkManager asks for another one
            if password != network.password:
                self._state(60, 8 if password else 0)
                await asyncio.sleep(STEP_S)
                return self._fail(7)
            self._state(60)
            self._state(40)
            self._state(50)
            await asyncio.sleep(STEP_S)
        self._state(70)
        await asyncio.sleep(2 * STEP_S)
        config = f"{NM_PATH}/IP4Config/{self._next()}"
        gateway = network.address.rsplit(".", 1)[0] + ".1"
        self.nm.add(config, {IP4: Interface({}, {
            "AddressData": Property("aa{sv}", [{"address": ("s", network.address), "prefix": ("u", 24)}]),
            "Gateway": Property("s", gateway), "NameserverData": Property("aa{sv}", [{"address": ("s", gateway)}])})})
        self.nm.set(WLAN, DEVICE, Ip4Config=config)
        point = next((p for p in self._points() if bytes(self.nm.get(p, AP, "Ssid")) == ssid), "/")
        self.nm.set(WLAN, WIRELESS, ActiveAccessPoint=point)
        self.nm.set(active, ACTIVE, Ip4Config=config, SpecificObject=point)
        self._state(80)
        self._state(90)
        self.network = network
        self.nm.set(active, ACTIVE, State=2, Default=True)
        self.nm.signal(active, ACTIVE, "StateChanged", "uu", 2, 1)
        self.nm.set(NM_PATH, NM, PrimaryConnection=active)
        self._state(100)
        self._join = None
        self.on_change()

    def _fail(self, reason: int):
        self._join = None
        profile = self.nm.get(self._active_path(), ACTIVE, "Connection")
        self._state(120, reason)
        self._disconnect(reason=0)
        self._run(self._autoconnect(but=profile))       # back to a network it knows

    async def _autoconnect(self, but: str = ""):
        await asyncio.sleep(2 * STEP_S)
        if not (self.nm.owner and self.wifi_on) or self._active_path():
            return
        near = {n.name.encode() for n in NETWORKS if self._here(n.name) and n.answers}
        for path, p in reversed(self.profiles.items()):
            if path != but and _ssid(p) in near and p["connection"].get("autoconnect", ("b", True))[1]:
                self._begin(path)
                return

    # == Bluetooth ==============================================================================
    def _start_bluez(self):
        self.bluez.start()
        self.bluez.add("/org/bluez", {"org.bluez.AgentManager1": Interface({
            "RegisterAgent": Method("os", "", self._register_agent), "UnregisterAgent": Method("o", "", self._unregister_agent),
            "RequestDefaultAgent": Method("o", "", self._default_agent)})})
        self.bluez.add(HCI, {"org.bluez.Adapter1": Interface({
            "StartDiscovery": Method("", "", self._start_discovery), "StopDiscovery": Method("", "", self._stop_discovery),
            "SetDiscoveryFilter": Method("a{sv}", "", lambda s, f: None), "RemoveDevice": Method("o", "", self._remove_device),
        }, {"Address": Property("s", "B8:27:EB:00:00:02"), "AddressType": Property("s", "public"), "Name": Property("s", self.hostname()),
            "Alias": Property("s", self.hostname(), lambda v: self.bluez.set(HCI, "org.bluez.Adapter1", Alias=v)),
            "Class": Property("u", 0), "Powered": Property("b", False, self._power), "Discovering": Property("b", False),
            "Discoverable": Property("b", False, lambda v: self.bluez.set(HCI, "org.bluez.Adapter1", Discoverable=v)),
            "Pairable": Property("b", True, lambda v: self.bluez.set(HCI, "org.bluez.Adapter1", Pairable=v)),
            "UUIDs": Property("as", ["0000110a-0000-1000-8000-00805f9b34fb"])})})
        self.bluealsa.start()
        self.bluealsa.add("/org/bluealsa", {"org.bluealsa.Manager1": Interface({}, {
            "Version": Property("s", "v4.0.0"), "Adapters": Property("as", ["hci0"])})})
        for g in GADGETS:
            if g.address in self.paired:
                self._show(g)
        self._run(self._switch(True))       # BlueZ switches the radio on by itself

    def _gadget(self, path: str) -> Gadget:
        return next(g for g in GADGETS if g.path == path)

    def _show(self, g: Gadget):
        if g.path in self.bluez.objects:
            return
        known = self.paired.get(g.address)
        d = "org.bluez.Device1"

        def trust(value):
            if g.address in self.paired:
                self.paired[g.address]["trusted"] = value
                self._save()
            self.bluez.set(g.path, d, Trusted=value)
        self.bluez.add(g.path, {d: Interface({
            "Pair": Method("", "", lambda s: self._pair(g)), "CancelPairing": Method("", "", lambda s: None),
            "Connect": Method("", "", lambda s: self._connect_gadget(g)), "Disconnect": Method("", "", lambda s: self._disconnect_gadget(g)),
        }, {"Address": Property("s", g.address), "AddressType": Property("s", "public"), "Name": Property("s", g.name),
            "Alias": Property("s", g.name, lambda v: self.bluez.set(g.path, d, Alias=v)), "Icon": Property("s", g.icon),
            "Class": Property("u", g.kind), "Paired": Property("b", bool(known)), "Bonded": Property("b", bool(known)),
            "Trusted": Property("b", bool(known and known["trusted"]), trust), "Blocked": Property("b", False),
            "Connected": Property("b", False), "ServicesResolved": Property("b", False), "LegacyPairing": Property("b", False),
            "UUIDs": Property("as", list(g.uuids) if known or not g.shy else []), "Adapter": Property("o", HCI),
            **({} if known else {"RSSI": Property("n", -52)})})})

    def _powered(self):
        if not self.bluez.get(HCI, "org.bluez.Adapter1", "Powered"):
            raise Fault("org.bluez.Error.NotReady", "Resource Not Ready")

    async def _power(self, on: bool):
        if self._switching:
            raise Fault("org.bluez.Error.Busy", "")
        if on != self.bluez.get(HCI, "org.bluez.Adapter1", "Powered"):
            await self._switch(on)

    async def _switch(self, on: bool):
        self._switching = True
        try:
            await asyncio.sleep(STEP_S)
        finally:
            self._switching = False
        if not self.bluez.owner:
            return
        if not on:
            self._lose_headphones()
            self._searching.clear()
        self.bluez.set(HCI, "org.bluez.Adapter1", Powered=on, Discovering=False)
        if on:
            for g in GADGETS:
                if g.address in self.paired:
                    self._run(self._come_back(g))

    # -- searching ----------------------------------------------------------------------------------
    def _start_discovery(self, sender):
        self._powered()
        if sender in self._searching:
            raise Fault("org.bluez.Error.InProgress", "Operation already in progress")
        self._searching.add(sender)
        self.bluez.set(HCI, "org.bluez.Adapter1", Discovering=True)

        async def find():
            for g in GADGETS:
                await asyncio.sleep(FOUND_S)
                if not self._searching:
                    return
                if self._here(g.name):
                    self._show(g)
        self._run(find())

    def _stop_discovery(self, sender):
        if sender not in self._searching:
            raise Fault("org.bluez.Error.Failed", "No discovery started")
        self._searching.discard(sender)
        if self._searching:
            return
        self.bluez.set(HCI, "org.bluez.Adapter1", Discovering=False)

        async def forget():
            await asyncio.sleep(GONE_S)
            for g in GADGETS:
                if not self._searching and g.address not in self.paired and g.address not in self.connected and self.bluez.owner:
                    self.bluez.remove(g.path)
        self._run(forget())

    def _client_left(self, name: str):
        if name in self._searching and self.bluez.owner:
            self._stop_discovery(name)
        if self._agent and self._agent[0] == name:
            self._agent = None

    # -- the agent: a program that answers BlueZ's questions ----------------------------------------------
    def _register_agent(self, sender, path, able):
        if able not in ("", "DisplayOnly", "DisplayYesNo", "KeyboardOnly", "NoInputNoOutput", "KeyboardDisplay"):
            raise Fault("org.bluez.Error.InvalidArguments", "Invalid arguments in method call")
        if self._agent and self._agent[0] == sender:
            raise Fault("org.bluez.Error.AlreadyExists", "Already Exists")
        self._agent = (sender, path)

    def _unregister_agent(self, sender, path):
        if self._agent != (sender, path):
            raise Fault("org.bluez.Error.DoesNotExist", "Does Not Exist")
        self._agent = None

    def _default_agent(self, sender, path):
        if self._agent != (sender, path):
            raise Fault("org.bluez.Error.DoesNotExist", "Does Not Exist")

    # -- headphones -----------------------------------------------------------------------------------------
    async def _pair(self, g: Gadget):
        self._powered()
        if g.address in self.paired:
            raise Fault("org.bluez.Error.AlreadyExists", "Already Exists")
        if not g.answers or not self._here(g.name):
            await asyncio.sleep(LOST_S)
            raise Fault("org.bluez.Error.ConnectionAttemptFailed", "Page Timeout")
        await asyncio.sleep(PAIR_S)
        if "pairing" in self.broken:
            raise Fault("org.bluez.Error.AuthenticationRejected", "Authentication Rejected")
        self.paired[g.address] = {"trusted": self.bluez.get(g.path, "org.bluez.Device1", "Trusted")}
        self._save()
        self.bluez.set(g.path, "org.bluez.Device1", Paired=True, Bonded=True, UUIDs=list(g.uuids))

    async def _connect_gadget(self, g: Gadget):
        self._powered()
        if g.address in self.connected:
            return
        if not g.answers or not self._here(g.name):
            await asyncio.sleep(LOST_S)
            raise Fault("org.bluez.Error.Failed", "br-connection-page-timeout")
        if g.address not in self.paired:
            raise Fault("org.bluez.Error.Failed", "br-connection-refused")
        await asyncio.sleep(PAIR_S)
        self._have(g)

    def _have(self, g: Gadget):
        if g.address in self.connected:
            return
        self.connected.append(g.address)
        self.bluez.set(g.path, "org.bluez.Device1", Connected=True, ServicesResolved=True)
        if A2DP_SINK in g.uuids and "a2dp" not in self.broken:
            async def sound():
                await asyncio.sleep(FOUND_S)
                if g.address in self.connected:
                    path = f"/org/bluealsa/hci0/dev_{g.address.replace(':', '_')}/a2dpsrc/sink"
                    self.bluealsa.add(path, {"org.bluealsa.PCM1": Interface({}, {
                        "Device": Property("o", g.path), "Sequence": Property("u", 0), "Transport": Property("s", "A2DP-source"),
                        "Mode": Property("s", "sink"), "Running": Property("b", False), "Format": Property("q", 0x8210),
                        "Channels": Property("y", 2), "Sampling": Property("u", 48000), "Codec": Property("s", "SBC"),
                        "Delay": Property("q", 150), "SoftVolume": Property("b", True), "Volume": Property("q", 0x7F7F)})})
                    self.on_change()
            self._run(sound())
        self.on_change()

    def headphones(self) -> Gadget | None:
        """Those that sound can go to now: BlueALSA takes the ones that came last."""
        return next((g for a in reversed(self.connected) for g in GADGETS if g.address == a
                     and any(a.replace(":", "_") in p for p in self.bluealsa.objects)), None)

    def _lose_headphones(self, only: Gadget | None = None):
        for g in GADGETS:
            if g.address not in self.connected or only not in (None, g):
                continue
            had_the_sound = self.headphones() is g
            self.connected.remove(g.address)
            for path in [p for p in self.bluealsa.objects if g.address.replace(":", "_") in p]:
                self.bluealsa.remove(path)
            if had_the_sound:
                self.on_headphones_gone()
            self.bluez.set(g.path, "org.bluez.Device1", Connected=False, ServicesResolved=False)
            self.on_change()

    def _disconnect_gadget(self, g: Gadget):
        if g.address not in self.connected:
            raise Fault("org.bluez.Error.NotConnected", "Not Connected")
        self._lose_headphones(g)

    def _remove_device(self, sender, path):
        if path not in self.bluez.objects or path == HCI:
            raise Fault("org.bluez.Error.DoesNotExist", "Does Not Exist")
        g = self._gadget(path)
        self._lose_headphones(g)
        self.paired.pop(g.address, None)
        self._save()
        self.bluez.remove(path)

    async def _come_back(self, g: Gadget):
        """Known headphones that are switched on connect by themselves. BlueZ asks the agent if they are not trusted."""
        await asyncio.sleep(PAIR_S)
        if not self.bluez.owner or not self._here(g.name) or not g.answers or g.address not in self.paired or g.address in self.connected:
            return
        if not self.bluez.get(HCI, "org.bluez.Adapter1", "Powered"):
            return
        if not self.paired[g.address]["trusted"]:
            if self._agent is None:
                return
            try:
                await self.bluez.ask(*self._agent, "org.bluez.Agent1", "AuthorizeService", "os", g.path, g.uuids[0])
            except Fault:
                return
        self._have(g)

    # == hostnamed ==============================================================================================
    def hostname(self) -> str:
        with contextlib.suppress(OSError, AttributeError):
            return self._hostname_file.read_text(encoding="utf-8").strip() or "shuffy"
        return "shuffy"

    def _start_host(self):
        path, name = "/org/freedesktop/hostname1", "org.freedesktop.hostname1"

        def static(sender, value, interactive):
            if not re.fullmatch(r"(?=.{1,64}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*", value):
                raise Fault(ERROR + "InvalidArgs", f"Invalid static hostname '{value}'")
            self._hostname_file.write_text(value + "\n", encoding="utf-8")
            self.host.set(path, name, StaticHostname=value, Hostname=value)
            self.on_change()

        def transient(sender, value, interactive):      # counts only as long as there is no static name
            return None
        self.host.start()
        self.host.add(path, {name: Interface({"SetStaticHostname": Method("sb", "", static), "SetHostname": Method("sb", "", transient)}, {
            "Hostname": Property("s", self.hostname()), "StaticHostname": Property("s", self.hostname()), "PrettyHostname": Property("s", ""),
            "HardwareModel": Property("s", "Raspberry Pi Zero 2 W Rev 1.0")})})


def _device(name: str, kind: int, state: int) -> Interface:
    return Interface({}, {
        "Interface": Property("s", name), "DeviceType": Property("u", kind), "State": Property("u", state),
        "StateReason": Property("(uu)", (state, 0)), "ActiveConnection": Property("o", "/"), "Ip4Config": Property("o", "/"),
        "Managed": Property("b", True), "Autoconnect": Property("b", True), "Udi": Property("s", f"/sys/class/net/{name}"),
        "Driver": Property("s", "brcmfmac" if kind == 2 else "unknown")})


def _ssid(settings: dict) -> bytes:
    return bytes(settings.get("802-11-wireless", {}).get("ssid", ("ay", b""))[1])


def _checked(settings: dict, old: dict | None = None) -> dict:
    """NetworkManager refuses settings that cannot work, before it tries them."""
    settings = {group: dict(values) for group, values in settings.items()}
    if not _ssid(settings) or len(_ssid(settings)) > 32:
        raise Fault(SETTINGS + ".Connection.InvalidProperty", "802-11-wireless.ssid: property is invalid")
    security = settings.get("802-11-wireless-security")
    if security and "psk" in security:
        kind, password = security["psk"]
        size = len(password.encode())
        if not (8 <= size <= 63 or re.fullmatch(r"[0-9a-fA-F]{64}", password)):
            raise Fault(SETTINGS + ".Connection.InvalidProperty", "802-11-wireless-security.psk: property is invalid")
    if old and "connection" in settings:
        settings["connection"].setdefault("uuid", old["connection"]["uuid"])
        settings["connection"].setdefault("id", old["connection"]["id"])
    return settings


def _pack(settings: dict) -> dict:
    """For JSON, which has no bytes."""
    return {g: {k: [t, list(v) if isinstance(v, bytes) else v] for k, (t, v) in values.items()} for g, values in settings.items()}


def _unpack(settings: dict) -> dict:
    return {g: {k: (t, bytes(v) if t == "ay" else v) for k, (t, v) in values.items()} for g, values in settings.items()}
