"""The commands for the device itself: put an app on it from a computer, update it, remove shuffy from it."""

import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import commands
from .fetch import FetchError, download
from .manifest import load_manifest
from .package import PackageError, pack
from .store import APPS_DATA, locked_in
from .system_setup import SetupError, SystemSetup

INSTALLER = "https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh"
PROGRAM, ROOT = Path("/opt/shuffy"), Path("/var/lib/shuffy")
_COMPUTER = re.compile(r"([a-z_][a-z0-9_-]*@)?[A-Za-z0-9][A-Za-z0-9.-]*")       # never something that ssh takes for an option

run = subprocess.run


def is_root() -> bool:
    return os.geteuid() == 0


def _refused(what: str) -> int | None:
    if not locked_in():
        return commands._fail("This works only on a shuffy, not on a computer.")
    if not is_root():
        return commands._fail(f"Run it with sudo: sudo shuffy {what}")
    return None


# -- from a computer ---------------------------------------------------------------------------------
def push(folder: Path, to: str) -> int:
    """Pack it, copy it, install it there, open it."""
    if not _COMPUTER.fullmatch(to):
        return commands._fail("Name the shuffy like this: shuffy.local or pi@shuffy.local")
    try:
        data, app_id = pack(folder), load_manifest(folder).id
    except (PackageError, OSError) as exc:
        return commands._fail(str(exc))
    there = f"/tmp/shuffy-push-{secrets.token_hex(4)}.zip"      # nothing from the app goes to the shell over there: an id is safe
    with tempfile.TemporaryDirectory() as place:
        file = Path(place) / "app.zip"
        file.write_bytes(data)
        try:
            if run(["scp", "-q", str(file), f"{to}:{there}"]).returncode:
                return commands._fail(f"The app could not be copied to {to}.")
            if run(["ssh", "-t", to, f"sudo shuffy install --yes {there} && sudo shuffy run {app_id}; code=$?; rm -f {there}; exit $code"]).returncode:
                return commands._fail(f"It did not work on {to}.")
            return 0
        except FileNotFoundError as exc:
            return commands._fail(f"This needs {exc.args[0] if exc.filename is None else exc.filename}, which is not on this computer.")
        except KeyboardInterrupt:
            return commands._fail("\nStopped.")


# -- on the device -------------------------------------------------------------------------------------
PRIVATE = Path("/var/lib/private")      # where systemd really keeps the folders of locked-in programs


def update_system() -> int:
    if (code := _refused("update --system")) is not None:
        return code
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    # --configure: after an update that was cut off
    for command in (["dpkg", "--force-confold", "--configure", "-a"], ["apt-get", "update"], ["apt-get", "-y", "-o", "Dpkg::Options::=--force-confold", "full-upgrade"]):
        if run(command, env=env).returncode:
            return commands._fail("The system could not be updated. Shuffy itself was not changed.")
    print("The system is up to date. Switch shuffy off and on to use it.")
    return 0


def update_shuffy() -> int:
    if (code := _refused("update --shuffy")) is not None:
        return code
    with tempfile.TemporaryDirectory() as place:
        script = Path(place) / "install.sh"
        try:
            download(INSTALLER, script, 1_000_000)
        except FetchError as exc:
            return commands._fail(str(exc))
        return run(["sh", str(script)]).returncode


def uninstall(yes: bool, delete_data: bool | None) -> int:
    """`delete_data` None: ask, or keep it."""
    if (code := _refused("uninstall")) is not None:
        return code
    if not yes:
        if not commands.is_terminal():
            return commands._fail(commands.NO_TERMINAL)
        print("This removes Shuffy OS and puts the system's settings back.\n"
              "Without it, a shuffy stays on only while its knob is held.")
        if not commands._ask("Remove it?"):
            return commands._fail(commands.NOTHING)
        if delete_data is None:
            delete_data = commands._ask("Also delete the installed apps and what they saved?")
    run(["systemctl", "stop", "shuffy.service"])
    try:
        changed = SystemSetup().restore()
        for place in (ROOT, APPS_DATA, PRIVATE / APPS_DATA.name) if delete_data else ():
            _delete(place)
        _delete(PROGRAM)
    except (SetupError, OSError) as exc:
        return commands._fail(f"It is not removed completely: {exc}")
    for path in changed:
        print(f"{path} was changed after shuffy was installed, so it stays. If there was one before shuffy, it is now {path}.before-shuffy")
    print("Shuffy OS is removed. Music in /srv/music, files in /srv/shuffy and the Debian packages stay"
          f"{'' if delete_data else ', and so do the installed apps with what they saved'}.\n"
          "To switch a shuffy off now: sudo reboot. That lets go of its power; a shutdown no longer does.")
    return 0


def _delete(place: Path):
    if place.is_symlink():
        place.unlink()
    elif place.exists():
        shutil.rmtree(place)
