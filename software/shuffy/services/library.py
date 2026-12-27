"""The songs shuffy knows, in the order the screens show them. For the real music and the pretend one."""

import unicodedata
from pathlib import PurePosixPath
from typing import NamedTuple

from ..core.services import ServiceError, arg

PAGE = 50               # entries in one answer
UNKNOWN_ARTIST = "Unknown artist"


class Song(NamedTuple):
    file: str
    title: str
    artist: str
    duration: float | None      # seconds

    @property
    def text(self) -> str:
        return self.title or PurePosixPath(self.file).stem


def _key(text: str) -> str:
    """For sorting: capitals and accents do not matter."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _letter(text: str) -> str:
    first = _key(text)[:1].upper()
    return first if "A" <= first <= "Z" else "#"


def _order(text: str) -> tuple:
    return _letter(text) == "#", _key(text), text


class Library:
    def __init__(self, songs: list[Song], playlists: dict[str, list[str]]):
        """playlists: name -> files. Files that are not among the songs are left out."""
        self.songs = sorted(songs, key=lambda s: _order(s.text))
        self.playlists = playlists
        self._by_file = {s.file: s for s in self.songs}
        self._by_artist: dict[str, list[Song]] = {}
        for song in self.songs:
            self._by_artist.setdefault(song.artist, []).append(song)
        self._artists = sorted((a for a in self._by_artist if a), key=_order) + [""] * ("" in self._by_artist)

    def get(self, file: str) -> Song | None:
        return self._by_file.get(file)

    def songs_of(self, args: dict) -> list[Song]:
        what = arg(args, "what", str)
        if what == "songs":
            return self.songs
        if what == "artist":
            return self._by_artist.get(arg(args, "id", str), [])
        if what == "playlist":
            name = arg(args, "id", str)
            if name not in self.playlists:
                raise ServiceError("That playlist is gone")
            return [self._by_file[f] for f in self.playlists[name] if f in self._by_file]
        raise ServiceError("shuffy cannot do that")

    def _entries(self, args: dict) -> list[tuple[str, str]]:
        what = arg(args, "what", str)
        if what == "artists":
            return [(a, a or UNKNOWN_ARTIST) for a in self._artists]
        if what == "playlists":
            return [(p, p) for p in sorted(self.playlists, key=_order)]
        return [(s.file, s.text) for s in self.songs_of(args)]

    def page(self, args: dict) -> dict:
        first = arg(args, "first", int, 0)
        if first < 0:
            raise ServiceError("shuffy cannot do that")
        entries = self._entries(args)
        return {"total": len(entries), "items": [{"id": i, "text": t[:200]} for i, t in entries[first:first + PAGE]]}

    def letters(self, args: dict) -> list[dict]:
        if arg(args, "what", str) not in ("songs", "artists"):
            raise ServiceError("shuffy cannot do that")
        out: list[dict] = []
        for at, (entry, text) in enumerate(self._entries(args)):
            letter = _letter(text) if entry else "#"        # songs without an artist come last
            if not out or out[-1]["letter"] != letter:
                out.append({"letter": letter, "count": 0, "first": at})
            out[-1]["count"] += 1
        return out

    def chosen(self, args: dict) -> tuple[list[Song], int]:
        """The songs to play, and the one to begin with."""
        songs = list(self.songs_of(args))
        at = arg(args, "at", int, 0)
        if not self.songs:
            raise ServiceError("No music yet\nCopy songs to the music folder.")
        if not songs:
            raise ServiceError("This playlist is empty" if args["what"] == "playlist" else "No songs here")
        wanted = arg(args, "song", str, None)
        if at < 0 or (at >= len(songs) and wanted is None):
            raise ServiceError("That song is gone")
        if wanted is not None and (at >= len(songs) or songs[at].file != wanted):     # the library has changed since the list was shown
            at = next((i for i, s in enumerate(songs) if s.file == wanted), None)
            if at is None:
                raise ServiceError("That song is gone")
        return songs, at
