"""Changes files and services of the system so that they can be put back.

Only the standard library: this runs before any package is installed. The power may go at any
moment, so what is about to happen is written down before it happens, a file is replaced in one
move, and doing everything again finishes what was cut off.

    <root>/var/lib/shuffy-setup/record.json     what was changed, and how it was before
    <root>/var/lib/shuffy-setup/originals/      the files as they were
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

from . import bootconfig

HOME = "/var/lib/shuffy-setup"
NEW = ".shuffy-new"                 # a file that is being written
OLD_PLAYER = ".shuffy-orig"         # what the installer of the old player kept


class SetupError(Exception):
    """The text is for the user."""


def _sum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _content(path: Path) -> bytes | None:
    """None: there is no such file. A link counts as different from every file."""
    if path.is_symlink():
        return b"link to " + os.fsencode(os.readlink(path)) + b"\0"
    return path.read_bytes() if path.exists() else None


def _keep_on_disk(folder: Path):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path: Path, data: bytes, mode: int):
    new = path.with_name(path.name + NEW)
    with open(new, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(new, mode)
    os.replace(new, path)
    _keep_on_disk(path.parent)


def _copy(source: Path, to: Path):
    """With its rights and owner. A link stays a link."""
    if source.is_symlink():
        new = to.with_name(to.name + NEW)
        if os.path.lexists(new):
            os.unlink(new)
        os.symlink(os.readlink(source), new)
        os.replace(new, to)
        return
    info = source.stat()
    _write(to, source.read_bytes(), stat.S_IMODE(info.st_mode))
    if os.geteuid() == 0:
        shutil.chown(to, info.st_uid, info.st_gid)


class SystemSetup:
    def __init__(self, root: Path = Path("/"), run=subprocess.run, say=print):
        """`root`: the system is in this folder. Every path is given as on the device."""
        self._root, self._run, self._say = Path(root), run, say
        self._home = self._at(HOME)
        self._record = self._load()

    def _at(self, path: str) -> Path:
        return self._root / path.lstrip("/")

    # -- the record ------------------------------------------------------------------------------
    def _load(self) -> dict:
        path = self._home / "record.json"
        if not path.exists():
            return {"version": 1, "files": {}, "edits": {}, "units": {}, "folders": []}
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["version"] != 1:
                raise ValueError
            return record
        except (ValueError, KeyError, TypeError):
            raise SetupError(f"{path} is damaged. It says what shuffy changed, so nothing can be put back without it") from None

    def _save(self):
        (self._home / "originals").mkdir(parents=True, exist_ok=True)
        _write(self._home / "record.json", json.dumps(self._record, indent=1).encode(), 0o600)

    # -- files -----------------------------------------------------------------------------------
    def put(self, source: Path, to: str, mode: int = 0o644) -> bool:
        """Our file takes the place of theirs. True if something changed."""
        path, data = self._at(to), Path(source).read_bytes()
        entry = self._record["files"].get(to)
        if entry is None:
            entry = self._record["files"][to] = {"kept": self._original(path), "ours": []}
        there = _content(path)
        self._make_folder(path.parent)
        if there == data and stat.S_IMODE(path.stat().st_mode) == mode:
            self._note(entry, [_sum(data)])
            self._forget_old_player(path)
            return False
        if there is not None and there != data and not self._is_known(entry, there):
            _copy(path, path.with_name(path.name + ".before-shuffy-update"))
            self._say(f"{to} was changed since the last time. Yours is now {to}.before-shuffy-update")
        self._note(entry, entry["ours"][-1:] + [_sum(data)])        # both: the power may go before the file is written
        _write(path, data, mode)
        self._note(entry, [_sum(data)])
        self._forget_old_player(path)
        return True

    def _note(self, entry: dict, ours: list[str]):
        if entry["ours"] != ours:
            entry["ours"] = ours
            self._save()

    def _original(self, path: Path) -> str | None:
        """Keep a copy. Its name, or None if there is nothing to keep."""
        old = path.with_name(path.name + OLD_PLAYER)
        source = old if os.path.lexists(old) else path
        if not os.path.lexists(source):
            return None
        (self._home / "originals").mkdir(parents=True, exist_ok=True)
        name = f"{len(self._record['files'])}-{path.name}"
        _copy(source, self._home / "originals" / name)
        return name

    def _forget_old_player(self, path: Path):
        old = path.with_name(path.name + OLD_PLAYER)
        if os.path.lexists(old):
            os.unlink(old)

    def _is_known(self, entry: dict, content: bytes) -> bool:
        """Ours, or still the original."""
        return _sum(content) in entry["ours"] or (
            entry["kept"] is not None and content == _content(self._home / "originals" / entry["kept"]))

    def _make_folder(self, folder: Path):
        missing = []
        while not folder.exists():
            missing.append(folder)
            folder = folder.parent
        for new in reversed(missing):
            name = "/" + str(new.relative_to(self._root))
            if name not in self._record["folders"]:
                self._record["folders"].append(name)
                self._save()
            os.mkdir(new)

    def edit(self, path: str, kind: str) -> bool:
        """Our part goes into a file that stays theirs. `kind`: see bootconfig.EDITS."""
        file = self._at(path)
        if not file.exists():
            return False
        self._record["edits"][path] = kind
        old = file.read_text(encoding="utf-8")
        new = bootconfig.EDITS[kind][0](old)
        self._save()
        if new != old:
            _write(file, new.encode(), stat.S_IMODE(file.stat().st_mode))
        self._forget_old_player(file)
        return new != old

    # -- services --------------------------------------------------------------------------------
    def _systemctl(self, *words: str) -> str:
        result = self._run(["systemctl", *words], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return (result.stdout or "").strip()

    def _change(self, verb: str, unit: str):
        state = self._systemctl("is-enabled", unit)
        if verb != "enable" and state in ("", "not-found"):
            return
        if unit not in self._record["units"]:
            self._record["units"][unit] = state or "not-found"
            self._save()
        if state == "masked" and verb == "disable":     # it is off already
            return
        self._systemctl(verb, unit)

    def enable(self, unit: str):
        self._change("enable", unit)

    def disable(self, unit: str):
        self._change("disable", unit)

    def mask(self, unit: str):
        self._change("mask", unit)

    # -- back ------------------------------------------------------------------------------------
    def restore(self) -> list[str]:
        """Everything as it was. Returns the files that stay because somebody has changed them."""
        for unit, before in self._record["units"].items():
            if before == "masked":
                self._systemctl("mask", unit)
                continue
            if self._systemctl("is-enabled", unit) == "masked":
                self._systemctl("unmask", unit)
            if before in ("enabled", "disabled", "not-found"):
                self._systemctl("enable" if before == "enabled" else "disable", unit)
        for path, kind in self._record["edits"].items():
            file = self._at(path)
            if file.exists():
                old = file.read_text(encoding="utf-8")
                new = bootconfig.EDITS[kind][1](old)
                if new != old:
                    _write(file, new.encode(), stat.S_IMODE(file.stat().st_mode))
        changed = [path for path, entry in self._record["files"].items() if not self._put_back(self._at(path), entry)]
        for name in reversed(self._record["folders"]):
            try:
                os.rmdir(self._at(name))
            except OSError:
                pass        # gone already, or there is something else in it
        if self._home.exists():
            (self._home / "record.json").unlink(missing_ok=True)        # first: without it nothing is done again
            shutil.rmtree(self._home)
        self._record = self._load()
        return changed

    def _put_back(self, path: Path, entry: dict) -> bool:
        """False if somebody has changed the file: then it stays, and the original is laid next to it."""
        there = _content(path)
        kept = self._home / "originals" / entry["kept"] if entry["kept"] else None
        if there is not None and not self._is_known(entry, there):
            if kept:
                _copy(kept, path.with_name(path.name + ".before-shuffy"))
            return False
        new = path.with_name(path.name + NEW)
        if os.path.lexists(new):
            os.unlink(new)
        if kept:
            _copy(kept, path)
        elif there is not None:
            os.unlink(path)
        return True
