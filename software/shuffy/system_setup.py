"""Changes files and services of the system so that they can be put back.

Only the standard library: this runs before any package is installed. The power may go at any
moment, so what is about to happen is written down before it happens, a file is replaced in one
move, and doing everything again finishes what was cut off.

    <root>/var/lib/shuffy-setup/record.json     what was changed, and how it was before
    <root>/var/lib/shuffy-setup/originals/      the files as they were

    python3 -m shuffy.system_setup install [--brought mpd,...]     used by install.sh
    python3 -m shuffy.system_setup restore
"""

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from . import bootconfig

HOME = "/var/lib/shuffy-setup"
NEW = ".shuffy-new"                 # a file that is being written
OLD_PLAYER = ".shuffy-orig"         # what the installer of the old player kept


FILES = [       # from software/etc, to the system, rights
    ("mpd-os.conf", "/etc/mpd.conf", 0o644),
    ("asound-os.conf", "/etc/asound.conf", 0o644),
    ("shuffy-device", "/etc/shuffy-device", 0o644),
    ("shuffy-command", "/usr/local/bin/shuffy", 0o755),
    ("shuffy-latch", "/usr/lib/systemd/system-shutdown/shuffy-latch", 0o755),
    ("systemd/system.conf.d/90-shuffy-watchdog.conf", "/etc/systemd/system.conf.d/90-shuffy-watchdog.conf", 0o644),
    ("systemd/system/bluealsa.service.d/shuffy.conf", "/etc/systemd/system/bluealsa.service.d/shuffy.conf", 0o644),
    ("systemd/system/userconfig.service.d/shuffy.conf", "/etc/systemd/system/userconfig.service.d/shuffy.conf", 0o644),
    ("systemd/system/shuffy-first-start.service", "/etc/systemd/system/shuffy-first-start.service", 0o644),
    ("systemd/system/shuffy.service", "/etc/systemd/system/shuffy.service", 0o644),
]
EDITED = [("/boot/firmware/config.txt", "config.txt"), ("/boot/firmware/cmdline.txt", "cmdline.txt")]
OFF = {         # unit: the package it came with. shuffy starts MPD itself; bluealsa-aplay plays what other devices send
    "mpd.service": "mpd", "bluealsa-aplay.service": "bluez-alsa-utils", "apt-daily.timer": "", "apt-daily-upgrade.timer": "", "man-db.timer": "", "e2scrub_all.timer": "", "e2scrub_reap.service": "",
    "NetworkManager-wait-online.service": "", "ModemManager.service": "", "udisks2.service": "", "rpi-eeprom-update.service": "",
}
MASKED = {      # something else would start these: MPD's port for the whole network, and a login on the serial port
    "mpd.socket": "mpd", "serial-getty@ttyS0.service": "", "serial-getty@ttyAMA0.service": "",
}
ON = {"bluealsa.service": "bluez-alsa-utils", "shuffy-first-start.service": "", "shuffy.service": ""}
NO_CLOUD_INIT = "/etc/cloud/cloud-init.disabled"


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
        old = file.read_text(encoding="utf-8")
        new = bootconfig.EDITS[kind][0](old)
        if new == old and path not in self._record["edits"] and bootconfig.BEGIN not in old:
            return False        # it was there before us, so it stays
        self._record["edits"][path] = kind
        self._save()
        if new != old:
            _write(file, new.encode(), stat.S_IMODE(file.stat().st_mode))
        self._forget_old_player(file)
        return new != old

    # -- services --------------------------------------------------------------------------------
    def _state(self, unit: str) -> str:
        return self._systemctl("is-enabled", unit) or "not-found"

    def _bring(self, unit: str, verb: str, state: str):
        """systemd is told once, at the end (reload): each time would take a second on the Pi."""
        if state != {"enable": "enabled", "disable": "disabled", "mask": "masked"}[verb]:
            self._systemctl(verb, "--no-reload", unit)

    def reload(self):
        self._systemctl("daemon-reload")

    def _systemctl(self, *words: str) -> str:
        result = self._run(["systemctl", *words], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return (result.stdout or "").strip()

    def _change(self, verb: str, unit: str, before: str | None = None):
        state = self._state(unit)
        if verb != "enable" and state == "not-found":
            return
        if unit not in self._record["units"]:
            self._record["units"][unit] = before or state
            self._save()
        if state == "masked" and verb == "disable":     # it is off already
            return
        self._bring(unit, verb, state)

    def enable(self, unit: str, before: str | None = None):
        self._change("enable", unit, before)

    def disable(self, unit: str, before: str | None = None):
        """`before`: what it goes back to, if not to what it is now."""
        self._change("disable", unit, before)

    def mask(self, unit: str, before: str | None = None):
        self._change("mask", unit, before)

    # -- back ------------------------------------------------------------------------------------
    def restore(self) -> list[str]:
        """Everything as it was. Returns the files that stay because somebody has changed them."""
        for unit, before in self._record["units"].items():
            state = self._state(unit)
            if before != "masked" and state == "masked":
                self._systemctl("unmask", "--no-reload", unit)
                state = self._state(unit)
            if before in ("masked", "enabled", "disabled", "not-found") and state != "not-found":
                self._bring(unit, {"masked": "mask", "enabled": "enable"}.get(before, "disable"), state)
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
        self.reload()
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


def install(setup: SystemSetup, etc: Path, brought: list[str]):
    """Everything shuffy changes on a system. `brought`: packages that were not there before shuffy.
    Their services stay off when shuffy goes: MPD would open its port to the whole network."""
    for name, to, mode in FILES:
        setup.put(etc / name, to, mode)
    for path, kind in EDITED:
        setup.edit(path, kind)
    for units, change in ((OFF, setup.disable), (MASKED, setup.mask), (ON, setup.enable)):
        for unit, package in units.items():
            change(unit, "disabled" if package in brought else None)
    setup.reload()


def sudo_users() -> list:
    import grp      # not on Windows, where the emulator runs the shuffy command
    import pwd
    out = []
    for name in grp.getgrnam("sudo").gr_mem:
        try:
            out.append(pwd.getpwnam(name))
        except KeyError:
            pass
    return out


def welcome(users, run=subprocess.run, chown=os.chown):
    """What install.sh does for the user who starts it. On a finished card there is none before the first start."""
    for user in users:
        run(["usermod", "-aG", "shuffy", user.pw_name], check=True)
        music = Path(user.pw_dir) / "Music"
        if music.parent.is_dir() and not os.path.lexists(music):
            music.symlink_to("/srv/music")
            chown(music, user.pw_uid, user.pw_gid, follow_symlinks=False)


def main(argv: list[str] | None = None, setup: SystemSetup | None = None, users: list | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m shuffy.system_setup")
    parser.add_argument("what", choices=["install", "restore", "first-start"])
    parser.add_argument("--brought", default="")
    args = parser.parse_args(argv)
    try:
        setup = setup or SystemSetup()
        etc = Path(__file__).resolve().parents[1] / "etc"
        if args.what == "install":
            install(setup, etc, [p for p in args.brought.split(",") if p])
        elif args.what == "first-start":
            welcome(sudo_users() if users is None else users)
            setup.put(etc / "no-cloud-init", NO_CLOUD_INIT)
        else:
            for path in setup.restore():
                original = Path(f"{path}.before-shuffy")
                setup._say(f"{path} was changed since shuffy was installed, so it stays. How it was before shuffy, if it was there: {original}")
    except (SetupError, OSError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
