"""A pretend MPD: silent, with a few songs, and only the commands a player needs."""

import random
import shlex
import time

SONGS = [       # file, title, artist, seconds
    ("demo/first light.flac", "First Light", "Sample Band", 184),
    ("demo/a very long title.flac", "A Very Long Title That Does Not Fit On One Line", "Sample Band", 241),
    ("demo/night bus.mp3", "Night Bus", "The Placeholders", 203),
    ("demo/über.mp3", "Über", "The Placeholders", 95),
    ("demo/untitled.wav", None, None, 12),
]


class MpdError(Exception):
    pass


class PretendMpd:
    """The state, and `command()`, which answers one command line."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.songs = {s[0]: s for s in SONGS}
        self.reset()

    def reset(self):
        self.queue: list[str] = []
        self.position = 0
        self.state = "stop"
        self.volume = 100
        self.modes = {"random": 0, "repeat": 0, "single": 0, "consume": 0}
        self._before = 0.0          # seconds played before the last start
        self._started = 0.0

    # -- time ------------------------------------------------------------------
    def elapsed(self) -> float:
        """Seconds into the song. Goes on to the next song when one has ended."""
        if self.state != "play":
            return self._before
        at = self._before + self._clock() - self._started
        while self.state == "play" and at >= self._length():
            at -= self._length()
            self._step(1)
            self._before, self._started = at, self._clock()
        return at if self.state == "play" else 0.0

    def _length(self) -> float:
        return self.songs[self.queue[self.position]][3]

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
        song = self.songs[self.queue[self.position]]
        return song[1] or song[0]

    # -- commands --------------------------------------------------------------
    def command(self, line: str) -> list[str]:
        try:
            name, *args = shlex.split(line)
        except ValueError as exc:
            raise MpdError(f"[5@0] {{}} {exc}") from None
        method = getattr(self, f"_do_{name}", None)
        if name in self.modes:
            self.modes[name] = int(args[0])
            return []
        if method is None:
            raise MpdError(f'[5@0] {{}} unknown command "{name}"')
        self.elapsed()
        try:
            return method(*args) or []
        except (TypeError, ValueError, IndexError):
            raise MpdError(f"[2@0] {{{name}}} bad argument") from None

    def _song(self, file: str, position: int | None = None) -> list[str]:
        _, title, artist, seconds = self.songs[file]
        out = [f"file: {file}"]
        out += [f"Title: {title}"] if title else []
        out += [f"Artist: {artist}"] if artist else []
        out += [f"Time: {seconds}", f"duration: {seconds}.000"]
        return out + ([f"Pos: {position}", f"Id: {position + 1}"] if position is not None else [])

    def _do_ping(self): pass
    def _do_update(self, *_): return ["updating_db: 1"]
    def _do_listall(self, *_): return ["directory: demo"] + [f"file: {f}" for f in self.songs]
    def _do_listallinfo(self, *_): return [line for f in self.songs for line in self._song(f)]
    def _do_playlistinfo(self, *_): return [line for i, f in enumerate(self.queue) for line in self._song(f, i)]
    def _do_outputs(self): return ["outputid: 0", "outputname: pretend", "outputenabled: 1"]
    def _do_getvol(self): return [f"volume: {self.volume}"]
    def _do_next(self): self._step(1)
    def _do_previous(self): self._step(-1)
    def _do_stop(self): self._go(self.position, "stop")

    def _do_setvol(self, value):
        if not 0 <= int(value) <= 100:
            raise ValueError
        self.volume = int(value)

    def _do_clear(self):
        self.queue = []
        self._go(0, "stop")

    def _do_add(self, file):
        found = [f for f in self.songs if f == file or file in ("", "/") or f.startswith(file.rstrip("/") + "/")]
        if not found:
            raise MpdError("[50@0] {add} No such directory")
        self.queue += found

    def _do_play(self, position=None):
        if position is not None and not 0 <= int(position) < len(self.queue):
            raise ValueError
        if position is None and self.state == "pause":
            self.state, self._started = "play", self._clock()
        elif self.queue and (position is not None or self.state != "play"):
            first = random.randrange(len(self.queue)) if self.modes["random"] else self.position
            self._go(int(position) if position is not None else first)

    def _do_pause(self, on=None):
        if on == "0" or (on is None and self.state == "pause"):
            if self.state == "pause":
                self._do_play()
        elif self.state == "play":
            self._before, self.state = self.elapsed(), "pause"

    def _do_seekcur(self, value):
        at = self.elapsed() + float(value) if value[0] in "+-" else float(value)
        if self.state != "stop":
            self._before, self._started = min(max(at, 0.0), self._length()), self._clock()

    def _do_currentsong(self):
        return self._song(self.queue[self.position], self.position) if self.queue and self.state != "stop" else []

    def _do_status(self):
        out = [f"volume: {self.volume}"] + [f"{k}: {v}" for k, v in self.modes.items()]
        out += [f"playlistlength: {len(self.queue)}", f"state: {self.state}"]
        if self.queue and self.state != "stop":
            out += [f"song: {self.position}", f"songid: {self.position + 1}", f"elapsed: {self.elapsed():.3f}",
                    f"duration: {self._length()}.000"]
        return out

    # -- one connection --------------------------------------------------------
    async def serve(self, reader, writer):
        """`idle` is answered at once only by `noidle`: nothing changes here without a client asking."""
        writer.write(b"OK MPD 0.23.5\n")
        batch, separate = None, False
        try:
            while raw := await reader.readline():
                line = raw.decode("utf-8", "replace").strip()
                if line == "close":
                    break
                if line in ("command_list_begin", "command_list_ok_begin"):
                    batch, separate = [], "ok" in line
                    continue
                if line.startswith("idle"):
                    continue
                if batch is not None and line != "command_list_end":
                    batch.append(line)
                    continue
                commands = [line] if batch is None else batch
                out, batch = [], None
                try:
                    for command in commands:
                        if command != "noidle":
                            out += self.command(command)
                        out += ["list_OK"] if separate else []
                    out.append("OK")
                except MpdError as exc:
                    out.append(f"ACK {exc}")
                separate = False
                writer.write(("\n".join(out) + "\n").encode())
                await writer.drain()
        except (ConnectionError, ValueError):
            pass
        finally:
            writer.close()
