"""Minimal MPD client over TCP (protocol: https://mpd.readthedocs.io/en/latest/protocol.html).

For today's player (shuffy.app): shuffle everything, play/pause, next, volume, current title.
There MPD scales the samples itself (mixer_type "software"): the DAC has no volume control.
For Shuffy OS (services/music.py): the parts below "Shuffy OS". There ALSA does the volume.
"""

import re
import socket

from . import config


NOT_FOUND = 50          # MPD's number for "no such song or playlist"


class MPDError(RuntimeError):
    """`code` and `at` (which command of a list) if MPD refused something, else None."""

    def __init__(self, text: str):
        super().__init__(text)
        refused = re.match(r"ACK \[(\d+)@(\d+)\]", text)
        self.code, self.at = (int(refused[1]), int(refused[2])) if refused else (None, None)


def quote(value: str) -> str:
    """Quote a string argument for MPD (backslash and double quote escaped)."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_pairs(lines: list[str]) -> dict:
    out = {}
    for line in lines:
        key, _, value = line.partition(": ")
        out.setdefault(key, value)  # first occurrence wins, e.g. the first Title
    return out


class MPDClient:
    def __init__(self, host: str = config.MPD_HOST, port: int = config.MPD_PORT, timeout: float = 3.0):
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._file = self._sock.makefile("rb")
        greeting = self._file.readline().decode("utf-8", "replace")
        if not greeting.startswith("OK MPD"):
            raise MPDError(f"unexpected greeting: {greeting!r}")

    def close(self):
        """Also ends a wait_for_change() of another thread."""
        try:
            self._sock.sendall(b"close\n")
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()

    def _read_response(self) -> list[str]:
        lines = []
        while True:
            raw = self._file.readline()
            if not raw:
                raise MPDError("connection closed")
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line == "OK":
                return lines
            if line.startswith("ACK"):
                raise MPDError(line)
            lines.append(line)

    def command(self, cmd: str) -> list[str]:
        self._sock.sendall(cmd.encode("utf-8") + b"\n")
        return self._read_response()

    def command_list(self, cmds: list[str]):
        payload = "command_list_begin\n" + "".join(c + "\n" for c in cmds) + "command_list_end\n"
        self._sock.sendall(payload.encode("utf-8"))
        self._read_response()

    def files(self) -> list[str]:
        """All song files under the music directory (relative paths)."""
        return [line[len("file: "):] for line in self.command("listall") if line.startswith("file: ")]

    def shuffle_all(self):
        """Replace the queue with every song, shuffled, and start playing."""
        songs = self.files()
        if not songs:
            raise MPDError("no songs found in the music directory")
        cmds = ["clear"] + [f"add {quote(s)}" for s in songs] + ["random 1", "play"]
        self.command_list(cmds)

    def state(self) -> str:
        return parse_pairs(self.command("status")).get("state", "stop")

    def set_volume(self, percent: int):
        """0..100 on our scale; 100 is config.VOLUME_LIMIT on MPD's."""
        percent = max(0, min(100, percent))
        self.command(f"setvol {round(percent * config.VOLUME_LIMIT / 100)}")

    def toggle_play(self):
        if self.state() == "play":
            self.command("pause 1")
        else:
            self.command("play")

    def next(self):
        self.command("next")

    def stop(self):
        self.command("stop")

    def current_title(self) -> str:
        info = parse_pairs(self.command("currentsong"))
        if "Title" in info:
            return info["Title"]
        if "file" in info:
            return info["file"].rsplit("/", 1)[-1]
        return ""

    # -- Shuffy OS -------------------------------------------------------------------------
    def status(self) -> dict[str, str]:
        return parse_pairs(self.command("status"))

    def current(self) -> dict[str, str]:
        return parse_pairs(self.command("currentsong"))

    def library(self) -> list[dict[str, str]]:
        """Every song with its tags."""
        songs: list[dict[str, str]] = []
        song: dict[str, str] | None = None
        for line in self.command("listallinfo"):
            key, _, value = line.partition(": ")
            if key == "file":
                song = {}
                songs.append(song)
            elif key in ("directory", "playlist"):
                song = None
            if song is not None:
                song.setdefault(key, value)
        return songs

    def playlists(self) -> dict[str, list[str]]:
        """Name -> files, also those that are not there."""
        out = {}
        try:
            lines = self.command("listplaylists")
        except MPDError as exc:
            if exc.code is None:
                raise           # the connection
            return out          # there is no folder for them
        for line in lines:
            if line.startswith("playlist: "):
                name = line.removeprefix("playlist: ")
                try:
                    out[name] = [f.removeprefix("file: ") for f in self.command(f"listplaylist {quote(name)}") if f.startswith("file: ")]
                except MPDError as exc:
                    if exc.code is None:
                        raise       # the connection. Otherwise this one cannot be read: do without it
        return out

    def load(self, files: list[str]) -> set[str]:
        """Put these in place of what was there. Returns those that MPD does not have."""
        self.command("clear")
        missing, first = set(), 0
        while first < len(files):
            part = files[first:first + 500]
            try:
                self.command_list([f"add {quote(f)}" for f in part])
                first += len(part)
            except MPDError as exc:
                if exc.code != NOT_FOUND:
                    raise
                missing.add(part[exc.at])       # MPD has carried out what came before it
                first += exc.at + 1
        return missing

    def outputs(self) -> dict[str, tuple[str, bool]]:
        """Name -> number, and whether the sound goes there."""
        out, number, name = {}, "", ""
        for line in self.command("outputs"):
            key, _, value = line.partition(": ")
            if key == "outputid":
                number = value
            elif key == "outputname":
                name = value
            elif key == "outputenabled":
                out[name] = number, value == "1"
        return out

    def output(self, name: str, again: bool = False):
        """Only this one. Does nothing if MPD has no output of that name. `again`: close it first."""
        found = {n: number for n, (number, _) in self.outputs().items()}
        if name in found:
            if again:
                self.command(f"disableoutput {found[name]}")
            self.command(f"enableoutput {found[name]}")
            for other in found.keys() - {name}:
                self.command(f"disableoutput {found[other]}")

    def wait_for_change(self, *what: str) -> set[str]:
        """Waits as long as it takes. Changes since the last call, or since connecting, count too."""
        self._sock.settimeout(None)
        return {line.removeprefix("changed: ") for line in self.command("idle " + " ".join(what))}
