"""An app's own saved settings and scores."""

import json
import os
import re
import tempfile
from pathlib import Path


class Data:
    def __init__(self, folder: Path):
        self.folder = Path(folder)      # yours: put any other files here too

    def _file(self, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError(f"a name may only have letters, digits, _ and -, not {name!r}")
        return self.folder / f"{name}.json"

    def load(self, name: str, default):
        """What was saved under this name, or default if there is nothing, or nothing readable."""
        try:
            return json.loads(self._file(name).read_bytes().decode("utf-8"))
        except FileNotFoundError:
            return default
        except (UnicodeDecodeError, json.JSONDecodeError):
            return default

    def save(self, name: str, value):
        """Save anything JSON can hold. If the power goes meanwhile, the old value is still there."""
        file = self._file(name)
        text = json.dumps(value, ensure_ascii=False)
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.folder, prefix=".saving-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, file)
        except BaseException:
            os.unlink(temporary)
            raise
        folder = os.open(self.folder, os.O_RDONLY)      # the new name must reach the card too
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
