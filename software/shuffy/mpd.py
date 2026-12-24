"""Minimal MPD client over TCP (protocol: https://mpd.readthedocs.io/en/latest/protocol.html).

Only what the player needs: shuffle everything, play/pause, next, volume, current title.
MPD scales the samples itself (mixer_type "software"): the DAC has no volume control.
"""

import socket

from . import config


class MPDError(RuntimeError):
    pass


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
        try:
            self._sock.sendall(b"close\n")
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
