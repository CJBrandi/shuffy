"""Music, played by MPD (etc/mpd-os.conf). Same calls and states as PretendMusic.

A thread connects to MPD at the first use, starts it if needed, and from then on waits for its
news. If MPD goes away, that thread brings it back. Meanwhile every call gives a sentence.

shuffy mixes the order itself, so "previous" is the song that was really played before.
"""

import logging
import random
import subprocess
import threading
import time
from collections.abc import Callable

from ..core.services import Call, Service, ServiceError, arg
from ..mpd import MPDClient, MPDError
from .library import Library, Song
from .volume import QUIET_S, VolumeService

log = logging.getLogger("shuffy")

NOT_THERE = "Music is not\navailable"
NO_SOUND = {"wired": "No sound: the jack does not answer", "bluetooth": "Another app is using the headphones"}
FIRST_LOOK_S = 15.0     # so long a first call waits for MPD to start and to list the songs
LATE = "Music is starting.\nTry again in a moment"
TROUBLE = (OSError, MPDError, ValueError, subprocess.SubprocessError)


def start_mpd():
    subprocess.run(["systemctl", "start", "mpd"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=20)


def _song(tags: dict[str, str]) -> Song:
    try:
        duration = float(tags.get("duration") or tags["Time"]) or None
    except (KeyError, ValueError):
        duration = None
    return Song(tags["file"], tags.get("Title", ""), tags.get("Artist", ""), duration)


class MusicService(Service):
    name, permission = "music", "music"

    def __init__(self, volume: VolumeService, start: Callable[[], None] = start_mpd, connect=MPDClient,
                 clock=time.monotonic, wait=time.sleep, rng: random.Random | None = None, again_s: float = 2.0):
        super().__init__()
        self._volume, self._start, self._connect = volume, start, connect
        self._clock, self._wait, self._rng, self._again_s = clock, wait, rng or random.Random(), again_s
        self._lock = threading.RLock()          # for the connection that gives commands
        self._begin = threading.Lock()
        self._thread: threading.Thread | None = None
        self._looked = threading.Event()        # it is known whether MPD is there
        self._closed = threading.Event()
        self._met = False                       # MPD, at least once since shuffy started
        self._mpd: MPDClient | None = None
        self._news: MPDClient | None = None
        self._library = Library([], {})
        self._song: Song | None = None          # the last one that played, also after the end
        self._quiet_at = 0.0                    # when nothing of the last song is in the mixer any more
        self._count = self._at = 0              # songs in the queue, and which one it is
        self._seen: tuple[dict, float] | None = None    # state and when it was looked at. None: MPD is not there
        self.calls = {"list": Call(self._list), "letters": Call(self._letters), "play": Call(self._play),
                      "toggle": Call(self._toggle), "next": Call(self._next), "previous": Call(self._previous)}

    # -- the connection -----------------------------------------------------------------------
    def begin(self):
        """If shuffy crashed in the middle of a song, MPD plays on, and nobody can turn it down. So: silence."""
        threading.Thread(target=self._hush, daemon=True).start()

    def _hush(self):
        with self._begin:
            if self._thread is None and not self._closed.is_set():
                try:
                    mpd = self._connect(timeout=1.0)
                    if mpd.status().get("state") == "play":
                        mpd.command("pause 1")
                    mpd.close()
                except TROUBLE:
                    pass        # it does not run, as it should be

    def _ready(self):
        with self._begin:
            if self._thread is None and not self._closed.is_set():
                self._thread = threading.Thread(target=self._follow, daemon=True)
                self._thread.start()
        if not self._looked.wait(FIRST_LOOK_S):
            raise ServiceError(LATE)

    def _follow(self):
        delay, told = self._again_s, False
        while not self._closed.is_set():
            try:
                self._start()
                news = self._news = self._connect()     # before the first look, so that no change is missed
                self._arrive(self._connect())
                self._looked.set()
                self.changed()
                delay, told = self._again_s, False
                while not self._closed.is_set():
                    what = news.wait_for_change("player", "playlist", "output", "database", "stored_playlist")
                    with self._lock:
                        if self._mpd is None:
                            raise MPDError("the other connection is gone")
                        if "database" in what:
                            self._read_library()
                        self._look()
                    self.changed()
            except Exception as exc:        # this thread must never end: without it there is no music any more
                self._leave()
                if self._closed.is_set():
                    return
                self._looked.set()
                if not told:
                    log.warning("MPD is not there: %s", type(exc).__name__)
                    told = True
                    self.changed()
                self._closed.wait(delay)
                delay = min(30.0, delay * 2)

    def _arrive(self, mpd: MPDClient):
        with self._lock:
            self._mpd = mpd
            self._song = None
            output = self._volume.state()["output"]
            if mpd.status().get("state") == "play":     # the connection was gone, or shuffy was started again
                try:
                    if not self._met or {n for n, (_, on) in mpd.outputs().items() if on} - {output}:
                        raise ServiceError("it plays in the wrong place, or from before a crash")
                    self._prepare()
                except ServiceError:
                    mpd.command("pause 1")      # nobody knows how loud it is, or who hears it
            mpd.output(output)      # MPD remembers the last one, which may be gone
            self._met = True
            self._read_library()
            self._look()
            mpd.command("update")       # songs that were copied while MPD was not running

    def _leave(self):
        with self._lock:
            self._seen = None
            for connection in (self._mpd, self._news):
                if connection is not None:
                    connection.close()
            self._mpd = self._news = None

    def _read_library(self):
        self._library = Library([_song(tags) for tags in self._mpd.library()], self._mpd.playlists())

    def _with_mpd(self, do: Callable[[MPDClient], object]):
        """Carry out do(mpd). Trouble with the connection becomes a sentence."""
        self._ready()
        with self._lock:
            if self._mpd is None:
                raise ServiceError(NOT_THERE)
            try:
                return do(self._mpd)
            except TROUBLE as exc:
                log.warning("MPD: %s", type(exc).__name__)
                self._leave()           # the thread notices, and connects again
                raise ServiceError(NOT_THERE) from None

    def _change(self, do: Callable[[MPDClient], object]):
        def work(mpd):
            try:
                do(mpd)
            finally:
                self._look()
        try:
            self._with_mpd(work)
        finally:
            self.changed()

    # -- what is playing ----------------------------------------------------------------------
    def _look(self) -> dict[str, str]:
        """Ask MPD. Whoever calls this has the lock."""
        status = self._mpd.status()
        self._count, playing = int(status.get("playlistlength", 0)), status.get("state") == "play"
        stopped = status.get("state") == "stop"
        if not self._count:
            self._song = None
        elif not stopped:
            self._at = int(status.get("song", 0))
            tags = self._mpd.current()
            if "file" in tags:
                self._song = self._library.get(tags["file"]) or _song(tags)
        song = self._song or Song("", "", "", None)
        self._seen = ({"loaded": self._song is not None, "playing": playing, "ended": self._song is not None and stopped,
                       "title": song.text, "artist": song.artist, "elapsed": 0.0 if stopped else float(status.get("elapsed", 0)),
                       "duration": song.duration}, self._clock())
        return status

    def state(self) -> dict:
        self._ready()
        if self._seen is None:
            raise ServiceError(NOT_THERE)
        state, when = self._seen
        elapsed = state["elapsed"] + (self._clock() - when if state["playing"] else 0.0)
        return {**state, "elapsed": round(min(elapsed, state["duration"] or elapsed), 1)}

    # -- calls --------------------------------------------------------------------------------
    def _list(self, args: dict) -> dict:
        self._ready()
        if args.get("what") in ("playlists", "playlist") and not args.get("first"):
            def look(mpd):          # MPD does not tell when somebody copies one
                self._library.playlists = mpd.playlists()
            self._with_mpd(look)
        elif self._seen is None:
            raise ServiceError(NOT_THERE)
        return self._library.page(args)

    def _letters(self, args: dict) -> list[dict]:
        self._ready()
        if self._seen is None:
            raise ServiceError(NOT_THERE)
        return self._library.letters(args)

    def _play(self, args: dict):
        shuffle = arg(args, "shuffle", bool, False)

        def play(mpd: MPDClient):
            if not self._library.songs and "updating_db" in mpd.status():
                raise ServiceError("Still looking for\nmusic. Try again in\na moment")
            songs, at = self._library.chosen(args)
            if shuffle:
                self._rng.shuffle(songs)
            self._prepare()
            missing = mpd.load([s.file for s in songs])
            left = len(songs) - sum(s.file in missing for s in songs)
            if not left or (songs[at].file in missing and not shuffle):
                mpd.command("clear")
                raise ServiceError("That song is gone")
            self._go(mpd, min(left - 1, at - sum(s.file in missing for s in songs[:at])))
        self._change(play)

    def _prepare(self):
        self._volume.prepare(self._volume.state()["output"])

    def _go(self, mpd: MPDClient, at: int):
        self._sound(mpd, f"play {at}")

    def _sound(self, mpd: MPDClient, command: str):
        """Play, and see that it really does: MPD answers before it has opened the output."""
        if self._volume.state()["output"] == "bluetooth":
            self._volume.end_other_sounds()     # a sound of an app may hold the headphones
            try:
                self._try(mpd, command)
                return
            except ServiceError:
                self._volume.end_other_sounds()     # they were not free yet: once more
        self._try(mpd, command)

    def _silence(self, mpd: MPDClient, command: str):
        """Pause or stop. What is in the mixer already still sounds for a moment."""
        mpd.command(command)
        self._quiet_at = self._clock() + QUIET_S

    def _try(self, mpd: MPDClient, command: str):
        if self._volume.state()["output"] == "wired":
            # else the end of one song and the beginning of the next add up in the mixer, above the limit
            if mpd.status().get("state") == "play":
                self._silence(mpd, "pause 1")
            if (rest := self._quiet_at - self._clock()) > 0:
                self._wait(rest)
        mpd.command("clearerror")
        mpd.command(command)
        for _ in range(10):
            status = mpd.status()
            if status.get("state") != "play" and "error" in status:
                mpd.command("clearerror")
                output = self._volume.state()["output"]
                raise ServiceError(NO_SOUND[output] if status["state"] == "pause" else "This song cannot be played")
            if float(status.get("elapsed", 0)) > 0:
                return
            self._wait(0.1)

    def _step(self, to: Callable[[MPDClient, dict], None]):
        def step(mpd):
            status = self._look()
            if self._song is not None:
                to(mpd, status)
        self._change(step)

    def _toggle(self, args: dict):
        def toggle(mpd, status):
            if status["state"] == "play":
                self._silence(mpd, "pause 1")
                return
            self._prepare()
            if status["state"] == "stop":
                self._go(mpd, 0)
            else:
                self._sound(mpd, "pause 0")
        self._step(toggle)

    def _next(self, args: dict):
        def step(mpd, status):
            if status["state"] == "stop":
                return
            if self._at + 1 >= self._count:
                self._silence(mpd, "stop")
                return
            self._prepare()
            self._go(mpd, self._at + 1)
        self._step(step)

    def _previous(self, args: dict):
        def step(mpd, status):
            self._prepare()
            self._go(mpd, self._count - 1 if status["state"] == "stop" else max(0, self._at - 1))
        self._step(step)

    # -- for the headphones, and the end ------------------------------------------------------------
    def switch(self, output: str, headphones: str | None = None, go_on: bool = True):
        """The sound moves to this output. It is silent until the volume there is set.
        While MPD is not there, only the volume moves: MPD gets the output when it comes."""
        with self._lock:
            if self._mpd is None:
                self._volume.use(output, headphones)
                return

        def move(mpd):
            playing = mpd.status().get("state") == "play"
            if playing:
                self._silence(mpd, "pause 1")
            other = self._volume.state()["output"] == output == "bluetooth"     # from one pair to another
            self._volume.use(output, headphones)
            mpd.output(output, again=other)
            if playing and go_on:
                self._sound(mpd, "pause 0")
        try:
            self._change(move)
        except ServiceError:
            if self._mpd is not None or self._volume.state()["output"] == output:
                raise
            self._volume.use(output, headphones)        # MPD died just now

    def close(self):
        """shuffy goes off: silence first. With a connection of its own, because the others may be busy."""
        self._closed.set()
        if self._thread is None:
            return
        try:
            last = self._connect(timeout=1.0)
            last.command("pause 1")
            last.close()
        except TROUBLE:
            pass
        news = self._news
        if news is not None:
            news.close()
