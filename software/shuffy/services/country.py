"""The country that Wi-Fi is used in. Raspberry Pi OS keeps Wi-Fi off until it knows it."""

import logging
import re
import shutil
import subprocess
from pathlib import Path

from ..core.services import ServiceError

log = logging.getLogger("shuffy")

OTHER_NAMES = {"GB": "United Kingdom"}      # the list of the system says "Britain (UK)": nobody looks there


class Country:
    names = Path("/usr/share/zoneinfo/iso3166.tab")

    def __init__(self, run=subprocess.run, which=shutil.which, cmdline=Path("/boot/firmware/cmdline.txt"), names=None):
        self._run, self._which, self._cmdline = run, which, cmdline
        self.names = names or self.names
        self._known: str | None = None

    def all(self) -> list[dict]:
        try:
            lines = self.names.read_text(encoding="utf-8").splitlines()
        except OSError:
            raise ServiceError("The list of countries is not there") from None
        found = [line.split("\t")[:2] for line in lines if "\t" in line and not line.startswith("#")]
        return sorted(({"id": i, "name": OTHER_NAMES.get(i, name)} for i, name in found), key=lambda c: c["name"].casefold())

    def get(self) -> str | None:
        """None: it has to be set first. "": this is no Raspberry Pi OS, nobody asks for it."""
        if not self._known:
            self._known = self._look() if self._which("raspi-config") else ""
        return self._known

    def _look(self) -> str | None:
        try:
            if m := re.search(r"(?:^|\s)cfg80211\.ieee80211_regdom=([A-Z]{2})(?=\s|$)", self._cmdline.read_text(errors="replace")):
                return m[1]
        except OSError:
            pass
        try:        # Raspberry Pi Imager sets it in another way
            out = self._run(["iw", "reg", "get"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        m = re.match(r"global\s+country ([A-Z]{2}):", out)      # 00 and 99 stand for none
        return m[1] if m else None

    def set(self, code: str):
        try:
            done = self._run(["raspi-config", "nonint", "do_wifi_country", code], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("the Wi-Fi country was not set: %s", exc)
            raise ServiceError("It did not work") from None
        if done.returncode:
            log.warning("the Wi-Fi country was not set: %s", (done.stderr or done.stdout or "").strip()[-300:])
            raise ServiceError("It did not work")
        self._known = code
