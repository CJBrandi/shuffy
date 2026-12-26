"""Wi-Fi, through NetworkManager. Same calls and states as PretendWifi.

NetworkManager keeps the networks and their passwords, and joins known ones by itself.
The password goes to it and nowhere else.
"""

import logging
import queue
import re
import time

from ..bus import RESTARTED, Bus, BusError
from ..core.services import Call, ServiceError, arg
from .country import Country
from .follow import Follower

log = logging.getLogger("shuffy")

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
DEVICE, WIRELESS, POINT = NM + ".Device", NM + ".Device.Wireless", NM + ".AccessPoint"
SETTINGS, SAVED = NM + ".Settings", NM + ".Settings.Connection"
WIFI, WIFI_SECURITY = "802-11-wireless", "802-11-wireless-security"

IS_WIFI = 2                                             # DeviceType
DISCONNECTED, PREPARING, CONNECTED, FAILED = 30, 40, 100, 120       # State
NO_SECRETS, NOT_FOUND = 7, 53                           # reasons: it asked for the password again; it did not see the network
NEAR = 25                                               # Strength, from here on a network that is seen also answers
WITH_PASSWORD, WPA3_PASSWORD = 0x100, 0x400             # in WpaFlags and RsnFlags
MOST = 30
READY_S = 5.0


def _text(ssid: bytes) -> str:
    """A name is any bytes. This is what the screen shows, on one line."""
    return "".join(c if c.isprintable() else " " for c in ssid.decode("utf-8", "replace"))


def _key(point: dict) -> str | None:
    """How to join it: "" is open, None is not at all."""
    kinds = point["WpaFlags"] | point["RsnFlags"]
    if kinds & WITH_PASSWORD:
        return "wpa-psk"
    if kinds & WPA3_PASSWORD:
        return "sae"
    return "" if not kinds and not point["Flags"] & 1 else None


class WifiService(Follower):
    name, permission = "wifi", "wifi"
    follows = (NM,)
    not_there = "Wi-Fi is not\navailable"

    def __init__(self, bus: Bus, join_s: float = 30.0, scan_s: float = 10.0, country: Country | None = None):
        super().__init__(bus)
        self._country = country or Country()
        self._join_s, self._scan_s = join_s, scan_s
        self._found: dict[str, tuple[bytes, dict]] = {}     # name on the screen -> its real name, and the strongest point
        self._radio = ""                                    # path of the device
        self._steps: queue.SimpleQueue | None = None        # what the radio goes through while we join
        self.calls = {"scan": Call(self._scan), "join": Call(self._join), "forget": Call(self._forget, own=True),
                      "power": Call(self._power, own=True), "countries": Call(lambda args: self._country.all(), own=True),
                      "set_country": Call(self._set_country, own=True)}

    # -- asking -------------------------------------------------------------------------------
    def _ask(self, path: str, interface: str, method: str, signature: str = "", *args) -> tuple:
        return self._bus.call(NM, path, interface, method, signature, args)

    def heard(self, path, interface, member, args):
        steps = self._steps
        if steps is not None and member == RESTARTED:
            steps.put(None)
        elif steps is not None and member == "StateChanged" and path == self._radio:
            steps.put((args[0], args[2]))

    def look(self) -> dict:
        self._radio = next((d for d in self._ask(ROOT, NM, "GetDevices")[0]
                            if self._bus.get(NM, d, DEVICE, "DeviceType") == IS_WIFI), "")
        if not self._radio:
            raise ServiceError(self.not_there)
        on, name, address = bool(self._bus.get(NM, ROOT, NM, "WirelessEnabled")), None, None
        device = self._bus.get_all(NM, self._radio, DEVICE)
        if on and device["State"] == CONNECTED:
            point = self._bus.get(NM, self._radio, WIRELESS, "ActiveAccessPoint")
            if point != "/":
                name = _text(self._bus.get(NM, point, POINT, "Ssid"))
            if name is not None and device["Ip4Config"] != "/":
                addresses = self._bus.get(NM, device["Ip4Config"], NM + ".IP4Config", "AddressData")
                address = addresses[0]["address"] if addresses else None
        return {"on": on, "name": name, "address": address, "country": self._country.get()}

    def _saved(self) -> list[tuple[str, bytes, bool]]:
        """The known networks: path, name, and if it is hidden."""
        out = []
        for path in self._ask(ROOT + "/Settings", SETTINGS, "ListConnections")[0]:
            try:
                wifi = self._ask(path, SAVED, "GetSettings")[0].get(WIFI, {})
            except BusError:
                continue        # deleted meanwhile, or not for us
            if wifi.get("ssid") is not None:
                out.append((path, wifi["ssid"], bool(wifi.get("hidden"))))
        return out

    def _change(self, work):
        """Carry it out. Trouble with NetworkManager becomes a sentence."""
        self.ready()
        try:
            return work()
        except BusError as exc:
            if exc.name == "timeout":
                raise ServiceError("No answer") from None
            self.look_again()
            raise ServiceError(self.not_there if self._seen is None else "No answer") from None

    def _on(self):
        if not self.ready()["on"]:
            raise ServiceError("Wi-Fi is off")

    # -- calls --------------------------------------------------------------------------------
    def _scan(self, args: dict) -> list[dict]:
        self._on()
        return self._change(self._search)

    def _wait_for_radio(self):
        """Just switched on, it needs a moment before it finds anything."""
        until = time.monotonic() + READY_S
        while self._bus.get(NM, self._radio, DEVICE, "State") < DISCONNECTED and time.monotonic() < until and not self._closed.wait(0.1):
            pass

    def _search(self) -> list[dict]:
        self._wait_for_radio()
        before = self._bus.get(NM, self._radio, WIRELESS, "LastScan")
        try:
            self._ask(self._radio, WIRELESS, "RequestScan", "a{sv}", {})
            wait = True
        except BusError:        # it has just searched, or does now: then what it found is new enough, if there is anything
            wait = not self._ask(self._radio, WIRELESS, "GetAllAccessPoints")[0]
        until = time.monotonic() + self._scan_s
        while wait and time.monotonic() < until and not self._closed.wait(0.1):
            wait = self._bus.get(NM, self._radio, WIRELESS, "LastScan") == before
        found: dict[str, tuple[bytes, dict]] = {}
        for path in self._ask(self._radio, WIRELESS, "GetAllAccessPoints")[0]:
            try:
                point = self._bus.get_all(NM, path, POINT)
            except BusError:
                continue        # gone meanwhile
            ssid, name = point["Ssid"], _text(point["Ssid"])
            if ssid.strip(b"\0") and (name not in found or point["Strength"] > found[name][1]["Strength"]):
                found[name] = ssid, point
        self._found = found
        self.look_again()
        here, known = self.ready()["name"], {ssid for _, ssid, _ in self._saved()}
        order = sorted(found, key=lambda n: -found[n][1]["Strength"])
        order = [n for i, n in enumerate(order) if i < MOST - (here in order[MOST:]) or n == here]
        return [{"id": n, "name": n, "strength": min(4, 1 + found[n][1]["Strength"] // 25), "secure": _key(found[n][1]) != "",
                 "known": found[n][0] in known, "connected": n == here, "supported": _key(found[n][1]) is not None}
                for n in order]

    def _join(self, args: dict):
        name, password, hidden = arg(args, "id", str), arg(args, "password", str, None), arg(args, "hidden", bool, False)
        self._on()
        self._change(lambda: self._join_it(name, password, hidden))

    def _join_it(self, name: str, password: str | None, hidden: bool):
        ssid, point = self._found.get(name, (None, None))
        saved = [(path, s, h) for path, s, h in self._saved() if s == ssid or (ssid is None and _text(s) == name)]
        known, hidden = [(path, s) for path, s, _ in saved], hidden or any(h for _, _, h in saved)
        called = point is None and hidden and (password is not None or not known)
        if called:      # nobody knows more about it than its name. Searching for that first is not reliable in NetworkManager 1.52
            ssid = known[-1][1] if known else name.encode()
        if (point is None and not known and not called) or (ssid is not None and not 1 <= len(ssid) <= 32):
            raise ServiceError("No answer")
        key = _key(point) if point is not None else "wpa-psk" if called and password is not None else ""       # with that, WPA3 works too
        if key is None:
            raise ServiceError("shuffy cannot join this kind of network")
        if key == "":
            password = None
        if key and password is None and not known:
            raise ServiceError("It needs a password")
        if password is not None and not re.fullmatch(r"[ -~]{8,63}|[0-9a-fA-F]{64}", password):
            raise ServiceError("Wrong password")        # it cannot be right, and NetworkManager would refuse it
        self._wait_for_radio()
        steps = self._steps = queue.SimpleQueue()
        new = ""
        try:
            if known and password is None:
                active = self._ask(ROOT, NM, "ActivateConnection", "ooo", known[-1][0], self._radio, "/")[0]
            else:
                settings = {"connection": {"id": ("s", name), "type": ("s", WIFI)}, WIFI: {"ssid": ("ay", ssid)}}
                if hidden:
                    settings[WIFI]["hidden"] = ("b", True)
                if key:
                    settings[WIFI_SECURITY] = {"key-mgmt": ("s", key), "psk": ("s", password)}
                new, active = self._ask(ROOT, NM, "AddAndActivateConnection", "a{sa{sv}}oo", settings, self._radio, "/")
            self._wait_for_it(steps, active, ssid or known[-1][1])
        except BaseException:
            if new:
                self._delete([new])
            raise
        finally:
            self._steps = None
            self.look_again()
        if new:
            self._delete([path for path, _ in known])       # the new password works, so the old one is not needed
        self.look_again()

    def _wait_for_it(self, steps: queue.SimpleQueue, active: str, ssid: bytes):
        until, begun = time.monotonic() + self._join_s, False
        while True:
            try:
                step = steps.get(timeout=max(0.0, until - time.monotonic()))
            except queue.Empty:
                self._ask(ROOT, NM, "DeactivateConnection", "o", active)
                raise ServiceError("No answer") from None
            if step is None:
                raise BusError("gone")
            state, reason = step
            log.info("Wi-Fi: state %d, reason %d", state, reason)       # the numbers are NetworkManager's
            begun = begun or PREPARING <= state < CONNECTED     # before that it leaves the old network
            if begun and state == CONNECTED:
                return
            if begun and state in (FAILED, DISCONNECTED):
                wrong = reason == NO_SECRETS or (reason == NOT_FOUND and self._refuses(ssid))
                raise ServiceError("Wrong password" if wrong else "No answer")

    def _refuses(self, ssid: bytes) -> bool:
        """"Not found" is also what NetworkManager says about a wrong WPA3 password. So: is it there after all?"""
        for path in self._ask(self._radio, WIRELESS, "GetAllAccessPoints")[0]:
            try:
                point = self._bus.get_all(NM, path, POINT)
            except BusError:
                continue
            if point["Ssid"] == ssid and point["RsnFlags"] & WPA3_PASSWORD and point["Strength"] >= NEAR:
                return True
        return False

    def _delete(self, paths: list[str]):
        for path in paths:
            try:
                self._ask(path, SAVED, "Delete")
            except BusError:
                pass        # it is gone already

    def _forget(self, args: dict):
        name = arg(args, "id", str)
        self._change(lambda: self._delete([path for path, ssid, _ in self._saved() if _text(ssid) == name]))
        self.look_again()

    def _power(self, args: dict):
        on = arg(args, "on", bool)
        self._change(lambda: self._bus.set(NM, ROOT, NM, "WirelessEnabled", "b", on))
        self.look_again()

    def _set_country(self, args: dict):
        code = arg(args, "id", str)
        if code not in {c["id"] for c in self._country.all()}:
            raise ServiceError("There is no such country")
        self._country.set(code)
        self._change(lambda: self._bus.set(NM, ROOT, NM, "WirelessEnabled", "b", True))     # it was off because of this
        self.look_again()
