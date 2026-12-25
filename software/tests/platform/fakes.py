"""Pretend parts of Linux, for the tests of the real services."""

import re
import shlex
import socket
import subprocess
import threading
import time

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
