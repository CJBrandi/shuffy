"""Sounds of apps, app.sound: the core plays them, an app never touches the sound card.

The volume is set and read back (volume.py) before anything sounds. Then aplay runs on shuffy's
limited output and the app gets the pipe into it, nothing else. So no app can be louder than the limit.
"""

import os
import subprocess
import threading

from ..core.services import Call, Handle, Service, ServiceError, arg
from .volume import DEVICES, NO_SOUND

RATES = (8000, 48000)
AT_ONCE = 4         # sounds of an app; one more ends the oldest
BUSY_S = 0.3        # by then aplay has ended if the headphones are taken


class SoundService(Service):
    name, permission = "sound", "sound"

    def __init__(self, volume, popen=subprocess.Popen):
        super().__init__()
        self._volume, self._popen = volume, popen
        self._lock = threading.Lock()
        self._playing: list = []
        self.calls = {"open": Call(self._open), "stop": Call(self._stop)}    # one thread: they stay in order

    def _open(self, args: dict):
        rate, channels = arg(args, "rate", int), arg(args, "channels", int)
        if not RATES[0] <= rate <= RATES[1] or channels not in (1, 2):
            raise ServiceError("shuffy cannot play that")
        output = self._volume.state()["output"]
        self._volume.prepare(output)        # ServiceError: no sound
        # headphones take one program at a time, and the jack need not take all there is
        self._end(keep=0 if output == "bluetooth" else AT_ONCE - 1)
        read, write = os.pipe()
        try:
            process = self._popen(["aplay", "-q", "-D", DEVICES[output], "-t", "raw", "-f", "S16_LE", "-r", str(rate),
                                   "-c", str(channels), "-"], stdin=read, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            os.close(write)
            raise ServiceError(NO_SOUND) from None
        finally:
            os.close(read)
        if output == "bluetooth":
            try:
                process.wait(BUSY_S)
            except subprocess.TimeoutExpired:
                pass
            else:
                os.close(write)
                return {}       # music has the headphones: the sound is not heard
        with self._lock:
            self._playing.append(process)
        return Handle({}, write)

    def _end(self, keep: int = 0):
        with self._lock:
            running = [p for p in self._playing if p.poll() is None]
            end, self._playing = running[:max(0, len(running) - keep)], running[max(0, len(running) - keep):]
        for process in end:
            process.kill()
            process.wait()

    def _stop(self, args: dict):
        self._end()

    def app_gone(self):
        self._end()

    def close(self):
        self._end()
