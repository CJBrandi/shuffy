"""Starts apps on the device: locked in by systemd, each time as a new service with a made-up user.

An app sees its own folder, what it saved, shuffy's library and, with the permission, the shared
folder. It has no way to the pins, to
Bluetooth, to other apps' data, to passwords or to the shuffy command, whatever it asks for in
shuffy.toml. Music, volume and Wi-Fi go through the core, which looks at the permissions itself.
"""

import itertools
import os
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .. import config
from ..manifest import Manifest
from ..store import APPS_DATA
from .runner import LOG_LINES, PACKAGE_ROOT, ProcessRunner, files_env

PROC = Path("/proc")
STOP_S = 5.0        # killing takes a moment, not seconds. This only keeps the core from waiting for ever

ALWAYS = [
    "DynamicUser=yes", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "UMask=0077",
    "ProtectSystem=strict", "ProtectHome=yes", "PrivateTmp=yes", "PrivateDevices=yes",
    "ProtectProc=invisible", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectKernelLogs=yes", "ProtectControlGroups=yes",
    "ProtectClock=yes", "ProtectHostname=yes", "RestrictNamespaces=yes", "RestrictRealtime=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes",
    "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK",      # not AF_BLUETOOTH
    "SystemCallFilter=@system-service", "SystemCallErrorNumber=EPERM", "SystemCallArchitectures=native",
    "MemoryMax=350M", "MemorySwapMax=0", "TasksMax=128", "OOMScoreAdjust=500",
    "KillSignal=SIGKILL",       # by then it had its moment to save
]
HIDDEN = ["/run/dbus", "/run/systemd/private", "/run/systemd/io.systemd.Manager", "/boot/firmware", "/var/lib/shuffy-setup", "/var/lib/cloud", "/run/cloud-init"]


def properties(app: Manifest) -> list[str]:
    """The settings for systemd."""
    hidden, more = list(HIDDEN), [f"StateDirectory={APPS_DATA.name}/{app.id}"]
    shared = (config.SHARED_DIR, config.MUSIC_DIR)
    if not {"files", "files-write"} & set(app.permissions):
        hidden += shared
    if "files-write" in app.permissions:
        # after ALWAYS: what the app makes must be readable for MPD, and changeable for who comes by SSH
        more += ["ReadWritePaths=" + " ".join(f"-{p}" for p in shared), f"SupplementaryGroups={config.FILES_GROUP}", "UMask=0002"]
    # MPD listens on this device only. For music there is a permission, so "network" must not be a way to it
    more.append("IPAddressDeny=localhost" if "network" in app.permissions else "PrivateNetwork=yes")
    return [*ALWAYS, *more, "InaccessiblePaths=" + " ".join(f"-{p}" for p in hidden)]


class SandboxRunner(ProcessRunner):
    def __init__(self, data_root: Path = APPS_DATA, on_line: Callable[[str], None] | None = None, clean: bool = True):
        """`clean`: end what a crashed core has left behind."""
        super().__init__(data_root, on_line)
        self._numbers = itertools.count(1)
        self.unit = ""
        if clean:
            self._stop("shuffy-app-*.service")

    def start(self, manifest: Manifest, socket_path: Path):
        self.kill()
        log = self._log = deque(maxlen=LOG_LINES)
        # a new name each time: systemd may not have forgotten the last one yet
        self.unit = f"shuffy-app-{os.getpid()}-{next(self._numbers)}.service"
        folder = manifest.folder.resolve()
        program = folder / manifest.run
        data = self.data_root / manifest.id
        env = {"SHUFFY_SOCKET": socket_path, "SHUFFY_DATA": data, "HOME": data, "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1",
               "PYTHONPATH": os.pathsep.join(str(p) for p in (PACKAGE_ROOT, manifest.packages) if p),
               **files_env(manifest.permissions, config.SHARED_DIR, config.MUSIC_DIR)}
        process = subprocess.Popen(
            ["systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec", "--expand-environment=no", f"--unit={self.unit}",
             f"--description={manifest.id}", f"--working-directory={folder}", *(f"--property={p}" for p in properties(manifest)),
             *(f"--setenv={k}={v}" for k, v in env.items()), "--",
             *([sys.executable, str(program)] if program.suffix == ".py" else [str(program)])],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        self._process = process
        threading.Thread(target=self._read, args=(process, log), daemon=True).start()
        threading.Thread(target=self._wait, args=(process,), daemon=True).start()

    def owns(self, pid: int) -> bool:
        if self._process is None:
            return False
        try:
            group = (PROC / str(pid) / "cgroup").read_text().strip()
        except OSError:
            return False
        ours = f"0::/system.slice/{self.unit}"
        return group == ours or group.startswith(ours + "/")

    def kill(self):
        process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:      # else systemd has ended everything that belonged to it
            process.kill()              # it only waits for the app
            process.wait()
            self._stop(self.unit)

    def _stop(self, unit: str):
        try:
            subprocess.run(["systemctl", "stop", unit], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=STOP_S)
        except (OSError, subprocess.TimeoutExpired):
            pass
