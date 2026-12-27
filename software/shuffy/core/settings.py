"""What the core itself remembers: the app to start with and the name of the device."""

import re
import unicodedata
from pathlib import Path

from ..sdk.data import Data

NAME_LENGTH = 20


def host_name(name: str) -> str:
    """The name on the network, made from the device's name: "CJ's Shuffy" is cjs-shuffy."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().replace("'", "").lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "shuffy"


class Settings:
    def __init__(self, folder: Path):
        self._data = Data(folder)
        saved = self._data.load("device", {})
        if not isinstance(saved, dict):
            saved = {}
        start, name = saved.get("start_app", "shuffy.music"), saved.get("device_name")
        self._start_app: str | None = start if start is None or isinstance(start, str) else "shuffy.music"
        self._device_name: str = name if isinstance(name, str) and name else "shuffy"

    def _save(self, start_app: str | None, device_name: str):
        # A failed write must not become part of the next, unrelated change.
        self._data.save("device", {"start_app": start_app, "device_name": device_name})
        self._start_app, self._device_name = start_app, device_name

    @property
    def start_app(self) -> str | None:
        """Id of the app that opens after the splash. None is the menu."""
        return self._start_app

    @start_app.setter
    def start_app(self, app_id: str | None):
        self._save(app_id, self._device_name)

    @property
    def device_name(self) -> str:
        return self._device_name

    @device_name.setter
    def device_name(self, name: str):
        self._save(self._start_app, name)
