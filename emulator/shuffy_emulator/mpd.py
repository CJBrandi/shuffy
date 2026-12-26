"""MPD's protocol, as far as shuffy uses it, with a clock instead of sound.

https://mpd.readthedocs.io/en/latest/protocol.html. Outputs, playlist folder and kind of volume
come from the firmware's own MPD settings.
"""

import asyncio
import json
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import music
from .music import SONGS, Song

SUBSYSTEMS = {"database", "update", "stored_playlist", "playlist", "player", "mixer", "output", "options"}
LOOK_S = 2.0        # how often new files are looked for, and only while a program waits for news


class MpdError(Exception):
    def __init__(self, number: int, text: str):
        super().__init__(text)
        self.number = number


@dataclass
class Output:
    name: str = "shuffy DAC"
    device: str = "default"
    mixer: str = "software"
    on: bool = True


OS_OUTPUTS = [Output("wired", "shuffy", "none"), Output("bluetooth", "shuffy_bluetooth", "none", False)]


@dataclass
class Settings:
    outputs: list[Output]
    playlists: str = "/var/lib/mpd/playlists"

    @classmethod
    def read(cls, text: str) -> "Settings":
        text = re.sub(r"(?m)^\s*#.*$", "", text)
        found = cls([])
        for block in re.findall(r"audio_output\s*\{(.*?)\}", text, re.S):
            values = dict(re.findall(r"(\w+)\s+\"([^\"]*)\"", block))
            found.outputs.append(Output(values.get("name", "?"), values.get("device", "default"), values.get("mixer_type", "hardware"),
                                        values.get("enabled", "yes") == "yes"))
        if m := re.search(r"playlist_directory\s+\"([^\"]*)\"", text):
            found.playlists = m[1]
        return found


def words(line: str) -> list[str]:
    """Splits a command as MPD does: only double quotes and backslashes in them mean something."""
    found = re.findall(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^\s"]+))(?=\s|$)', line)
    if not found or re.sub(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^\s"]+))(?=\s|$)', "", line).strip():
        raise MpdError(5, "Invalid unquoted character" if line.strip() else "No command given")
    return [b or re.sub(r"\\(.)", r"\1", a) for a, b in found]


class _Connection:
    def __init__(self, writer):
        self.writer = writer
        self.news: set[str] = set()             # since the last idle
        self.waits: set[str] | None = None      # idle: for these

    def tell(self):
        if self.waits is not None and (now := self.news & self.waits):
            self.news -= now
            self.waits = None
            self.writer.write(("".join(f"changed: {n}\n" for n in sorted(now)) + "OK\n").encode())


class PretendMpd:
    """The state, and `command()`, which answers one command line."""

    def __init__(self, clock=time.monotonic, say: Callable[[str], None] = lambda text: None):
        self._clock, self._say = clock, say
        self.songs: dict[str, Song] = {s.file: s for s in SONGS}
        self.settings = Settings([Output()])
        self.open: Callable[[str], object] = lambda device: None    # opens a sound device, or raises an error with its words
        self.loudness: Callable[[str], str] = lambda device: ""
        self._library: music.Library | None = None
        self._playlists: Path | None = None
        self._file: Path | None = None
        self._connections: set[_Connection] = set()
        self._server: asyncio.Server | None = None
        self.port = 0
        self._timer: asyncio.TimerHandle | None = None
        self._looking: asyncio.Task | None = None
        self._update = 0            # number of the last search for songs
        self._scanning = 0          # searches that are going on
        self.reset()

    def reset(self):
        self.queue: list[str] = []
        self._queued: dict[str, Song] = {}
        self.position = 0
        self.state = "stop"
        self.volume = 100
        self.error = self._said = ""
        self.modes = {"random": 0, "repeat": 0, "single": 0, "consume": 0}
        self._before = 0.0          # seconds played before the last start
        self._started = 0.0

    # -- the program ---------------------------------------------------------------
    async def reserve(self):
        """Find a port that stays the same, so that programs find MPD again after it was away."""
        self._server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    @property
    def running(self) -> bool:
        return self._server is not None

    async def start(self, card: Path, settings: Settings):
        if self.running:
            return
        self.reset()
        self.settings = settings
        self._library = music.Library(card / "srv" / "music")
        self._playlists = card.joinpath(*settings.playlists.strip("/").split("/"))
        self.songs = await asyncio.to_thread(self._library.scan)
        self._file = card / "var" / "lib" / "mpd" / "state"
        try:                                # restore_paused: what played before is there, but paused
            saved = json.loads(self._file.read_text(encoding="utf-8"))
            self.queue = [f for f in saved["queue"] if f in self.songs]
            if self.queue and len(self.queue) == len(saved["queue"]) and saved["state"] != "stop":
                self.position, self.state, self._before = saved["position"], "pause", saved["elapsed"]
        except (OSError, ValueError, KeyError):
            pass
        self._server = await asyncio.start_server(self.serve, "127.0.0.1", self.port)

    def stop(self, orderly=True):
        """`orderly`: it can still write down where it was."""
        if not self.running:
            return
        if orderly and self._file:
            state = {"queue": self.queue, "position": self.position, "state": self.state, "elapsed": self.elapsed()}
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._file.write_text(json.dumps(state), encoding="utf-8")
        self._server.close()
        self._server = None
        for connection in list(self._connections):
            connection.writer.close()
        for job in (self._timer, self._looking):
            if job:
                job.cancel()
        self._timer = self._looking = None
        self.reset()

    # -- news --------------------------------------------------------------------------
    def _tell(self, *what: str):
        for connection in list(self._connections):
            connection.news |= set(what)
            connection.tell()
        if "player" in what:
            self._schedule()

    def _schedule(self):
        """Wake up when the song ends."""
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self.state == "play" and self._server and self._length() is not None:
            self._timer = asyncio.get_running_loop().call_later(max(0.0, self._length() - self.elapsed()) + 0.01, self.elapsed)

    async def _look_for_files(self):
        before = await asyncio.to_thread(music.folders, self._library.top)
        while any(c.waits and "database" in c.waits for c in self._connections):
            await asyncio.sleep(LOOK_S)
            now = await asyncio.to_thread(music.folders, self._library.top)
            if now != before:
                before = now
                await self._rescan()

    async def _rescan(self):
        self._scanning += 1
        try:
            old, self.songs = self.songs, await asyncio.to_thread(self._library.scan)
        finally:
            self._scanning -= 1
        self._queued = {f: s for f in self.queue if (s := old.get(f) or self._queued.get(f))}      # a deleted song plays on
        self._tell("update", *(["database"] if old != self.songs else []))

    # -- sound ---------------------------------------------------------------------------
    def _sounds(self) -> bool:
        """Open the outputs. Without a single one, MPD pauses and says why."""
        errors = []
        for output in self.settings.outputs:
            if output.on:
                try:
                    self.open(output.device)
                    if (said := f"(music plays on “{output.name}”{self.loudness(output.device)})") != self._said:
                        self._say(said)
                        self._said = said
                    self.error = ""
                    return True
                except Exception as exc:
                    errors.append(f'Failed to open "{output.name}" (alsa); Failed to open ALSA device "{output.device}": {exc}')
        self.error = errors[0] if errors else "All audio outputs are disabled"
        self._say(f"mpd: {self.error}")
        return False

    def check_output(self):
        """A sound device may have gone away."""
        if self.state == "play" and not self._sounds():
            self._pause()

    def _pause(self):
        self._before, self.state, self._said = self.elapsed(), "pause", ""
        self._tell("player")

    # -- time ------------------------------------------------------------------
    def elapsed(self) -> float:
        """Seconds into the song. Goes on to the next song when one has ended."""
        if self.state != "play":
            return self._before
        at = self._before + self._clock() - self._started
        moved = False
        while self.state == "play" and (length := self._length()) is not None and at >= length:
            at -= length
            moved = True
            self._step(1)
            self._before, self._started = at if self.state == "play" else 0.0, self._clock()
        if moved:
            self._tell("player")
        return at if self.state == "play" else 0.0

    def _length(self) -> float | None:
        return self._about(self.queue[self.position]).seconds or None

    def _about(self, file: str) -> Song:
        return self.songs.get(file) or self._queued.get(file) or Song(file)

    def _go(self, position: int, state="play"):
        self.position, self.state = position, state
        self._before, self._started = 0.0, self._clock()

    def _step(self, by: int):
        if not self.queue:
            return
        if self.modes["random"] and len(self.queue) > 1 and by > 0:
            self._go(random.choice([i for i in range(len(self.queue)) if i != self.position]))
        elif 0 <= self.position + by < len(self.queue):
            self._go(self.position + by)
        elif self.modes["repeat"]:
            self._go((self.position + by) % len(self.queue))
        elif by > 0:
            self._go(0, "stop")
        else:
            self._go(0)

    def title(self) -> str:
        self.elapsed()
        if self.state == "stop" or not self.queue:
            return ""
        return self._about(self.queue[self.position]).title or self.queue[self.position]

    # -- commands --------------------------------------------------------------
    def command(self, line: str) -> list[str]:
        name, *args = words(line)
        if name in self.modes:
            if args not in (["0"], ["1"]):
                raise MpdError(2, "Boolean (0/1) expected")
            self.modes[name] = int(args[0])
            self._tell("options")
            return []
        method = getattr(self, f"_do_{name}", None)
        if method is None:
            raise MpdError(5, f'unknown command "{name}"')
        self.elapsed()
        try:
            return method(*args) or []
        except TypeError:
            raise MpdError(2, f'wrong number of arguments for "{name}"') from None
        except (ValueError, IndexError):
            raise MpdError(2, "Bad song index" if name in ("play", "playid") else "Integer expected") from None

    def _song(self, file: str, position: int | None = None) -> list[str]:
        song = self._about(file)
        out = [f"file: {file}"]
        out += [f"{key}: {value}" for key, value in (("Artist", song.artist), ("Title", song.title), ("Album", song.album)) if value]
        out += [f"Time: {round(song.seconds)}", f"duration: {song.seconds:.3f}"] if song.seconds else []
        return out + ([f"Pos: {position}", f"Id: {position + 1}"] if position is not None else [])

    def _tree(self, info: bool) -> list[str]:
        out, seen = [], set()
        for file in self.songs:
            folder = file.rpartition("/")[0]
            if folder and folder not in seen:
                seen.add(folder)
                out.append(f"directory: {folder}")
            out += self._song(file) if info else [f"file: {file}"]
        return out

    def _do_ping(self): pass
    def _do_listall(self, *_): return self._tree(False)
    def _do_listallinfo(self, *_): return self._tree(True)
    def _do_playlistinfo(self, *_): return [line for i, f in enumerate(self.queue) for line in self._song(f, i)]
    def _do_clearerror(self): self.error = ""

    def _do_update(self, *_):
        self._update += 1
        if self._library:
            self._scanning += 1         # from now on, not from when it really starts

            async def look():
                try:
                    await self._rescan()
                finally:
                    self._scanning -= 1
            self._searching = asyncio.get_running_loop().create_task(look())
        return [f"updating_db: {self._update}"]

    # -- outputs and volume
    def _do_outputs(self):
        return [line for i, o in enumerate(self.settings.outputs)
                for line in (f"outputid: {i}", f"outputname: {o.name}", "plugin: alsa", f"outputenabled: {int(o.on)}")]

    def _switch(self, number: str, on: bool):
        if not 0 <= int(number) < len(self.settings.outputs):
            raise MpdError(50, "No such audio output")
        if self.settings.outputs[int(number)].on != on:
            self.settings.outputs[int(number)].on = on
            self._tell("output")
            self.check_output()

    def _do_enableoutput(self, number): self._switch(number, True)
    def _do_disableoutput(self, number): self._switch(number, False)

    def has_volume(self) -> bool:
        return any(o.on and o.mixer != "none" for o in self.settings.outputs)

    def _do_getvol(self): return [f"volume: {self.volume}"] if self.has_volume() else []

    def _do_setvol(self, value):
        if not 0 <= int(value) <= 100:
            raise MpdError(2, "Invalid volume value")
        if not self.has_volume():
            raise MpdError(52, "problems setting volume")
        self.volume = int(value)
        self._tell("mixer")

    # -- playing
    def _do_stop(self):
        self._go(self.position, "stop")
        self._tell("player")

    def _skip(self, by: int):
        if self.state == "stop":
            raise MpdError(55, "Not playing")
        self._step(by)
        self.check_output()
        self._tell("player")

    def _do_next(self): self._skip(1)
    def _do_previous(self): self._skip(-1)

    def _do_clear(self):
        self.queue = []
        self._go(0, "stop")
        self._tell("playlist", "player")

    def _do_add(self, file):
        found = [f for f in self.songs if f == file or file in ("", "/") or f.startswith(file.rstrip("/") + "/")]
        if not found:
            raise MpdError(50, "No such directory")
        self.queue += found
        self._tell("playlist")

    def _do_play(self, position=None):
        if position is not None and not 0 <= int(position) < len(self.queue):
            raise ValueError
        if not self.queue:
            return
        if position is not None:
            self._go(int(position))
        elif self.state == "pause":
            self._started, self.state = self._clock(), "play"
        elif self.state == "stop":
            self._go(self.position)
        self.check_output()
        self._tell("player")

    def _do_pause(self, on=None):
        if on not in (None, "0", "1"):
            raise MpdError(2, "Boolean (0/1) expected")
        if self.state == "pause" and on != "1":
            self._do_play()
        elif self.state == "play" and on != "0":
            self._pause()

    def _do_seekcur(self, value):
        at = self.elapsed() + float(value) if value[0] in "+-" else float(value)
        if self.state != "stop":
            self._before, self._started = min(max(at, 0.0), self._length() or at), self._clock()
            self._tell("player")

    def _do_currentsong(self):
        return self._song(self.queue[self.position], self.position) if self.queue and self.state != "stop" else []

    def _do_status(self):
        out = self._do_getvol() + [f"{k}: {v}" for k, v in self.modes.items()]
        out += [f"playlistlength: {len(self.queue)}", f"state: {self.state}"]
        if self.queue and self.state != "stop":
            out += [f"song: {self.position}", f"songid: {self.position + 1}", f"elapsed: {self.elapsed():.3f}"]
            out += [f"duration: {self._length():.3f}"] if self._length() else []
        out += [f"updating_db: {max(1, self._update)}"] if self._scanning else []
        return out + ([f"error: {self.error}"] if self.error else [])

    # -- playlists
    def _lists(self) -> dict[str, Path]:
        return {p.stem: p for p in sorted(self._playlists.glob("*.m3u"))} if self._playlists and self._playlists.is_dir() else {}

    def _do_listplaylists(self):
        if not (self._playlists and self._playlists.is_dir()):
            raise MpdError(52, "Failed to open directory")
        return [line for name in self._lists() for line in (f"playlist: {name}", "Last-Modified: 2026-01-01T00:00:00Z")]

    def _entries(self, name: str) -> list[str]:
        file = self._lists().get(name)
        if file is None:
            raise MpdError(50, "No such playlist")
        lines = (line.strip() for line in file.read_text(encoding="utf-8", errors="replace").splitlines())
        return [line for line in lines if line and not line.startswith("#")]

    def _do_listplaylist(self, name): return [f"file: {f}" for f in self._entries(name)]
    def _do_listplaylistinfo(self, name): return [line for f in self._entries(name) for line in self._song(f)]

    # -- one connection --------------------------------------------------------
    async def serve(self, reader, writer):
        connection = _Connection(writer)
        self._connections.add(connection)
        writer.write(b"OK MPD 0.23.12\n")
        batch, separate = None, False
        try:
            while raw := await reader.readline():
                line = raw.decode("utf-8", "replace").strip()
                if connection.waits is not None:
                    if line != "noidle":        # MPD hangs up
                        break
                    connection.waits = None
                    writer.write(b"OK\n")
                    continue
                if line == "close":
                    break
                if line == "noidle":
                    continue
                if line in ("command_list_begin", "command_list_ok_begin"):
                    batch, separate = [], "ok" in line
                    continue
                if batch is not None and line != "command_list_end":
                    batch.append(line)
                    continue
                if line.split(" ")[0] == "idle":
                    wanted = set(words(line)[1:])
                    if wanted - SUBSYSTEMS:
                        writer.write(f"ACK [2@0] {{idle}} Unrecognized idle event: {sorted(wanted - SUBSYSTEMS)[0]}\n".encode())
                        continue
                    connection.waits = wanted or SUBSYSTEMS
                    connection.tell()
                    if self._library and "database" in (connection.waits or ()):
                        if self._looking is None or self._looking.done():
                            self._looking = asyncio.get_running_loop().create_task(self._look_for_files())
                    continue
                commands = [line] if batch is None else batch
                out, batch = [], None
                for number, command in enumerate(commands):
                    try:
                        out += self.command(command)
                        out += ["list_OK"] if separate else []
                    except MpdError as exc:
                        name = command.split(" ")[0] if exc.number != 5 else ""
                        out.append(f"ACK [{exc.number}@{number}] {{{name}}} {exc}")
                        break
                else:
                    out.append("OK")
                separate = False
                writer.write(("\n".join(out) + "\n").encode())
                await writer.drain()
        except (ConnectionError, ValueError, MpdError):
            pass
        finally:
            self._connections.discard(connection)
            writer.close()
