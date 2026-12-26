"""Making songs, and measuring what comes out of the pretend sound card."""

import math
import struct
import subprocess
import wave
from array import array
from pathlib import Path

RATE = 48000


def tone(path: Path, seconds: float, hertz=1000, level=1.0):
    """A sine, by default as loud as a file can be."""
    path.parent.mkdir(parents=True, exist_ok=True)
    one = b"".join(struct.pack("<hh", *[round(32767 * level * math.sin(2 * math.pi * hertz * i / RATE))] * 2) for i in range(RATE))
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2), f.setsampwidth(2), f.setframerate(RATE)
        f.writeframes((one * math.ceil(seconds))[:round(seconds * RATE) * 4])


def loudest(seconds=0.5) -> float | None:
    """In dB below full. None is complete silence."""
    done = subprocess.run(["arecord", "-q", "-D", "hw:sndrpihifiberry,1,0", "-f", "S32_LE", "-r", str(RATE), "-c", "2", "-t", "raw",
                           "-s", str(round(seconds * RATE))], capture_output=True, timeout=20, check=True)
    samples = array("i", done.stdout)
    peak = max(map(abs, samples), default=0)
    return 20 * math.log10(peak / 2**31) if peak else None
