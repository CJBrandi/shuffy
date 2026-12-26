"""How the `shuffy` command talks to a shuffy that is running.

One line of JSON each way through a socket that only its owner can open:
    {"do": "apps_changed" | "run" | "logs" | "status", "app": "..."}
    {"ok": true, ...}  or  {"ok": false, "error": "one line for the user"}

Apps have a socket of their own and are turned away here.
"""

import json
import logging
import os
import shutil
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..manifest import Manifest, choose
from ..store import DEVICE
from .core import CLOSE_S, Core, peer_pid

log = logging.getLogger("shuffy")

SILENCE_S = 2.0         # a client that is slower is dropped
ANSWER_S = 5.0          # longest time the core may take, on top of what an app gets to save
MAX_LINE = 4096
MAX_CLIENTS = 8         # more than that wait


def command_path(root: Path) -> Path:
    """`root`: where the installed apps are."""
    if DEVICE.exists() and Path(root) == Path("/var/lib/shuffy"):
        return Path("/run/shuffy/command.sock")     # in the memory, so that nothing is left after a power cut
    return Path(root) / "command.sock"


def ask(path: Path, do: str, app: str | None = None) -> dict | None:
    """None if no shuffy is running."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(CLOSE_S + 2 * ANSWER_S)
        try:
            s.connect(str(path))
        except PermissionError:
            return {"ok": False, "error": "No right to talk to shuffy. Run it with sudo"}
        except OSError:
            return None
        try:
            s.sendall(json.dumps({"do": do, "app": app}).encode() + b"\n")
            with s.makefile("rb") as answer:
                return json.loads(answer.readline())
        except (OSError, ValueError):
            return {"ok": False, "error": "shuffy does not answer"}


class _Refused(Exception):
    """The text goes back to the user."""


class CommandServer:
    def __init__(self, path: Path, core: Core, runner, reload: Callable[[], list[Manifest]], group: str | None = None):
        """`reload` gets the apps as they are now. It is called in another thread than the core.
        `group`: its members may use the command too, not only the owner."""
        self._group = group
        self._path, self._core, self._runner, self._reload = Path(path), core, runner, reload
        self._listener: socket.socket | None = None
        self._places = threading.Semaphore(MAX_CLIENTS)
        self._changing = threading.Lock()

    def start(self):
        """Raises OSError if there is one already, or if the path is too long for this system."""
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(SILENCE_S)
            try:
                s.connect(str(self._path))
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            else:
                raise OSError("another shuffy is running already")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.unlink(missing_ok=True)      # left by one that crashed
        listener = socket.socket(socket.AF_UNIX)
        try:
            listener.bind(str(self._path))
            self._path.chmod(0o600)             # nobody can connect before listen()
            if self._group:
                try:
                    shutil.chown(self._path, group=self._group)
                    self._path.chmod(0o660)
                except (LookupError, OSError):
                    log.warning("no group %s: the shuffy command needs sudo", self._group)
            listener.listen()
        except BaseException:
            listener.close()
            raise
        self._listener = listener
        threading.Thread(target=self._accept, daemon=True).start()

    def stop(self):
        if self._listener is not None:
            self._path.unlink(missing_ok=True)
            try:
                self._listener.shutdown(socket.SHUT_RDWR)       # wakes accept() on Linux, close() does on a Mac
            except OSError:
                pass
            self._listener.close()
            self._listener = None

    def _accept(self):
        listener = self._listener
        while listener is not None:
            self._places.acquire()
            try:
                client, _ = listener.accept()
            except OSError:
                return      # stopped
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket):
        try:
            with client:
                if self._runner.owns(peer_pid(client)):
                    log.warning("command refused: it came from an app")
                    return
                line = self._line(client)
                if line is None:
                    return
                try:
                    answer = {"ok": True, **self._do(line)}
                except (_Refused, ValueError, TypeError, KeyError, RecursionError) as exc:
                    known = isinstance(exc, _Refused)
                    answer = {"ok": False, "error": str(exc) if known else "shuffy did not understand that"}
                client.settimeout(SILENCE_S)
                client.sendall(json.dumps(answer).encode() + b"\n")
        except OSError:
            pass        # it did not wait for the answer
        finally:
            self._places.release()

    def _line(self, client: socket.socket) -> bytes | None:
        data, end = b"", time.monotonic() + SILENCE_S
        while b"\n" not in data:
            left = end - time.monotonic()
            if left <= 0 or len(data) > MAX_LINE:
                return None
            client.settimeout(left)
            block = client.recv(MAX_LINE)
            if not block:
                return None
            data += block
        return data[:data.index(b"\n")]

    def _on_core(self, fn: Callable[[Callable[[dict], None]], None], app_ends_s: float = 0.0) -> dict:
        """Run fn(answer) on the core's thread and wait until it has called answer()."""
        ready, out = threading.Event(), []

        def answer(value):
            out.append(value)
            ready.set()

        def run():
            try:
                fn(answer)
            except _Refused as exc:
                answer(exc)
        self._core.post(run)
        if not ready.wait(ANSWER_S + app_ends_s):
            raise _Refused("shuffy does not answer")
        if isinstance(out[0], Exception):
            raise out[0]
        return out[0]

    def _app(self, name: str) -> Manifest:
        try:
            return choose(name, self._core.apps, f"There is no app {json.dumps(name[:60], ensure_ascii=False)} here")
        except ValueError as exc:
            raise _Refused(str(exc)) from None

    def _apps_changed(self) -> dict:
        with self._changing:        # so that of two changes the newer one also comes last
            apps = self._reload()
            return self._on_core(lambda answer: self._core.set_apps(apps, lambda: answer({})), app_ends_s=CLOSE_S)

    def tell(self):
        """The same for an installer in this program, from any thread but the core's."""
        try:
            self._apps_changed()
        except _Refused as exc:
            log.warning("the menu may be old: %s", exc)

    def _do(self, line: bytes) -> dict:
        message = json.loads(line)
        do, name = message["do"], message.get("app")
        if name is not None and not isinstance(name, str):
            raise ValueError

        def run(answer):
            app = self._app(name)
            core.launch(app.id)
            answer({"name": app.name})

        def logs(answer):
            last = core.last
            if name is not None and (app := self._app(name)) and (last is None or app.id != last.id):
                raise _Refused(f"{app.name} was not the last app that ran, so there is nothing to show")
            answer({"name": last and last.name, "lines": self._runner.log() if last else []})

        def status(answer):
            answer({"open": core.front and core.front.name, "apps": len(core.apps)})

        core = self._core
        if do == "apps_changed":
            return self._apps_changed()
        if do == "run" and name is not None:
            return self._on_core(run)
        if do == "logs":
            return self._on_core(logs)
        if do == "status":
            return self._on_core(status)
        raise ValueError
