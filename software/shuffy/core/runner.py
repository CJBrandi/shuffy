"""Starts and stops one app as an ordinary process. The simulator and the emulator use this one.

On the device sandbox.py takes its place: the same methods, but systemd locks the app in.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from ..manifest import Manifest

LOG_LINES = 200
LINE_BYTES = 4096
PACKAGE_ROOT = str(Path(__file__).resolve().parents[2])


class ProcessRunner:
    def __init__(self, data_root: Path, on_line: Callable[[str], None] | None = None):
        self.data_root = Path(data_root)
        self.on_exit: Callable[[], None] = lambda: None     # called from another thread
        self._on_line = on_line
        self._process: subprocess.Popen | None = None
        self._log: deque[str] = deque(maxlen=LOG_LINES)

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process else None

    def start(self, manifest: Manifest, socket_path: Path):
        """Raises OSError if the program cannot be started."""
        self.kill()
        log = self._log = deque(maxlen=LOG_LINES)
        folder = manifest.folder.resolve()
        program = folder / manifest.run
        data = self.data_root / manifest.id
        data.mkdir(parents=True, exist_ok=True)
        # shuffy's own library first, so that no app can bring another one
        path = os.pathsep.join(str(p) for p in (PACKAGE_ROOT, manifest.packages, os.environ.get("PYTHONPATH")) if p)
        process = subprocess.Popen(
            [sys.executable, str(program)] if program.suffix == ".py" else [str(program)],
            cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True,         # a group of its own, so that its children can be stopped with it
            env={**os.environ, "SHUFFY_SOCKET": str(socket_path), "SHUFFY_DATA": str(data.resolve()),
                 "PYTHONUNBUFFERED": "1", "PYTHONPATH": path})
        self._process = process
        threading.Thread(target=self._read, args=(process, log), daemon=True).start()
        threading.Thread(target=self._wait, args=(process,), daemon=True).start()

    def _read(self, process, log):
        with process.stdout as output:
            for raw in iter(lambda: output.readline(LINE_BYTES), b""):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                log.append(line)
                if self._on_line:
                    self._on_line(line)

    def _wait(self, process):
        process.wait()
        self.on_exit()

    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def exit_code(self) -> int | None:
        return self._process.poll() if self._process else None

    def owns(self, pid: int) -> bool:
        """Does this process belong to the running app?"""
        try:
            return self._process is not None and os.getpgid(pid) == self._process.pid
        except OSError:
            return False

    def kill(self):
        """Stop the app and everything it started. Returns when they are gone."""
        process, self._process = self._process, None
        if process is None:
            return
        end = time.monotonic() + 1.0
        while True:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):   # Mac says "not permitted" for a group that is already dead
                break
            process.poll()
            if time.monotonic() > end:
                break
            time.sleep(0.005)
        process.wait()

    def log(self) -> list[str]:
        return list(self._log)
