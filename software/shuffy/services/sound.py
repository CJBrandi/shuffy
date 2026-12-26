"""Sounds of apps, app.sound: the core plays them, an app never touches the sound card.

The volume is set and read back (volume.py) before anything sounds. Then aplay runs on shuffy's
limited output and the app gets the pipe into it, nothing else. So no app can be louder than the limit.
One sound at a time: on the jack its way has the room that music leaves (etc/asound-os.conf), and
headphones take one program anyway.
"""

import os
import subprocess
import threading
import time

from ..core.services import Call, Handle, Service, ServiceError, arg
from .volume import DEVICES, NO_SOUND

RATES = (8000, 48000)
APP_DEVICE = "shuffy_app"       # on the jack: the quarter of the limit that music leaves
QUIET_S = 0.25      # what a killed program left in the mixer plays on for up to 171 ms (its buffer)
HOLD_S = 2.0        # after music asked for the headphones, no sound takes them
BUSY_S = 0.3        # by then aplay has ended if the headphones are taken


class SoundService(Service):
    name, permission = "sound", "sound"

    def __init__(self, volume, popen=subprocess.Popen):
        super().__init__()
        self._volume, self._popen = volume, popen
        self._lock = threading.RLock()
        self._playing: list = []
        self._moves = 0             # how often the output has changed, or was asked for
        self._quiet_at = self._free_at = 0.0
        volume.moved = self._moved
        self.calls = {"open": Call(self._open), "stop": Call(self._stop)}    # one thread: they stay in order

    def _open(self, args: dict):
        rate, channels = arg(args, "rate", int), arg(args, "channels", int)
        if not RATES[0] <= rate <= RATES[1] or channels not in (1, 2):
            raise ServiceError("shuffy cannot play that")
        moves = self._moves
        output = self._volume.state()["output"]
        self._volume.prepare(output)        # ServiceError: no sound
        self._end()
        time.sleep(max(0.0, self._quiet_at - time.monotonic()))
        if output == "bluetooth" and time.monotonic() < self._free_at:
            return {}
        read, write = os.pipe()
        try:
            device = DEVICES[output] if output == "bluetooth" else APP_DEVICE
            process = self._popen(["aplay", "-q", "-D", device, "-t", "raw", "-f", "S16_LE", "-r", str(rate),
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
            if moves != self._moves or self._volume.state()["output"] != output:
                self._end()     # it began while the output changed
                os.close(write)
                return {}
        return Handle({}, write)

    def _end(self):
        with self._lock:        # held to the end: nobody may start while one is still being killed
            running = [p for p in self._playing if p.poll() is None]
            for process in running:
                process.kill()
                process.wait()
            if running:
                self._quiet_at = time.monotonic() + QUIET_S
            self._playing = []

    def _moved(self, claim: bool = False):
        with self._lock:
            self._moves += 1
            if claim:
                self._free_at = time.monotonic() + HOLD_S
            self._end()

    def _stop(self, args: dict):
        self._end()

    def app_gone(self):
        self._end()

    def close(self):
        self._end()
