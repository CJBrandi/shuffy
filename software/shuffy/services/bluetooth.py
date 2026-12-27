"""Bluetooth headphones: BlueZ finds and connects them, BlueALSA brings the sound there. Same calls and states as PretendBluetooth.

The sound changes over in one order only. To the headphones: their volume is set, then MPD may play
there. Away from them: the music pauses first, so that it never goes on out loud from the jack.
"""

import logging
import threading
import time

from ..bus import RESTARTED, Bus, BusError
from ..core.services import Call, ServiceError, arg
from .follow import Follower
from .music import MusicService
from .volume import VolumeService

log = logging.getLogger("shuffy")

BLUEZ, BLUEALSA = "org.bluez", "org.bluealsa"
BLUEZ_ROOT = "/org/bluez"
RADIO, DEVICE, AGENT = BLUEZ + ".Adapter1", BLUEZ + ".Device1", BLUEZ + ".Agent1"
AGENT_PATH = "/shuffy/agent"
PLAYS_SOUND = "0000110b-0000-1000-8000-00805f9b34fb"
AUDIO = 4                   # the major part of a device's Class
STAYS_ON_S = 60.0           # the radio, after a search, if there are no known headphones
BUSY_S = 2.0
FORGET_S = 5.0


def _plays(device: dict) -> bool:
    if PLAYS_SOUND in (device.get("UUIDs") or []):
        return True
    # before the first connection it may not say everything it can do
    return not device["Paired"] and (device.get("Class", 0) >> 8) & 0x1F == AUDIO


class BluetoothService(Follower):
    name = "bluetooth"
    follows = (BLUEZ, BLUEALSA)
    not_there = "Bluetooth is not\navailable"

    def __init__(self, bus: Bus, volume: VolumeService, music: MusicService, search_s: float = 8.0, connect_s: float = 15.0):
        super().__init__(bus)
        self._volume, self._music = volume, music
        self._search_s, self._connect_s = search_s, connect_s
        self._radio, self._on = "", False
        self._using = ""            # path of the headphones that have the sound
        self._joining = ""          # path of those that are being connected
        self._agent = False         # BlueZ knows whom to ask
        self._on_until = 0.0        # the radio stays on until then, even without known headphones
        bus.provide(AGENT_PATH, AGENT, self._asked)
        self.calls = {"known": Call(self._known, own=True, quick=True), "search": Call(self._search, own=True),
                      "connect": Call(self._connect, own=True), "disconnect": Call(self._disconnect, own=True),
                      "forget": Call(self._forget, own=True)}

    # -- how things are -------------------------------------------------------------------------
    def heard(self, path, interface, member, args):
        if member == RESTARTED:
            self._agent = False

    def _tell(self, path: str, interface: str, method: str, signature: str = "", *args, timeout: float = 10.0):
        self._bus.call(BLUEZ, path, interface, method, signature, args, timeout)

    def _devices(self) -> dict[str, dict]:
        """Everything BlueZ knows of that plays sound: path -> properties."""
        objects = self._bus.objects(BLUEZ)
        self._radio = min((p for p, o in objects.items() if RADIO in o), default="")       # hci0, the one inside
        if not self._radio:
            raise ServiceError(self.not_there)
        self._on = objects[self._radio][RADIO]["Powered"]
        return {p: o[DEVICE] for p, o in objects.items() if DEVICE in o and p.startswith(self._radio + "/") and _plays(o[DEVICE])}

    def _lines(self) -> set[str]:
        """The devices that sound can go to now."""
        return {o[BLUEALSA + ".PCM1"]["Device"] for o in self._bus.objects(BLUEALSA).values()
                if o.get(BLUEALSA + ".PCM1", {}).get("Transport", "").startswith("A2DP-source")}

    def look(self) -> dict:
        try:
            devices, lines = self._devices(), self._lines()
        except (BusError, ServiceError):
            self._release()
            raise
        if not self._agent:
            self._introduce()
        known = {p for p, d in devices.items() if d["Paired"]}
        if self._using and self._using not in lines:
            self._release()
        if not self._joining:
            for path in lines & known - {self._using}:
                if self._using:
                    self._try(path, "Disconnect")       # BlueALSA plays on those that came last: there may be only one
                else:
                    try:
                        self._use(path, devices[path]["Address"])
                    except ServiceError as exc:
                        log.warning("headphones: %s", exc)
                        self._try(path, "Disconnect")
            self._power(bool(known) or time.monotonic() < self._on_until)
            for path in known:
                self._trust(path, devices[path])
        return {"name": devices[self._using]["Alias"] if self._using in devices else None}

    def _welcome(self, path: str) -> bool:
        """May these connect by themselves? Not while others have the sound: BlueALSA plays on those that came last,
        and the volume was chosen for the others."""
        return not self._using or path in (self._using, self._joining)

    def _trust(self, path: str, device: dict):
        """BlueZ lets trusted ones in without asking, and asks our agent about the others."""
        if device["Trusted"] != self._welcome(path):
            try:
                self._bus.set(BLUEZ, path, DEVICE, "Trusted", "b", self._welcome(path))
            except BusError as exc:
                log.info("Bluetooth: %s", exc.name)     # they are gone, or it is tried again at the next look

    def _power(self, on: bool):
        with self._looking:             # one thread at a time: BlueZ refuses the second
            until = time.monotonic() + BUSY_S
            while on != self._on:
                try:
                    self._bus.set(BLUEZ, self._radio, RADIO, "Powered", "b", on)
                    self._on = on
                except BusError as exc:
                    # .Busy: somebody else is switching it, BlueZ itself for example
                    if not exc.name.endswith(".Busy") or time.monotonic() > until or self._closed.wait(0.05):
                        log.warning("Bluetooth radio: %s", exc.name)
                        return

    def _introduce(self):
        try:
            self._tell(BLUEZ_ROOT, BLUEZ + ".AgentManager1", "RegisterAgent", "os", AGENT_PATH, "NoInputNoOutput")
            self._tell(BLUEZ_ROOT, BLUEZ + ".AgentManager1", "RequestDefaultAgent", "o", AGENT_PATH)
        except BusError as exc:
            if not exc.name.endswith(".AlreadyExists"):
                log.warning("Bluetooth agent: %s", exc.name)
                return
        self._agent = True

    def _asked(self, member: str, args: tuple):
        """BlueZ asks whether a device may do something. Only the one being connected may, and known ones while no others are in use."""
        if member in ("Release", "Cancel"):
            return
        if member in ("RequestAuthorization", "AuthorizeService"):
            try:
                if args[0] == self._joining or self._welcome(args[0]) and self._bus.get(BLUEZ, args[0], DEVICE, "Paired"):
                    return
            except BusError:
                pass        # it does not know them itself
        raise BusError(BLUEZ + ".Error.Rejected")

    # -- where the sound goes ---------------------------------------------------------------------
    def _use(self, path: str, address: str):
        with self._looking:
            try:
                self._music.switch("bluetooth", address)
            except ServiceError:
                if self._volume.state()["output"] != "bluetooth" or not self._volume.is_ready("bluetooth", address):
                    raise
                # they have the sound. Only the music does not go on, because another app plays there
            self._using = path

    def _release(self):
        """Back to the jack, in silence."""
        with self._looking:
            if self._using:
                try:
                    self._music.switch("wired", go_on=False)
                    self._using = ""
                except ServiceError as exc:
                    log.warning("back to the jack: %s", exc)
                    if self._volume.state()["output"] == "wired":
                        self._using = ""

    # -- calls --------------------------------------------------------------------------------------
    def _change(self, work):
        self.ready()
        try:
            return work()
        except BusError as exc:
            log.info("Bluetooth: %s", exc.name)
            self.look_again()
            raise ServiceError(self.not_there if self._seen is None else "No answer") from None
        finally:
            self.look_again()
            self.changed()

    def _describe(self, devices: dict[str, dict]) -> list[dict]:
        out = [{"id": d["Address"], "name": d["Alias"], "known": d["Paired"], "connected": p == self._using} for p, d in devices.items()]
        return sorted(out, key=lambda d: d["name"].casefold())

    def _known(self, args: dict) -> list[dict]:
        self.ready()
        try:
            return self._describe({p: d for p, d in self._devices().items() if d["Paired"]})
        except BusError:
            raise ServiceError(self.not_there) from None

    def _discover(self, found):
        """Search until found() or until the time is over."""
        self._on_until = time.monotonic() + max(STAYS_ON_S, 2 * self._search_s)
        with self._looking:
            self._devices()
            self._power(True)
        try:
            self._tell(self._radio, RADIO, "SetDiscoveryFilter", "a{sv}", {"Transport": ("s", "bredr")})
            self._tell(self._radio, RADIO, "StartDiscovery")
        except BusError as exc:
            if not exc.name.endswith(".InProgress"):
                raise
        try:
            until = time.monotonic() + self._search_s
            while time.monotonic() < until and not found() and not self._closed.wait(0.2 if self._search_s > 1 else 0.01):
                pass
        finally:
            self._try(self._radio, "StopDiscovery", RADIO)
            off = threading.Timer(STAYS_ON_S + 1, self._news.set)
            off.daemon = True
            off.start()

    def _search(self, args: dict) -> list[dict]:
        def work():
            self._discover(lambda: False)
            return self._describe({p: d for p, d in self._devices().items() if d["Paired"] or d.get("Name")})
        return self._change(work)

    def _find(self, address: str) -> tuple[str, dict]:
        return next(((p, d) for p, d in self._devices().items() if d["Address"] == address), ("", {}))

    def _connect(self, args: dict):
        address = arg(args, "id", str)
        self._change(lambda: self._connect_it(address))

    def _connect_it(self, address: str):
        self._on_until = time.monotonic() + STAYS_ON_S
        path, device = self._find(address)
        if not path:                # BlueZ forgets what it found after half a minute
            self._discover(lambda: self._find(address)[0])
            path, device = self._find(address)
            if not path:
                raise ServiceError("No answer")
        self._power(True)
        before = self._using
        self._joining = path
        try:
            if not device["Paired"]:
                self._tell(path, DEVICE, "Pair", timeout=30.0)
            self._trust(path, {"Trusted": False})       # they may connect by themselves from now on
            if path not in self._lines():
                self._tell(path, DEVICE, "Connect", timeout=30.0)
                until = time.monotonic() + self._connect_s
                while path not in self._lines():
                    if time.monotonic() > until or self._closed.wait(0.1 if self._connect_s > 1 else 0.01):
                        raise ServiceError("No answer")
            if path != self._using:
                self._use(path, address)
        except (BusError, ServiceError):
            self._try(path, "Disconnect")
            if not device["Paired"]:
                self._try(self._radio, "RemoveDevice", RADIO, "o", path)
            raise
        finally:
            self._joining = ""
        if before and before != path:
            self._try(before, "Disconnect")

    def _try(self, path: str, method: str, interface: str = DEVICE, signature: str = "", *args):
        try:
            self._tell(path, interface, method, signature, *args)
        except BusError:
            pass        # it is so already

    def _disconnect(self, args: dict):
        address = arg(args, "id", str, None)

        def work():
            with self._looking:
                path = self._using
                if not path or (address is not None and self._find(address)[0] != path):
                    return
                self._release()
                self._tell(path, DEVICE, "Disconnect")
        self._change(work)

    def _forget(self, args: dict):
        address = arg(args, "id", str)

        def work():
            path, _ = self._find(address)
            if path:
                if path == self._using:
                    self._release()
                self._on_until = 0.0
                self._remove(path)
        self._change(work)

    def _remove(self, path: str):
        """BlueZ may say that it is done and still know them, when they have just connected by themselves."""
        until = time.monotonic() + FORGET_S
        while True:
            try:
                self._tell(self._radio, RADIO, "RemoveDevice", "o", path)
            except BusError as exc:
                if not exc.name.endswith(".DoesNotExist"):
                    raise
            if not self._bus.objects(BLUEZ).get(path, {}).get(DEVICE, {}).get("Paired"):
                return
            if time.monotonic() > until or self._closed.wait(0.1):
                raise ServiceError("No answer")
