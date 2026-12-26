"""app.sound: a sound file, a tone, or samples made by the app. Needs the permission sound.

Nothing here waits: the sound starts a moment later. If it does not work, failed(text) is
called, without it the text is shown. While music plays on Bluetooth headphones, sounds are not heard.
"""

import array
import math
import os
import sys
import threading
import wave

TONE_RATE = 22050
CHUNK = 4096        # frames of a file read at once
NOT_WAV = "shuffy plays WAV files only"


def _to_16_bit(data: bytes, width: int) -> bytes:
    """WAV samples of 8, 24 or 32 bit to 16."""
    if width == 2:
        return data
    if width == 1:
        out = bytearray(2 * len(data))
        out[1::2] = bytes((b - 128) & 0xFF for b in data)
    else:
        out = bytearray(len(data) // width * 2)
        out[0::2], out[1::2] = data[width - 2::width], data[width - 1::width]
    return bytes(out)


def _write(fd: int, parts):
    try:
        for part in parts:
            view = memoryview(part)
            while view:
                view = view[os.write(fd, view):]
    except (OSError, ValueError, wave.Error, EOFError):
        pass        # stopped, or a broken file
    finally:
        os.close(fd)


class Sound:
    def __init__(self, request, message):
        self._request, self._message = request, message

    def _start(self, rate: int, channels: int, parts, failed):
        def opened(result):
            if "fd" in result:
                threading.Thread(target=_write, args=(result["fd"], parts), daemon=True).start()
        self._request("sound.open", {"rate": rate, "channels": channels}, opened, failed)

    def samples(self, data: bytes, rate: int = 44100, channels: int = 1, failed=None):
        """Signed 16-bit numbers, the low byte first; with two channels left and right take turns."""
        data = bytes(data)
        self._start(rate, channels, [data[:len(data) // (2 * channels) * 2 * channels]], failed)

    def tone(self, hz: float, seconds: float = 0.2, failed=None):
        count = max(0, int(TONE_RATE * min(seconds, 60.0)))
        fade = max(1, min(count // 2, TONE_RATE // 200))       # 5 ms, so that it does not click
        numbers = array.array("h", (int(26000 * math.sin(2 * math.pi * hz * i / TONE_RATE)
                                        * min(1.0, i / fade, (count - 1 - i) / fade)) for i in range(count)))
        if sys.byteorder == "big":
            numbers.byteswap()
        self.samples(numbers.tobytes(), TONE_RATE, 1, failed)

    def play(self, file, failed=None):
        """A WAV file: its path, seen from the app's folder, or an open file."""
        try:
            sound = wave.open(os.fspath(file) if isinstance(file, (str, os.PathLike)) else file, "rb")
            width, channels, rate = sound.getsampwidth(), sound.getnchannels(), sound.getframerate()
            if width not in (1, 2, 3, 4) or channels not in (1, 2):
                raise wave.Error
        except (OSError, EOFError, wave.Error):
            (failed or self._message)(NOT_WAV)
            return

        def parts():
            with sound:
                while data := sound.readframes(CHUNK):
                    yield _to_16_bit(data, width)
        self._start(rate, channels, parts(), failed)

    def stop(self):
        """Silence every sound of this app."""
        self._request("sound.stop", {}, None, None)
