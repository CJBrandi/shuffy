"""ALSA as far as shuffy uses it: devices, volume controls, `aplay` and `amixer`. Nothing is heard.

Which devices and controls there are comes from the firmware's own sound settings.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

CARD = "sndrpihifiberry"
MAX, LOW_DB, HIGH_DB = 255, -60.0, -9.0

# what `emu break` can break here
BREAKS = {"dac": "there is no sound card", "mixer": "amixer fails, so no volume can be set"}


class SoundError(Exception):
    """The words of ALSA."""


@dataclass
class Pcm:
    control: str | None = None      # its volume control
    bluetooth: bool = False
    low: float = LOW_DB
    high: float = HIGH_DB
    top: int = MAX


USUAL = {"shuffy": Pcm("Shuffy Playback Volume"), "shuffy_bluetooth": Pcm("Shuffy Bluetooth Playback Volume", True)}


def _blocks(text: str) -> dict[str, str]:
    """pcm.<name> { ... } of an ALSA configuration."""
    text = re.sub(r"#.*", "", text)
    out = {}
    for m in re.finditer(r"pcm\.!?(\w+)\s*\{", text):
        depth, at = 1, m.end()
        while at < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[at], 0)
            at += 1
        out[m[1]] = text[m.end():at]
    return out


def read(text: str) -> dict[str, Pcm]:
    """The devices in it. The volume control may sit in another device that this one leads to."""
    blocks = _blocks(text)

    def look(name: str, seen: tuple = ()) -> Pcm:
        block = blocks.get(name, "")
        pcm = Pcm(bluetooth="bluealsa" in block)
        control = re.search(r"control\s*(?:\.name\s+|\{[^}]*?name\s+)[\"']([^\"']+)", block)
        if control:
            pcm.control = control[1]
            for key, field, kind in (("min_dB", "low", float), ("max_dB", "high", float), ("resolution", "top", int)):
                if m := re.search(rf"{key}\s+(-?[\d.]+)", block):
                    setattr(pcm, field, kind(m[1]) - (kind is int))
        for other in re.findall(r"[\"'](\w+)(?::[^\"']*)?[\"']", block):
            if other in blocks and other not in (name, *seen):
                below = look(other, (name, *seen))
                pcm.bluetooth |= below.bluetooth
                if not pcm.control:
                    pcm.control, pcm.low, pcm.high, pcm.top = below.control, below.low, below.high, below.top
        return pcm
    return {name: look(name) for name in blocks}


class Sound:
    def __init__(self, broken: set[str], headphones: Callable[[], bool] = lambda: False):
        self.broken, self._headphones = broken, headphones
        self.reset()

    def reset(self, settings: Path | None = None):
        """Linux starts. No control exists until something has opened its device."""
        self.pcms = read(settings.read_text(encoding="utf-8")) if settings and settings.is_file() else dict(USUAL)
        self.pcms.setdefault("default", Pcm())
        self.levels: dict[str, int] = {}

    def open(self, device: str) -> Pcm:
        pcm = self.pcms.get(device)
        if pcm is None:
            raise SoundError(f"Unknown PCM {device}")
        if "dac" in self.broken:        # the controls sit on this card, also the one for Bluetooth
            raise SoundError("No such file or directory" if pcm.control or not pcm.bluetooth else "No such device")
        if pcm.bluetooth:
            if not self._headphones():
                raise SoundError("No such device")
            if "busy" in self.broken:
                raise SoundError("Device or resource busy")
        if pcm.control:
            self.levels.setdefault(pcm.control, pcm.top)        # ALSA makes it at its loudest
        return pcm

    def level(self, device: str) -> float | None:
        """What this device makes of the sound, in dB. None: silence."""
        pcm = self.pcms.get(device) or Pcm()
        if not pcm.control:
            return 0.0
        value = self.levels.get(pcm.control, pcm.top)
        return pcm.low + value * (pcm.high - pcm.low) / pcm.top if value else None      # as alsa-lib's softvol counts

    # -- programs: exit code, what they say -----------------------------------------------------
    def aplay(self, words: list[str], size: int) -> tuple[int, str]:
        if "-l" in words:
            return (1, "aplay: device_list:279: no soundcards found...\n") if "dac" in self.broken else (
                0, f"**** List of PLAYBACK Hardware Devices ****\ncard 0: {CARD} [snd_rpi_hifiberry_dac], device 0: HifiBerry DAC HiFi pcm5102a-hifi-0 []\n")
        device = words[words.index("-D") + 1] if "-D" in words[:-1] else "default"
        try:
            self.open(device)
        except SoundError as exc:
            return 1, f"aplay: main:831: audio open error: {exc}\n"
        return 0, ""

    def amixer(self, words: list[str]) -> tuple[int, str]:
        quiet, card, rest = False, "0", list(words)
        while rest and rest[0].startswith("-"):
            option = rest.pop(0)
            if option == "-q":
                quiet = True
            elif option == "-c" and rest:
                card = rest.pop(0)
            else:
                return 1, f"amixer: the emulator does not know {option}\n"
        if card not in ("0", CARD, f"hw:{CARD}") or "dac" in self.broken:
            return 1, f"Invalid card number '{card}'.\n"
        if "mixer" in self.broken:
            return 1, "amixer: Control default open error: Input/output error\n"
        name = re.search(r"name=(?:'([^']*)'|\"([^\"]*)\"|([^,]*))", rest[1]) if len(rest) > 1 else None
        if not name or rest[0] not in ("cset", "cget"):
            return 1, "amixer: Wrong control identifier\n"
        control = next(g for g in name.groups() if g is not None)
        if control not in self.levels:
            return 1, f"amixer: Cannot find the given element from control hw:{CARD}\n"
        top = next(p.top for p in self.pcms.values() if p.control == control)
        if rest[0] == "cset":
            m = re.fullmatch(r"(\d+)(%?)(?:,\d+%?)?", rest[2] if len(rest) > 2 else "")
            if not m:
                return 1, "amixer: Control write error: Invalid argument\n"
            self.levels[control] = min(top, round(int(m[1]) * top / 100) if m[2] else int(m[1]))
        value = self.levels[control]
        text = (f"numid={list(self.levels).index(control) + 1},iface=MIXER,name='{control}'\n"
                f"  ; type=INTEGER,access=rw---R--,values=2,min=0,max={top},step=0\n  : values={value},{value}\n")
        return 0, "" if quiet else text
