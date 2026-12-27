"""The volume of everything that sounds, set in ALSA (etc/asound-os.conf).

Each output has its own control and its own percent. The control reaches from silence to the
output's limit, so nothing that plays through it can be louder, whatever program it is.

ALSA makes a control when its device is opened for the first time, AT ITS MAXIMUM. So nothing
may sound before prepare(): it plays one silent sample, sets the volume and reads it back.
"""

import math
import os
import re
import subprocess
import threading
from collections.abc import Callable

from .. import config
from ..core.services import Call, Service, ServiceError, arg

CARD = "sndrpihifiberry"
DEVICES = {"wired": "shuffy", "bluetooth": "shuffy_bluetooth"}
CONTROLS = {"wired": "Shuffy Playback Volume", "bluetooth": "Shuffy Bluetooth Playback Volume"}
STEPS = 255             # of a control; 0 is silence
FLOOR_DB = -60.0        # step 1 is just above this
# What 100 % means, below full. The wired one is calculated in docs/DESIGN.md. For Bluetooth it cannot be
# calculated, because headphones have an amplifier of their own: a cautious choice, no proven protection for ears.
LIMIT_DB = {"wired": -9.0, "bluetooth": -9.0}
START = {"wired": config.VOLUME_START, "bluetooth": 20}
NO_SOUND = "No sound: the volume cannot be set"
QUIET_S = 0.25          # what is in the mixer of the jack sounds on for up to 171 ms (buffer_size) after its program has stopped


def level(percent: int, output: str) -> int:
    """Percent on the screen to a step of the control. The curve is the one MPD had with its limit of 75."""
    if percent <= 0:
        return 0
    db = LIMIT_DB[output] + 20 * math.log10((math.exp(0.03 * percent) - 1) / (math.exp(3) - 1))
    return max(1, min(STEPS, round(STEPS * (db - FLOOR_DB) / (LIMIT_DB[output] - FLOOR_DB))))


class VolumeService(Service):
    name, permission = "volume", "music"

    def __init__(self, run=subprocess.run):
        super().__init__()
        self._run = run
        self._lock = threading.RLock()      # music and Bluetooth prepare it from their own threads
        self._percent = dict(START)
        self._output = "wired"
        self._ready: set[str] = set()       # outputs whose control has the right value
        self._used: set[str] = set()        # outputs something may sound through already, ready or not
        self._headphones: str | None = None     # those the Bluetooth percent was meant for
        # ends sounds of apps (sound.py); claim: and none may follow at once. Must not use this class's lock
        self.moved: Callable[..., None] = lambda claim=False: None
        self.calls = {"change": Call(self._change)}

    def _program(self, *args: str, data: bytes | None = None) -> str:
        try:
            done = self._run(args, input=data, capture_output=True, text=data is None, timeout=5,
                             env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.SubprocessError):
            raise ServiceError(NO_SOUND) from None
        if done.returncode:
            raise ServiceError(NO_SOUND)
        return done.stdout

    def _set(self, output: str, percent: int):
        control, value = f"name='{CONTROLS[output]}'", level(percent, output)
        try:
            self._program("amixer", "-q", "-c", CARD, "cset", control, str(value))
            said = re.search(r": values=([\d,]+)", self._program("amixer", "-c", CARD, "cget", control))
            if not said or set(said[1].split(",")) != {str(value)}:
                raise ServiceError(NO_SOUND)
        except ServiceError:
            self._ready.discard(output)
            raise

    def prepare(self, output: str):
        """Before anything sounds there. ServiceError: then nothing may play."""
        with self._lock:
            if output not in self._ready:
                self._correct(output, self._percent[output])

    def _correct(self, output: str, percent: int):
        """Set it without opening the device, which MPD may have open: headphones take one program at a time.
        If that does not work, there is no control, so nothing sounds, and it is made anew."""
        if output in self._used:
            try:
                self._set(output, percent)
                self._ready.add(output)
                return
            except ServiceError:
                pass
        self._prepare(output, percent)

    def _prepare(self, output: str, percent: int):
        self._used.add(output)
        if output not in self._ready:
            self._program("aplay", "-q", "-D", DEVICES[output], "-t", "raw", "-f", "S32_LE", "-r", "48000", "-c", "2", "-",
                          data=bytes(8))
            self._set(output, percent)
            self._ready.add(output)

    def use(self, output: str, headphones: str | None = None):
        """The sound comes from there next. `headphones` tells them apart: a loud setting for quiet ones
        must not reach louder ones."""
        self.moved()        # before the headphones are opened
        with self._lock:
            if output == "bluetooth":
                # First of all, and kept even if the rest fails: the old value is for other ears.
                if headphones != self._headphones:
                    self._percent[output] = min(self._percent[output], START[output])
                    self._headphones = headphones
                self._ready.discard(output)     # the connection is a new one
                if output in self._used:
                    try:
                        self._set(output, self._percent[output])
                    except ServiceError:
                        pass            # there is no control yet, or _prepare says it
            self._prepare(output, self._percent[output])
            self._output = output
        self.moved()        # and what began while it moved
        self.changed()

    def end_other_sounds(self):
        """Music needs the headphones now: they take one program at a time."""
        self.moved(claim=True)

    def is_ready(self, output: str, headphones: str | None = None) -> bool:
        """The volume there is set, for these headphones."""
        with self._lock:
            return output in self._ready and headphones == self._headphones

    def _change(self, args: dict):
        steps = arg(args, "steps", int)
        with self._lock:
            output = self._output
            percent = max(0, min(100, self._percent[output] + steps * config.VOLUME_STEP))
            if output in self._used:
                self._correct(output, percent)
            self._percent[output] = percent
        self.changed()

    def state(self) -> dict:
        output = self._output
        return {"percent": self._percent[output], "output": output}
