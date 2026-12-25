"""Talks to the device, and starts it if it is not running."""

import base64
import json
import os
import socket
import subprocess
import sys
import time

from . import paths


class EmulatorError(Exception):
    pass


def _find() -> tuple[int, str] | None:
    try:
        d = json.loads(paths.DEVICE.read_text())
        return d["port"], d["token"]
    except (OSError, ValueError, KeyError):
        return None


def token() -> str:
    if not (found := _find()):
        raise EmulatorError("the emulator is not running")
    return found[1]


def connect(first: dict) -> socket.socket | None:
    """A connection to a running device that has already been sent its first message. None: not running."""
    if not (found := _find()):
        return None
    try:
        s = socket.create_connection(("127.0.0.1", found[0]), timeout=5)
    except OSError:
        return None         # it ended without tidying up
    s.sendall(json.dumps({**first, "token": found[1]}).encode() + b"\n")
    s.settimeout(None)
    return s


def running() -> bool:
    if not (s := connect({"op": "status"})):
        return False
    with s:
        s.settimeout(5)
        try:
            return bool(s.recv(1))
        except OSError:
            return False


def start() -> bool:
    """Start the device unless it runs already. True: it was started now."""
    paths.HOME.mkdir(parents=True, exist_ok=True)
    lock = paths.HOME / "starting"
    began = time.monotonic()
    while not running():
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
        except FileExistsError:         # somebody else is starting it, or died while doing so
            try:
                if time.time() - lock.stat().st_mtime > 15:
                    lock.unlink(missing_ok=True)
            except OSError:
                pass
            if time.monotonic() - began > 40:
                raise EmulatorError("the emulator does not start") from None
            time.sleep(0.05)
            continue
        try:
            if running():
                return False
            options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if paths.WINDOWS
                       else {"start_new_session": True})
            errors = paths.HOME / "device-errors.txt"
            with open(errors, "wb") as err:
                process = subprocess.Popen([sys.executable, "-m", "shuffy_emulator.device"], cwd=paths.PACKAGE.parent,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, **options)
            while not running():
                if process.poll() is not None or time.monotonic() - began > 30:
                    raise EmulatorError("the emulator does not start: " + errors.read_text(errors="replace")[-500:])
                time.sleep(0.03)
            return True
        finally:
            lock.unlink(missing_ok=True)
    return False


class Client:
    def __init__(self):
        self._sock = connect({"op": "status"})
        if not self._sock:
            raise EmulatorError("the emulator is not running")
        self._in = self._sock.makefile("rb")
        self._answer()

    def _answer(self) -> dict:
        line = self._in.readline()
        if not line:
            raise EmulatorError("the emulator has ended")
        answer = json.loads(line)
        if "error" in answer:
            raise EmulatorError(answer["error"])
        return answer

    def ask(self, op: str, **more) -> dict:
        self._sock.sendall(json.dumps({"op": op, **more}).encode() + b"\n")
        return self._answer()

    def picture(self, after: int | None = None, timeout: float = 0) -> tuple[int, bytes, str]:
        """Number, pixels, state. With `after`: waits until the picture is another one than that number."""
        a = self.ask("picture", after=after, timeout=timeout)
        return a["number"], base64.b64decode(a["picture"]), a["state"]

    def close(self):
        self._in.close()
        self._sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
