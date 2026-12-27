"""Pretend parts of Linux, for the tests of the real services."""

import queue
import re
import shlex
import socket
import subprocess
import threading
import time
from typing import NamedTuple

from jeepney import Endianness, Header, HeaderFields, Message, MessageType

from shuffy.bus import BusError
from shuffy.services.volume import CONTROLS


class Card:
    """ALSA as far as shuffy uses it: a control appears with the first sound, at its maximum."""

    def __init__(self):
        self.controls, self.said, self.broken = {}, [], ""

    def __call__(self, args, **options):
        assert not options.get("shell") and options["timeout"] and options["env"]["LC_ALL"] == "C"
        self.said.append(args)
        out, name = "", None
        if self.broken and self.broken in " ".join(args):
            return subprocess.CompletedProcess(args, 1, "", "broken")
        if args[0] == "aplay":
            device = args[args.index("-D") + 1]
            assert options["input"] == bytes(8)
            self.controls.setdefault(CONTROLS["bluetooth" if "bluetooth" in device else "wired"], 255)
        else:
            name = args[-2 if "cset" in args else -1]
            name = re.fullmatch("name='(.*)'", name)[1]
            if name not in self.controls:
                return subprocess.CompletedProcess(args, 1, "", "no such control")
            if "cset" in args:
                self.controls[name] = int(args[-1])
            else:
                out = f"numid=1,iface=MIXER,name='{name}'\n  ; type=INTEGER,min=0,max=255\n  : values={self.controls[name]},{self.controls[name]}\n"
        return subprocess.CompletedProcess(args, 0, out, "")


class Ack(Exception):
    pass


class FakeMPD:
    """An MPD without sound. Time is what `clock` says; `log` has every command that was carried out."""

    def __init__(self, songs=(), playlists=None, clock=time.monotonic, port=0):
        self.songs, self.playlists, self.clock = {s.file: s for s in songs}, dict(playlists or {}), clock
        self.log, self.queue, self.at, self.state, self.error = [], [], 0, "stop", ""
        self.outputs = {"wired": True, "bluetooth": False}
        self.no_output = False          # the device cannot be opened
        self.updating = False
        self._before = self._since = 0.0
        self._played = {}
        self._lock = threading.Condition(threading.RLock())
        self._news: dict[socket.socket, set] = {}
        self.up = True
        self._server = socket.create_server(("127.0.0.1", port))
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._tick, daemon=True).start()

    def stop(self):
        with self._lock:
            self.up = False
            for c in self._news:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self._lock.notify_all()
        try:
            self._server.shutdown(socket.SHUT_RDWR)     # wakes accept() on Linux
        except OSError:
            pass
        self._server.close()

    def tell(self, *what):
        with self._lock:
            for waiting in self._news.values():
                waiting.update(what)
            self._lock.notify_all()

    # -- playing ----------------------------------------------------------------------
    def _now(self):
        self._played.update(self.songs)         # MPD goes on with a file that was deleted meanwhile
        return self._played[self.queue[self.at]]

    def elapsed(self):
        return self._before + (self.clock() - self._since if self.state == "play" else 0)

    def _go(self, at):
        self.at, self._before, self._since = at, 0.0, self.clock()
        self.state = "play" if at < len(self.queue) else "stop"
        if self.state == "play" and self.no_output:
            self.state, self.error = "pause", "Failed to open audio output"
        self.tell("player")

    def catch_up(self):
        with self._lock:
            while self.state == "play" and (length := self._now().duration) and self.elapsed() >= length:
                over = self.elapsed() - length
                self._go(self.at + 1)
                self._before = over if self.state == "play" else 0.0

    def _tick(self):
        while self.up:
            self.catch_up()
            time.sleep(0.01)

    # -- the protocol -----------------------------------------------------------------
    def _accept(self):
        while self.up:
            try:
                connection, _ = self._server.accept()
            except OSError:
                return
            with self._lock:
                self._news[connection] = set()
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        file = connection.makefile("rb")
        try:
            connection.sendall(b"OK MPD 0.23.5\n")
            batch = None
            while line := file.readline().decode().rstrip("\n"):
                if line == "command_list_begin":
                    batch = []
                elif line == "command_list_end":
                    connection.sendall(self._answer(batch))
                    batch = None
                elif batch is not None:
                    batch.append(line)
                elif line.startswith("idle"):
                    connection.sendall(self._idle(connection, set(line.split()[1:])))
                elif line == "close":
                    return
                else:
                    connection.sendall(self._answer([line]))
        except OSError:
            pass
        finally:
            with self._lock:
                self._news.pop(connection, None)
            file.close()
            connection.close()

    def _idle(self, connection, wanted):
        with self._lock:
            while self.up and not (found := self._news[connection] & wanted):
                self._lock.wait()
            if not self.up:
                raise OSError("stopped")
            self._news[connection] -= wanted
        return "".join(f"changed: {f}\n" for f in sorted(found)).encode() + b"OK\n"

    def _answer(self, commands):
        out = []
        with self._lock:
            for n, line in enumerate(commands):
                name, *args = shlex.split(line)
                self.log.append(" ".join([name, *args]))
                self.catch_up()
                try:
                    method = getattr(self, f"_do_{name}", None)
                    if method is None:
                        raise Ack(f"[5@{n}] {{}} unknown command")
                    out += method(*args) or []
                except Ack as exc:
                    text = str(exc) if str(exc).startswith("[") else f"[50@{n}] {{{name}}} {exc}"
                    return "".join(f"{o}\n" for o in out).encode() + f"ACK {text}\n".encode()
        return "".join(f"{o}\n" for o in out).encode() + b"OK\n"

    def _song(self, s, at=None):
        out = [f"file: {s.file}", "Last-Modified: 2026-01-01T00:00:00Z"]
        out += [f"Title: {s.title}"] if s.title else []
        out += [f"Artist: {s.artist}", "Artist: Somebody Else"] if s.artist else []
        out += [f"Time: {round(s.duration)}", f"duration: {s.duration:.3f}"] if s.duration else []
        return out + ([f"Pos: {at}", f"Id: {at + 1}"] if at is not None else [])

    def _do_status(self):
        out = ["repeat: 0", "random: 0", f"playlistlength: {len(self.queue)}", f"state: {self.state}"]
        out += ["updating_db: 1"] if self.updating else []
        out += [f"error: {self.error}"] if self.error else []
        if self.state != "stop":
            length = self._now().duration
            out += [f"song: {self.at}", f"songid: {self.at + 1}", f"elapsed: {self.elapsed():.3f}"]
            out += [f"duration: {length:.3f}"] if length else []
        return out

    def _do_currentsong(self):
        return self._song(self._now(), self.at) if self.state != "stop" else []

    def _do_listallinfo(self):
        out = ["directory: some", "playlist: some/odd.m3u"]
        for s in self.songs.values():
            out += self._song(s)
        return out

    def _do_listplaylists(self):
        if self.playlists is None:
            raise Ack("Failed to open /srv/music/playlists: No such file or directory")
        return [line for n in self.playlists for line in (f"playlist: {n}", "Last-Modified: 2026-01-01T00:00:00Z")]

    def _do_listplaylist(self, name):
        if name not in self.playlists:
            raise Ack("No such playlist")
        return [f"file: {f}" for f in self.playlists[name]]

    def _do_add(self, file):
        if file not in self.songs:
            raise Ack("No such directory")
        self.queue.append(file)
        self._played[file] = self.songs[file]
        self.tell("playlist")

    def _do_clear(self):
        self.queue, self.state, self.at = [], "stop", 0
        self.tell("playlist", "player")

    def _do_play(self, at=None):
        self._go(int(at) if at is not None else self.at)

    def _do_pause(self, on):
        if self.state != "stop":
            self._before, self._since = self.elapsed(), self.clock()
            self.state = "pause" if on == "1" else "play"
            if self.state == "play" and self.no_output:
                self.state, self.error = "pause", "Failed to open audio output"
            self.tell("player")

    def _do_stop(self):
        self.state = "stop"
        self.tell("player")

    def _do_clearerror(self):
        self.error = ""

    def _do_update(self):
        return ["updating_db: 1"]

    def _do_outputs(self):
        return [line for n, (name, on) in enumerate(self.outputs.items())
                for line in (f"outputid: {n}", f"outputname: {name}", "plugin: alsa", f"outputenabled: {int(on)}")]

    def _output(self, n, on):
        self.outputs[list(self.outputs)[int(n)]] = on
        self.tell("output")

    def _do_enableoutput(self, n):
        self._output(n, True)

    def _do_disableoutput(self, n):
        self._output(n, False)


class FakeLinux:
    """The system bus without a bus: what shuffy.bus.Bus offers, for the pretend programs below."""

    def __init__(self):
        self.programs, self.listeners, self.handlers, self.said = {}, [], {}, []
        self._work = queue.SimpleQueue()
        threading.Thread(target=self._carry_out, daemon=True).start()

    def _carry_out(self):
        while (work := self._work.get()) is not None:
            work()

    def add(self, service, program):
        """Also in place of an old one: it was started again."""
        self.programs[service] = program
        program.linux, program.service = self, service
        self.signal(service, "", "", "restarted")

    def remove(self, service):
        self.programs.pop(service)
        self.signal(service, "", "", "restarted")

    def signal(self, service, path, interface, member, *args):
        for wanted, callback in list(self.listeners):
            if wanted == service:
                self._work.put(lambda callback=callback: callback(path, interface, member, args))

    def _program(self, service):
        if service not in self.programs:
            raise BusError("org.freedesktop.DBus.Error.ServiceUnknown")
        return self.programs[service]

    def call(self, service, path, interface, method, signature="", args=(), timeout=10.0):
        self.said.append((interface.rpartition(".")[2], method, args))
        jeepney_can_send(signature, args)
        done = getattr(self._program(service), "do_" + method)(path, *args)
        return done if isinstance(done, tuple) else () if done is None else (done,)

    def get(self, service, path, interface, name):
        return self.get_all(service, path, interface)[name]

    def get_all(self, service, path, interface):
        objects = self._program(service).objects()
        if path not in objects:
            raise BusError("org.freedesktop.DBus.Error.UnknownObject")
        return objects[path][interface]

    def set(self, service, path, interface, name, signature, value, timeout=10.0):
        self.said.append((interface.rpartition(".")[2], "Set " + name, value))
        jeepney_can_send(signature, (value,))
        self._program(service).set(path, name, value)

    def objects(self, service):
        return self._program(service).objects()

    def listen(self, service, callback):
        self.listeners.append((service, callback))
        self.signal(service, "", "", "restarted")

    def provide(self, path, interface, handler):
        self.handlers[path, interface] = handler

    def close(self):
        self._work.put(None)


def jeepney_can_send(signature, args):
    """The types are right: the real one would fail on this."""
    Message(Header(Endianness.little, MessageType.method_call, 0, 1, -1, -1, {HeaderFields.signature: signature} if signature else {}),
            tuple(args)).serialise(1)


class Net(NamedTuple):
    strength: int
    flags: tuple[int, int, int]         # Flags, WpaFlags, RsnFlags
    password: str | None = None
    answers: bool = True
    hidden: bool = False


OPEN, WEP, WPA2, WPA3, COMPANY = (0, 0, 0), (1, 0, 0), (1, 0, 0x188), (1, 0, 0x488), (1, 0, 0x288)


class FakeNM:
    """NetworkManager with one radio. Its states come one after the other, a few milliseconds apart."""
    ROOT = "/org/freedesktop/NetworkManager"
    NM = "org.freedesktop.NetworkManager"
    RADIO = ROOT + "/Devices/3"

    def __init__(self, networks, saved=()):
        self.networks: dict[bytes, list[Net]] = {n: v if isinstance(v, list) else [v] for n, v in networks.items()}
        self.on, self.state, self.active, self.scans = True, 30, None, 0
        self.saved: dict[str, dict] = {}        # path -> settings
        self.count, self.joins = 0, 0
        self.scan_refused = False
        self.silent = False                     # joining never ends
        self.blind = False                      # it searches for the first time, and has found nothing yet
        self.warm = True                        # False: the radio was just switched on, and finds nothing yet
        for name, password in saved:
            self._save(name, password)

    def _save(self, ssid, password):
        self.count += 1
        path = f"{self.ROOT}/Settings/{self.count}"
        self.saved[path] = {"connection": {"id": "x", "type": "802-11-wireless"}, "802-11-wireless": {"ssid": ssid}, "secret": password}
        return path

    def _points(self):
        mine = {s["802-11-wireless"]["ssid"] for s in self.saved.values() if s["802-11-wireless"].get("hidden")}
        points = [(ssid, net) for ssid, nets in self.networks.items() for net in nets if not net.hidden or ssid in mine] if self.on and self.warm and not self.blind else []
        return {f"{self.ROOT}/AccessPoint/{i}": point for i, point in enumerate(points)}

    def objects(self):
        ssid = self.saved[self.active]["802-11-wireless"]["ssid"] if self.active and self.state == 100 else None
        points = self._points()
        now = next((p for p, (s, _) in points.items() if s == ssid), "/")
        out = {self.ROOT: {self.NM: {"WirelessEnabled": self.on}},
               self.ROOT + "/Devices/1": {self.NM + ".Device": {"DeviceType": 14, "State": 100}},
               self.RADIO: {self.NM + ".Device": {"DeviceType": 2, "State": self.state if self.on and self.warm else 20,
                                                  "ActiveConnection": self.ROOT + "/ActiveConnection/1" if self.active else "/",
                                                  "Ip4Config": self.ROOT + "/IP4Config/1" if self.state == 100 else "/"},
                            self.NM + ".Device.Wireless": {"ActiveAccessPoint": now, "LastScan": self.scans}},
               self.ROOT + "/ActiveConnection/1": {self.NM + ".Connection.Active": {"Connection": self.active or "/"}},
               self.ROOT + "/IP4Config/1": {self.NM + ".IP4Config": {"AddressData": [{"address": "10.0.0.7", "prefix": 24}]}}}
        for path, (s, net) in points.items():
            out[path] = {self.NM + ".AccessPoint": dict(zip(("Flags", "WpaFlags", "RsnFlags"), net.flags), Ssid=s, Strength=net.strength)}
        return out

    def _to(self, state, reason=0):
        old, self.state = self.state, state
        self.linux.signal(self.service, self.RADIO, self.NM + ".Device", "StateChanged", state, old, reason)

    def do_GetDevices(self, path):
        return [self.ROOT + "/Devices/1", self.RADIO]

    def do_GetAllAccessPoints(self, path):
        return list(self._points())

    def do_RequestScan(self, path, options):
        if self.scan_refused:
            raise BusError(self.NM + ".Device.NotAllowed")

        def later():
            time.sleep(0.02)
            self.scans += 1
            self.linux.signal(self.service, path, "org.freedesktop.DBus.Properties", "PropertiesChanged", self.NM + ".Device.Wireless", {}, [])
        threading.Thread(target=later, daemon=True).start()

    def do_ListConnections(self, path):
        return list(self.saved)

    def do_GetSettings(self, path):
        return {k: v for k, v in self.saved[path].items() if k != "secret"}

    def do_Delete(self, path):
        if self.active == path:
            self.active = None
            self._to(30, 39)
        del self.saved[path]

    def do_AddAndActivateConnection(self, path, settings, device, point):
        plain = {group: {k: v for k, (_, v) in values.items()} for group, values in settings.items()}
        security = plain.get("802-11-wireless-security", {})
        saved = self._save(plain["802-11-wireless"]["ssid"], security.get("psk"))
        self.saved[saved]["802-11-wireless"] = plain["802-11-wireless"]
        self.saved[saved]["802-11-wireless-security"] = {"key-mgmt": security.get("key-mgmt")}
        return saved, self.do_ActivateConnection(path, saved, device, point)

    def do_ActivateConnection(self, path, saved, device, point):
        self.joins += 1
        threading.Thread(target=self._join, args=(self.joins, saved), daemon=True).start()
        return self.ROOT + "/ActiveConnection/1"

    def _join(self, number, saved):
        def go(state, reason=0):
            time.sleep(0.004)
            if self.joins == number and saved in self.saved:
                self._to(state, reason)
        if self.state == 100:
            go(110, 60), go(30, 60)
        settings, self.active = self.saved[saved], saved
        net = next(iter(self.networks.get(settings["802-11-wireless"]["ssid"], [])), None)
        go(40), go(50)
        if self.silent:
            return
        if net is None or not net.answers:
            go(120, 53), go(30)
        elif net.hidden and (net.password is None) != (settings["secret"] is None):
            go(120, 53), go(30)         # an open one and one with a password are not the same network
        elif net.password is not None and settings["secret"] != net.password:
            if net.flags[2] & 0x400:        # WPA3: it says that the network was not found. Seen with NetworkManager 1.52
                go(60), go(40), go(50), go(120, 53), go(30)
            else:
                go(60, 8), go(120, 7), go(30)
        else:
            go(70), go(100)
            return
        if self.joins == number:
            self.active = None

    def do_DeactivateConnection(self, path, active):
        self.joins += 1
        self.active = None
        self._to(30, 39)

    def set(self, path, name, value):
        assert name == "WirelessEnabled"
        self.on = value
        self.linux.signal(self.service, path, "org.freedesktop.DBus.Properties", "PropertiesChanged", self.NM, {name: value}, [])
        if not value:
            self.joins += 1
            self.active = None
            self._to(20)
        elif self.saved:
            self.do_ActivateConnection(path, list(self.saved)[-1], self.RADIO, "/")


SOUND = "0000110b-0000-1000-8000-00805f9b34fb"      # the UUID of "plays sound"


class Buds(NamedTuple):
    """Something with Bluetooth."""
    name: str
    uuids: tuple[str, ...] = (SOUND,)
    answers: bool = True
    sound: bool = True          # BlueALSA gets a sound connection
    kind: int = 0x240404        # Class: headset


class FakeBluez:
    """BlueZ and, as `self.alsa`, BlueALSA. Add both to a FakeLinux."""
    RADIO = "/org/bluez/hci0"

    def __init__(self, around: dict[str, Buds], paired=()):
        self.around, self.on, self.searching = around, False, False
        self.found, self.paired, self.trusted, self.connected = set(paired), set(paired), set(paired), set()
        self.alsa = FakeBluealsa()
        self.radio, self.stick = True, False        # the built-in one, and one in the USB socket
        self.switching, self.switch_s, self.busy = threading.Lock(), 0.0, 0     # busy: so often somebody else is switching
        self.keeps = 0          # so often it says that a device is removed, and it is not

    def path(self, address):
        return f"{self.RADIO}/dev_{address.replace(':', '_')}"

    def _at(self, path):
        return next(a for a in self.around if self.path(a) == path)

    def objects(self):
        out = {"/org/bluez": {"org.bluez.AgentManager1": {}}}
        if self.stick:      # BlueZ lists them in any order
            out["/org/bluez/hci1"] = {"org.bluez.Adapter1": {"Powered": False, "Discovering": False, "Address": "00:00:00:00:00:02"}}
        if self.radio:
            out[self.RADIO] = {"org.bluez.Adapter1": {"Powered": self.on, "Discovering": self.searching, "Address": "00:00:00:00:00:01"}}
        for a in sorted(self.found | self.paired):
            buds = self.around[a]
            out[self.path(a)] = {"org.bluez.Device1": {
                "Address": a, "Alias": buds.name or a.replace(":", "-"), "UUIDs": list(buds.uuids), "Class": buds.kind, "Paired": a in self.paired,
                "Trusted": a in self.trusted, "Connected": a in self.connected, "Adapter": self.RADIO} | ({"Name": buds.name} if buds.name else {})}
        return out

    def _tell(self):
        self.linux.signal(self.service, self.RADIO, "org.freedesktop.DBus.Properties", "PropertiesChanged", "org.bluez.Device1", {}, [])

    def _need_radio(self):
        if not self.on:
            raise BusError("org.bluez.Error.NotReady")

    def set(self, path, name, value):
        if name == "Powered":
            if self.busy or not self.switching.acquire(blocking=False):
                self.busy = max(0, self.busy - 1)
                raise BusError("org.bluez.Error.Busy")      # seen with BlueZ 5.82
            time.sleep(self.switch_s)
            self.on = value
            self.switching.release()
            if not value:
                for a in list(self.connected):
                    self.lose(a)
        else:
            assert name == "Trusted"
            (self.trusted.add if value else self.trusted.discard)(self._at(path))
        self._tell()

    def do_RegisterAgent(self, path, agent, capability):
        assert capability == "NoInputNoOutput"

    def do_RequestDefaultAgent(self, path, agent):
        pass

    def do_SetDiscoveryFilter(self, path, wanted):
        pass

    def do_StartDiscovery(self, path):
        self._need_radio()
        self.searching = True
        self.found |= set(self.around)
        self._tell()

    def do_StopDiscovery(self, path):
        self.searching = False
        self.found = set(self.paired) | self.found
        self._tell()

    def do_Pair(self, path):
        self._need_radio()
        a = self._at(path)
        if not self.around[a].answers:
            raise BusError("org.bluez.Error.ConnectionAttemptFailed")
        self.paired.add(a)
        self._tell()

    def do_Connect(self, path):
        self._need_radio()
        a = self._at(path)
        if not self.around[a].answers:
            raise BusError("org.bluez.Error.Failed")
        self.arrive(a)

    def do_Disconnect(self, path):
        self.lose(self._at(path))

    def do_RemoveDevice(self, path, device):
        a = self._at(device)
        if self.keeps:
            self.keeps -= 1
            return      # seen with BlueZ 5.82
        if a not in self.found | self.paired:
            raise BusError("org.bluez.Error.DoesNotExist")
        self.lose(a)
        for kept in (self.found, self.paired, self.trusted):
            kept.discard(a)
        self._tell()

    def calls(self, a):
        """They are switched on and connect by themselves."""
        if a not in self.trusted:
            try:
                self.linux.handlers["/shuffy/agent", "org.bluez.Agent1"]("AuthorizeService", (self.path(a), SOUND))
            except BusError:
                return False
        self.arrive(a)
        return True

    def arrive(self, a):
        self.connected.add(a)
        self._tell()
        if self.around[a].sound:
            threading.Timer(0.03, self.alsa.arrive, [self.path(a)]).start()

    def lose(self, a):
        self.connected.discard(a)
        self.alsa.lose(self.path(a))
        self._tell()


class FakeBluealsa:
    def __init__(self):
        self.lines = []

    def objects(self):
        return {"/org/bluealsa" + d.removeprefix("/org/bluez") + "/a2dpsrc/sink": {"org.bluealsa.PCM1": {
            "Device": d, "Transport": "A2DP-source", "Mode": "sink"}} for d in self.lines}

    def arrive(self, device):
        self.lines.append(device)
        self.linux.signal(self.service, "/org/bluealsa", "org.freedesktop.DBus.ObjectManager", "InterfacesAdded", device, {})

    def lose(self, device):
        if device in self.lines:
            self.lines.remove(device)
            self.linux.signal(self.service, "/org/bluealsa", "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", device, [])
