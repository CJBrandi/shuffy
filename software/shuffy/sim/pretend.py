"""Pretend music, sounds, radios and device for the simulator. Nothing here makes a sound or sends anything.

The real services have the same calls and states, so the apps cannot tell the difference.
"""

import os
import random
import subprocess
import threading
import time
from collections.abc import Callable

from ..core.services import Call, Service, ServiceError, arg
from ..core.settings import Settings
from ..manifest import Manifest
from ..services.library import Library, Song
from ..services.sound import SoundService
from ..services.system import SystemService

SEARCH_S, CONNECT_S = 2.0, 1.5
VOLUME_STEP = 2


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


class PretendMusic(Service):
    name, permission = "music", "music"

    def __init__(self, songs, playlists, clock, rng):
        super().__init__()
        self.library = Library(songs, playlists)
        self._clock, self._rng = clock, rng
        self._changing = threading.Condition(threading.RLock())
        self._queue: list[Song] = []
        self._at = 0
        self._ended = False
        self._playing_since: float | None = None    # None: paused
        self._before = 0.0                          # seconds of this song played before that
        self._closed = False
        self._thread: threading.Thread | None = None
        self.calls = {"list": Call(self.library.page), "letters": Call(self.library.letters), "play": Call(self._play),
                      "toggle": Call(self._toggle), "next": Call(self._next), "previous": Call(self._previous)}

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
        songs, at = self.library.chosen(args)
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
        self.moved = lambda: None       # as in services/volume.py
        self.calls = {"change": Call(self._change)}

    def prepare(self, output: str):
        pass

    def _change(self, args: dict):
        steps = arg(args, "steps", int)
        self._percent[self._output] = max(0, min(100, self._percent[self._output] + steps * VOLUME_STEP))
        self.changed()

    def use(self, output: str):
        self.moved()
        self._output = output
        self.moved()
        self.changed()

    def state(self) -> dict:
        output = self._output
        return {"percent": self._percent[output], "output": output}


class PretendSound(SoundService):
    """Checks and answers like the real one; what an app sends is thrown away."""

    def __init__(self, volume: PretendVolume):
        super().__init__(volume, popen=self._nothing)

    def _nothing(self, args, stdin, **more):
        fd = os.dup(stdin)

        class Player:
            def __init__(player):
                player.thread = threading.Thread(target=lambda: _empty(fd), daemon=True)
                player.thread.start()

            def poll(player):
                return None if player.thread.is_alive() else 0

            def wait(player, timeout=None):
                if timeout is not None:
                    raise subprocess.TimeoutExpired("aplay", timeout)

            def kill(player):
                pass        # it ends when the app closes its side
        return Player()


def _empty(fd: int):
    with open(fd, "rb", buffering=0) as pipe:
        while pipe.read(65536):
            pass


class PretendWifi(Service):
    name, permission = "wifi", "wifi"
    #            name: (strength, secure, supported)
    NETWORKS = {"Home": (4, True, True), "Cafe": (3, False, True), "School": (2, True, False), "Far Away": (1, True, True)}
    HIDDEN = {"secretlab": (4, True, True), "quietcafe": (4, False, True)}
    COUNTRIES = {"AU": "Australia", "CA": "Canada", "FR": "France", "DE": "Germany", "JP": "Japan", "GB": "United Kingdom", "US": "United States"}
    PASSWORD = "shuffy123"

    def __init__(self, wait, country: str | None = "DE"):
        """`country` None: as on a new card, where Wi-Fi is off until it is set."""
        super().__init__()
        self._wait, self._country = wait, country
        self._on = country is not None
        self._name: str | None = None
        self._known: list[str] = []         # the last one joined comes last
        self.calls = {"scan": Call(self._scan), "join": Call(self._join), "forget": Call(self._forget, own=True),
                      "power": Call(self._power, own=True), "countries": Call(self._countries, own=True),
                      "set_country": Call(self._set_country, own=True)}

    def _countries(self, args: dict) -> list[dict]:
        return [{"id": i, "name": n} for i, n in self.COUNTRIES.items()]

    def _set_country(self, args: dict):
        code = arg(args, "id", str)
        if code not in self.COUNTRIES:
            raise ServiceError("There is no such country")
        self._country, self._on = code, True
        self.changed()

    def _scan(self, args: dict) -> list[dict]:
        if self._on:
            self._wait(SEARCH_S)
        else:
            raise ServiceError("Wi-Fi is off")
        return [{"id": n, "name": n, "strength": strength, "secure": secure, "known": n in self._known,
                 "connected": n == self._name, "supported": supported}
                for n, (strength, secure, supported) in {
                    **self.NETWORKS, **{n: v for n, v in self.HIDDEN.items() if n in self._known}}.items()]

    def _join(self, args: dict):
        name, password, hidden = arg(args, "id", str), arg(args, "password", str, None), arg(args, "hidden", bool, False)
        if not self._on:
            raise ServiceError("Wi-Fi is off")
        there = {**self.NETWORKS, **self.HIDDEN} if hidden or name in self._known else self.NETWORKS
        if hidden and (name not in there or (name in self.HIDDEN and name not in self._known and there[name][1] != (password is not None))):
            self._wait(CONNECT_S)
            raise ServiceError("No answer")
        _, secure, supported = there.get(name, (0, False, False))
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
        return {"on": self._on, "name": name, "address": "192.168.1.23" if name else None, "country": self._country}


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
        address = arg(args, "id", str, None)
        if address is None or address == self._connected:
            self._use(None)

    def _forget(self, args: dict):
        device = arg(args, "id", str)
        self._known = [d for d in self._known if d != device]
        self._use(None if self._connected == device else self._connected)

    def state(self) -> dict:
        return {"name": self.DEVICES.get(self._connected)}


class PretendSystem(SystemService):
    """The real one, but it does not touch the computer it runs on."""

    def __init__(self, settings: Settings, apps: Callable[[], list[Manifest]], wait):
        super().__init__(settings, apps)
        self._wait = wait

    def _name_in_network(self, host: str):
        pass

    def _about(self, args: dict) -> dict:
        return {**super()._about(args), "system": "Simulator", "storage": "12 GB free"}

    def _check_update(self, args: dict) -> str:
        self._wait(CONNECT_S)
        return "This is a simulator. There is nothing to update."


def pretend_services(settings: Settings, apps: Callable[[], list[Manifest]], *, clock: Callable[[], float] = time.monotonic,
                     wait: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
                     songs: list[Song] | None = None, playlists: dict[str, list[str]] | None = None) -> list[Service]:
    if songs is None:
        songs, playlists = _library()
    volume = PretendVolume()
    return [PretendMusic(songs, playlists or {}, clock, rng or random.Random()), volume, PretendSound(volume), PretendWifi(wait),
            PretendBluetooth(wait, volume), PretendSystem(settings, apps, wait)]
