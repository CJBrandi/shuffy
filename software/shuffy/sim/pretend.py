"""Pretend music, radios and device for the simulator. Nothing here makes a sound or sends anything.

The real services have the same calls and states, so the apps cannot tell the difference.
"""

import importlib.metadata
import random
import threading
import time
import unicodedata
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import NamedTuple

from ..core.services import Call, Service, ServiceError, arg
from ..core.settings import NAME_LENGTH, Settings, host_name
from ..manifest import Manifest

PAGE = 50               # entries in one answer
SEARCH_S, CONNECT_S = 2.0, 1.5
VOLUME_STEP = 2
UNKNOWN_ARTIST = "Unknown artist"


class Song(NamedTuple):
    file: str
    title: str
    artist: str
    duration: float | None      # seconds

    @property
    def text(self) -> str:
        return self.title or PurePosixPath(self.file).stem


def _library() -> tuple[list[Song], dict[str, list[str]]]:
    artists = ("Ada Bright", "Blue Harbour", "Cedar Lane", "Dusty Rhodes", "Echo Park", "Émile Noir", "Fable & Sons",
               "Golden Hour", "Harbour Lights", "Ivy Moon", "Juniper", "The Kites")
    first = ("Amber", "Broken", "Crystal", "Distant", "Electric", "Faded", "Gentle", "Hidden", "Midnight", "Paper",
             "Silver", "Wild")
    last = ("Avenue", "Dreams", "Fire", "Garden", "Hearts", "Morning", "Rain", "River", "Signals", "Tide")
    songs = [Song(f"{artists[(i + j) % 12]}/{a} {b}.mp3", f"{a} {b}", artists[(i + j) % 12], 20.0 + (i * 7 + j * 3) % 21)
             for i, a in enumerate(first) for j, b in enumerate(last)]
    songs[7] = songs[7]._replace(title="A Song With A Rather Long Title That Goes On And On")
    songs[30] = Song("loose/Found On A Tape.mp3", "Found On A Tape", "", 25.0)
    songs[55] = Song("loose/recording 0042.wav", "", "", 21.0)
    songs[80] = songs[80]._replace(title="さくらの道")
    songs[101] = songs[101]._replace(duration=None)
    lists = {"Morning run": [s.file for s in songs[3:120:9]], "Slow evening": [s.file for s in songs[5:120:17]], "New ideas": []}
    return songs, lists


def _key(text: str) -> str:
    """For sorting: capitals and accents do not matter."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _letter(text: str) -> str:
    first = _key(text)[:1].upper()
    return first if "A" <= first <= "Z" else "#"


def _order(text: str) -> tuple:
    return _letter(text) == "#", _key(text), text


class PretendMusic(Service):
    name, permission = "music", "music"

    def __init__(self, songs, playlists, clock, rng):
        super().__init__()
        self.songs = sorted(songs, key=lambda s: _order(s.text))
        self._by_file = {s.file: s for s in self.songs}
        self._playlists: dict[str, list[str]] = playlists
        self._clock, self._rng = clock, rng
        self._changing = threading.Condition(threading.RLock())
        self._queue: list[Song] = []
        self._at = 0
        self._ended = False
        self._playing_since: float | None = None    # None: paused
        self._before = 0.0                          # seconds of this song played before that
        self._closed = False
        self._thread: threading.Thread | None = None
        self.calls = {"list": Call(self._list), "letters": Call(self._letters), "play": Call(self._play),
                      "toggle": Call(self._toggle), "next": Call(self._next), "previous": Call(self._previous)}

    # -- lists -----------------------------------------------------------------------------
    def _artists(self) -> list[str]:
        names = sorted({s.artist for s in self.songs if s.artist}, key=_order)
        return names + [""] * any(not s.artist for s in self.songs)

    def _songs_of(self, args: dict) -> list[Song]:
        what = arg(args, "what", str)
        if what == "songs":
            return self.songs
        if what == "artist":
            artist = arg(args, "id", str)
            return [s for s in self.songs if s.artist == artist]
        if what == "playlist":
            name = arg(args, "id", str)
            if name not in self._playlists:
                raise ServiceError("That playlist is gone")
            return [self._by_file[f] for f in self._playlists[name] if f in self._by_file]
        raise ServiceError("shuffy cannot do that")

    def _entries(self, args: dict) -> list[tuple[str, str]]:
        what = arg(args, "what", str)
        if what == "artists":
            return [(a, a or UNKNOWN_ARTIST) for a in self._artists()]
        if what == "playlists":
            return [(p, p) for p in sorted(self._playlists, key=_order)]
        return [(s.file, s.text) for s in self._songs_of(args)]

    def _list(self, args: dict) -> dict:
        first = arg(args, "first", int, 0)
        if first < 0:
            raise ServiceError("shuffy cannot do that")
        entries = self._entries(args)
        return {"total": len(entries), "items": [{"id": i, "text": t[:200]} for i, t in entries[first:first + PAGE]]}

    def _letters(self, args: dict) -> list[dict]:
        if arg(args, "what", str) not in ("songs", "artists"):
            raise ServiceError("shuffy cannot do that")
        out: list[dict] = []
        for at, (entry, text) in enumerate(self._entries(args)):
            letter = _letter(text) if entry else "#"        # songs without an artist come last
            if not out or out[-1]["letter"] != letter:
                out.append({"letter": letter, "count": 0, "first": at})
            out[-1]["count"] += 1
        return out

    # -- playing ---------------------------------------------------------------------------
    def _go_to(self, at: int):
        self._before = 0.0
        self._ended = at >= len(self._queue)
        self._at = min(at, len(self._queue) - 1)
        self._playing_since = None if self._ended else self._clock()

    def _elapsed(self) -> float:
        return self._before + (self._clock() - self._playing_since if self._playing_since is not None else 0.0)

    def _catch_up(self):
        """Go on to the song that would be playing by now."""
        while self._playing_since is not None and (length := self._queue[self._at].duration) and self._elapsed() >= length:
            over = self._elapsed() - length
            self._go_to(self._at + 1)
            if not self._ended:
                self._playing_since -= over

    def _change(self, what: Callable[[], None], songs: list[Song] | None = None):
        """`songs`: put these in place of what was there."""
        with self._changing:
            if songs:
                self._queue, self._at, self._playing_since = songs, 0, None
            if not self._queue:
                return
            self._catch_up()
            what()
            self._changing.notify()
            if self._thread is None:
                self._thread = threading.Thread(target=self._follow, daemon=True)
                self._thread.start()
        self.changed()

    def _follow(self):
        """Tells when a song has ended by itself."""
        while True:
            with self._changing:
                before = self._at, self._ended
                length = self._queue[self._at].duration
                left = length - self._elapsed() if length and self._playing_since is not None else None
                self._changing.wait(None if left is None else max(0.01, left))
                if self._closed:
                    return
                self._catch_up()
                moved = (self._at, self._ended) != before
            if moved and left is not None:
                self.changed()

    def _play(self, args: dict):
        songs = list(self._songs_of(args))
        at = arg(args, "at", int, 0)
        if not self.songs:
            raise ServiceError("No music yet\nCopy songs to the music folder.")
        if not songs:
            raise ServiceError("This playlist is empty" if args["what"] == "playlist" else "No songs here")
        if not 0 <= at < len(songs):
            raise ServiceError("That song is gone")
        wanted = arg(args, "song", str, None)
        if wanted is not None and songs[at].file != wanted:     # the library has changed since the list was shown
            at = next((i for i, s in enumerate(songs) if s.file == wanted), None)
            if at is None:
                raise ServiceError("That song is gone")
        if arg(args, "shuffle", bool, False):
            self._rng.shuffle(songs)
        self._change(lambda: self._go_to(at), songs)

    def _toggle(self, args: dict):
        def toggle():
            if self._ended:
                self._go_to(0)
            elif self._playing_since is None:
                self._playing_since = self._clock()
            else:
                self._before, self._playing_since = self._elapsed(), None
        self._change(toggle)

    def _next(self, args: dict):
        self._change(lambda: None if self._ended else self._go_to(self._at + 1))

    def _previous(self, args: dict):
        self._change(lambda: self._go_to(self._at if self._ended else max(0, self._at - 1)))

    def state(self) -> dict:
        with self._changing:
            self._catch_up()
            song = self._queue[self._at] if self._queue else Song("", "", "", None)
            return {"loaded": bool(self._queue), "playing": self._playing_since is not None, "ended": self._ended,
                    "title": song.text, "artist": song.artist, "elapsed": round(self._elapsed(), 1), "duration": song.duration}

    def close(self):
        with self._changing:
            self._closed = True
            if self._playing_since is not None:
                self._before, self._playing_since = self._elapsed(), None
            self._changing.notify()


class PretendVolume(Service):
    name, permission = "volume", "music"

    def __init__(self):
        super().__init__()
        self._percent = {"wired": 30, "bluetooth": 20}
        self._output = "wired"
        self.calls = {"change": Call(self._change)}

    def _change(self, args: dict):
        steps = arg(args, "steps", int)
        self._percent[self._output] = max(0, min(100, self._percent[self._output] + steps * VOLUME_STEP))
        self.changed()

    def use(self, output: str):
        self._output = output
        self.changed()

    def state(self) -> dict:
        output = self._output
        return {"percent": self._percent[output], "output": output}


class PretendWifi(Service):
    name, permission = "wifi", "wifi"
    #            name: (strength, secure, supported)
    NETWORKS = {"Home": (4, True, True), "Cafe": (3, False, True), "School": (2, True, False), "Far Away": (1, True, True)}
    PASSWORD = "shuffy123"

    def __init__(self, wait):
        super().__init__()
        self._wait = wait
        self._on = True
        self._name: str | None = None
        self._known: list[str] = []         # the last one joined comes last
        self.calls = {"scan": Call(self._scan), "join": Call(self._join), "forget": Call(self._forget, own=True),
                      "power": Call(self._power, own=True)}

    def _scan(self, args: dict) -> list[dict]:
        if self._on:
            self._wait(SEARCH_S)
        else:
            raise ServiceError("Wi-Fi is off")
        return [{"id": n, "name": n, "strength": strength, "secure": secure, "known": n in self._known,
                 "connected": n == self._name, "supported": supported}
                for n, (strength, secure, supported) in self.NETWORKS.items()]

    def _join(self, args: dict):
        name, password = arg(args, "id", str), arg(args, "password", str, None)
        if not self._on:
            raise ServiceError("Wi-Fi is off")
        _, secure, supported = self.NETWORKS.get(name, (0, False, False))
        if not supported:
            raise ServiceError("shuffy cannot join this kind of network")
        if secure and password is None and name not in self._known:
            raise ServiceError("It needs a password")
        self._wait(CONNECT_S)
        if name == "Far Away":
            raise ServiceError("No answer")
        if secure and password is not None and password != self.PASSWORD:
            raise ServiceError("Wrong password")
        self._known = [n for n in self._known if n != name] + [name]
        self._name = name
        self.changed()

    def _forget(self, args: dict):
        name = arg(args, "id", str)
        self._known = [n for n in self._known if n != name]
        if self._name == name:
            self._name = None
        self.changed()

    def _power(self, args: dict):
        self._on = arg(args, "on", bool)
        self._name = self._known[-1] if self._on and self._known else None
        self.changed()

    def state(self) -> dict:
        name = self._name
        return {"on": self._on, "name": name, "address": "192.168.1.23" if name else None}


class PretendBluetooth(Service):
    name = "bluetooth"
    DEVICES = {"01": "Pocket Buds", "02": "Big Cans", "03": "Lost Buds"}

    def __init__(self, wait, volume: PretendVolume):
        super().__init__()
        self._wait, self._volume = wait, volume
        self._known: list[str] = []
        self._connected: str | None = None
        self.calls = {"known": Call(lambda args: self._describe(self._known), own=True, quick=True), "search": Call(self._search, own=True),
                      "connect": Call(self._connect, own=True), "disconnect": Call(self._disconnect, own=True),
                      "forget": Call(self._forget, own=True)}

    def _describe(self, ids) -> list[dict]:
        return [{"id": i, "name": self.DEVICES[i], "known": i in self._known, "connected": i == self._connected}
                for i in sorted(ids, key=self.DEVICES.get)]

    def _search(self, args: dict) -> list[dict]:
        self._wait(SEARCH_S)
        return self._describe(self.DEVICES)

    def _connect(self, args: dict):
        device = arg(args, "id", str)
        self._wait(CONNECT_S)
        if device not in self.DEVICES or self.DEVICES[device] == "Lost Buds":
            raise ServiceError("No answer")
        if device not in self._known:
            self._known.append(device)
        self._use(device)

    def _use(self, device: str | None):
        self._connected = device
        self._volume.use("bluetooth" if device else "wired")
        self.changed()

    def _disconnect(self, args: dict):
        self._use(None)

    def _forget(self, args: dict):
        device = arg(args, "id", str)
        self._known = [d for d in self._known if d != device]
        self._use(None if self._connected == device else self._connected)

    def state(self) -> dict:
        return {"name": self.DEVICES.get(self._connected)}


class PretendSystem(Service):
    name = "system"

    def __init__(self, settings: Settings, apps: list[Manifest], wait):
        super().__init__()
        self._settings, self._wait = settings, wait
        self._apps = apps       # the simulator changes this list when apps are installed or removed
        self.calls = {"apps": Call(lambda args: [{"id": i, "name": n} for i, n in self._names.items()], own=True),
                      "start_app": Call(self._start_app, own=True), "rename": Call(self._rename, own=True),
                      "about": Call(self._about, own=True), "check_update": Call(self._check_update, own=True)}

    @property
    def _names(self) -> dict[str, str]:
        return {a.id: a.name for a in sorted(self._apps, key=lambda a: a.name.casefold()) if a.id != "shuffy.settings"}

    def _start_app(self, args: dict):
        app_id = arg(args, "id", str, None)
        if app_id is not None and app_id not in self._names:
            raise ServiceError("That app is gone")
        self._settings.start_app = app_id
        self.changed()

    def _rename(self, args: dict):
        name = arg(args, "name", str).strip()
        if not 1 <= len(name) <= NAME_LENGTH or not name.isprintable():
            raise ServiceError(f"A name has 1 to {NAME_LENGTH} characters")
        self._settings.device_name = name
        self.changed()

    def _about(self, args: dict) -> dict:
        try:
            version = importlib.metadata.version("shuffy")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
        return {"version": version, "system": "Simulator", "storage": "12 GB free"}

    def _check_update(self, args: dict) -> str:
        self._wait(CONNECT_S)
        return "This is a simulator. There is nothing to update."

    def state(self) -> dict:
        start = self._settings.start_app
        return {"name": self._settings.device_name, "host": host_name(self._settings.device_name), "start_app": start,
                "start_name": self._names.get(start, "Menu")}


def pretend_services(settings: Settings, apps: list[Manifest], *, clock: Callable[[], float] = time.monotonic,
                     wait: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
                     songs: list[Song] | None = None, playlists: dict[str, list[str]] | None = None) -> list[Service]:
    if songs is None:
        songs, playlists = _library()
    volume = PretendVolume()
    return [PretendMusic(songs, playlists or {}, clock, rng or random.Random()), volume, PretendWifi(wait),
            PretendBluetooth(wait, volume), PretendSystem(settings, apps, wait)]
