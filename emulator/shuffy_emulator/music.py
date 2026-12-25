"""The songs on the card: made-up silent ones on a new card, and whatever one puts there."""

import os
import struct
from pathlib import Path
from typing import NamedTuple

ENDINGS = {".mp3", ".flac", ".wav", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma", ".aif", ".aiff"}


class Song(NamedTuple):
    file: str
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    seconds: float | None = None


SONGS = [
    Song("demo/first light.wav", "First Light", "Sample Band", "Demo", 184),
    Song("demo/a very long title.wav", "A Very Long Title That Does Not Fit On One Line", "Sample Band", "Demo", 241),
    Song("demo/night bus.wav", "Night Bus", "The Placeholders", "Demo", 203),
    Song("demo/über.wav", "Über", "The Placeholders", "Demo", 95),
    Song("demo/untitled.wav", seconds=12),
    *[Song(f"{artist}/{title}.wav", title, artist, "Demo", 20 + (7 * i + 5 * k) % 40)
      for i, artist in enumerate(("Ada Bright", "Blue Harbour", "Cedar Lane", "Émile Noir", "Fable & Sons", "Ivy Moon"))
      for k, title in enumerate(("Amber Rain", "Hidden Garden", "Paper Fire", "Silver Tide"))],
]
RATE = 1000     # samples a second, of one byte. Nobody hears them


def _wav(song: Song) -> bytes:
    def part(name: bytes, content: bytes) -> bytes:
        return name + struct.pack("<I", len(content)) + content + b"\0" * (len(content) % 2)
    tags = b"".join(part(name, text.encode() + b"\0") for name, text in ((b"INAM", song.title), (b"IART", song.artist), (b"IPRD", song.album)) if text)
    content = b"WAVE" + part(b"fmt ", struct.pack("<HHIIHH", 1, 1, RATE, RATE, 1, 8))
    content += part(b"LIST", b"INFO" + tags) if tags else b""
    return part(b"RIFF", content + part(b"data", b"\x80" * int(RATE * song.seconds)))


def fill(folder: Path):
    """Give a new card some songs and a playlist. A card that has a music folder is left alone."""
    if folder.exists():
        return
    for song in SONGS:
        file = folder / song.file
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_wav(song))
    (folder / "playlists").mkdir()
    (folder / "playlists" / "Evening.m3u").write_text(
        "#EXTM3U\n" + "".join(s.file + "\n" for s in SONGS[:3]) + "gone/not here.wav\n", encoding="utf-8")


def folders(top: Path) -> tuple:
    """Changes when a file was added, removed or renamed. Costs a look at every folder, not at every file."""
    return tuple((place, os.stat(place).st_mtime_ns) for place, _, _ in os.walk(top) if os.path.isdir(place))


class Library:
    def __init__(self, top: Path):
        self.top = top
        self._known: dict[str, tuple[tuple, Song]] = {}

    def scan(self) -> dict[str, Song]:
        """All songs by file name, sorted. Files that did not change are not read again."""
        found = {}
        for place, inside, files in os.walk(self.top):
            inside[:] = [d for d in inside if not d.startswith(".")]
            for name in files:
                path = Path(place, name)
                if path.suffix.lower() in ENDINGS and not name.startswith("."):
                    try:
                        about = path.stat()
                    except OSError:
                        continue
                    file, stamp = path.relative_to(self.top).as_posix(), (about.st_mtime_ns, about.st_size)
                    known = self._known.get(file)
                    found[file] = known if known and known[0] == stamp else (stamp, _look(path, file))
        self._known = dict(sorted(found.items()))
        return {file: song for file, (_, song) in self._known.items()}


def _look(path: Path, file: str) -> Song:
    from tinytag import TinyTag
    try:
        tag = TinyTag.get(path)
        return Song(file, *(" ".join(t.split()) or None if t else None for t in (tag.title, tag.artist, tag.album)), tag.duration)
    except Exception:               # a damaged file is a song without a name
        return Song(file)
