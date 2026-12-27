"""Loaded by every Python the firmware starts, itself and its apps.

-  As slow as on the Pi, if asked for: pi_pace.py.
0. Programs of the Pi, such as amixer, are the emulator's. No internet and a full card, if asked for.
1. MPD is at the emulator's port, not at 6600: a real MPD on this computer is left alone.
2. The device's own folders, like /var/lib/shuffy, are on the emulated card and in its memory.
3. A Mac allows 103 letters for the path of a Unix socket. On the real shuffy these paths are short,
   here they depend on where the emulator's folder is. A long one gets a short stand-in.
4. On Windows, Python lacks some of what Linux has. This supplies just enough of it:
   Unix sockets, pipes that select() can wait for, process groups, file locks, links to folders.
   SHUFFY_EMU_LAYER=1 switches that on elsewhere, for tests.
"""

import os
import socket
import sys

if "SHUFFY_EMU_SLOW" in os.environ:
    import pi_pace

    _pace = pi_pace.slow_down(float(os.environ["SHUFFY_EMU_SLOW"]), os.path.join(os.environ["SHUFFY_EMU_RUN"], "memory", str(os.getpid())))

    class _Paced(socket.socket):
        """What a program sends must not be earlier than on the Pi."""

        def send(self, *args):
            _pace.settle()
            return super().send(*args)

        def sendall(self, *args):
            _pace.settle()
            return super().sendall(*args)

    socket.socket = _Paced

if "SHUFFY_EMU_MPD" in os.environ:
    _create = socket.create_connection
    _connect = socket.socket.connect

    def _where(address):
        if isinstance(address, tuple) and len(address) >= 2 and address[1] == 6600 and address[0] in ("127.0.0.1", "localhost", "::1"):
            return ("127.0.0.1", int(os.environ["SHUFFY_EMU_MPD"]))
        return address

    def create_connection(address, *args, **kwargs):
        return _create(_where(address), *args, **kwargs)

    class _Routed(socket.socket):
        def connect(self, address):
            return super().connect(_where(address))

    socket.create_connection = create_connection
    socket.socket = _Routed

if "SHUFFY_EMU_CARD" in os.environ:
    import builtins
    import io
    import pathlib
    import shutil

    _HERE = {"/run/shuffy": os.path.join(os.environ["SHUFFY_EMU_RUN"], "shuffy"), "/opt/shuffy": os.environ["SHUFFY_EMU_ROOT"],
             # there is none on the card: without this, the firmware would find the one of a computer with Linux
             "/run/systemd/system": os.path.join(os.environ["SHUFFY_EMU_RUN"], "systemd", "system")}
    for _place in ("/etc/shuffy-device", "/etc/hostname", "/etc/os-release", "/etc/asound.conf", "/etc/mpd.conf",
                   "/var/lib/shuffy", "/var/lib/mpd", "/var/tmp", "/srv/music", "/srv/shuffy", "/boot/firmware"):
        _HERE[_place] = os.path.join(os.environ["SHUFFY_EMU_CARD"], *_place.split("/")[1:])

    def on_card(path):
        """Where a file of the device really is on this computer."""
        text = path if isinstance(path, str) else ""
        if text.startswith("/"):
            for place, here in _HERE.items():
                if text == place or text.startswith(place + "/"):
                    return os.path.normpath(here + text[len(place):])
        return path

    def _first(args):
        return (on_card(args[0]), *args[1:]) if args else args

    if sys.version_info >= (3, 12):
        _init = pathlib.Path.__init__
        pathlib.Path.__init__ = lambda self, *args, **kwargs: _init(self, *_first(args), **kwargs)
    else:
        _parts = pathlib.Path._from_parts.__func__
        pathlib.Path._from_parts = classmethod(lambda cls, args: _parts(cls, _first(tuple(args))))
    _open, _os_open, _mkdir = builtins.open, os.open, os.mkdir
    _FULL = os.path.join(os.environ["SHUFFY_EMU_FLAGS"], "full")

    def _room(path):
        """`emu break card`: nothing new can be written to it."""
        if isinstance(path, (str, os.PathLike)) and os.path.exists(_FULL) and os.path.abspath(path).startswith(os.environ["SHUFFY_EMU_CARD"]):
            raise OSError(28, "No space left on device", os.fspath(path))

    def _open_file(file, mode="r", *args, **kwargs):
        file = on_card(file)
        if set(mode) & set("wax+"):
            _room(file)
        return _open(file, mode, *args, **kwargs)

    def _open_low(path, flags, *args, **kwargs):
        if flags & os.O_CREAT:
            _room(path)
        return _os_open(path, flags, *args, **kwargs)

    def _make_folder(path, *args, **kwargs):
        if not os.path.isdir(path):
            _room(path)
        return _mkdir(path, *args, **kwargs)

    def _disk_usage(path):
        """A card of 32 GB with 4 GB of Linux on it, and what the emulator's one really holds."""
        used = 4_000_000_000 + sum(os.path.getsize(os.path.join(place, f)) for place, _, files in os.walk(os.environ["SHUFFY_EMU_CARD"])
                                   for f in files if os.path.isfile(os.path.join(place, f)))
        total = 31_000_000_000
        return shutil._ntuple_diskusage(total, *((total, 0) if os.path.exists(_FULL) else (used, total - used)))

    builtins.open = io.open = _open_file
    os.open, os.mkdir, shutil.disk_usage = _open_low, _make_folder, _disk_usage

if "SHUFFY_EMU" in os.environ and hasattr(socket, "SCM_CREDS"):     # a Mac has it, Linux does not: D-Bus logs in without it
    del socket.SCM_CREDS

if "SHUFFY_EMU_FLAGS" in os.environ:
    import subprocess

    _OFFLINE = os.path.join(os.environ["SHUFFY_EMU_FLAGS"], "offline")
    _LOCAL = ("127.", "localhost", "::1", "0.0.0.0")
    _COMMAND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "command.py")
    COMMANDS = {"systemctl", "pinctrl", "raspi-gpio", "hostnamectl", "timedatectl", "nmcli", "bluetoothctl", "aplay", "amixer", "alsactl",
                "reboot", "poweroff"}
    _look_up = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if host and not str(host).startswith(_LOCAL) and os.path.exists(_OFFLINE):
            raise socket.gaierror(-3, "Temporary failure in name resolution")
        return _look_up(host, *args, **kwargs)

    class _Popen(subprocess.Popen):
        """The Pi's own programs are the emulator's."""

        def __init__(self, args, *rest, **options):
            words = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args)
            name = os.path.basename(os.fsdecode(words[0]))
            if not options.get("shell") and name in COMMANDS:
                args = [sys.executable, "-I", "-S", _COMMAND, name, *(os.fsdecode(w) for w in words[1:])]
            elif os.path.exists(_OFFLINE) and "-I" in words:        # a Python that does not load this file, such as pip
                options["env"] = {**(options.get("env") or os.environ), "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}
            super().__init__(args, *rest, **options)

    socket.getaddrinfo = getaddrinfo
    subprocess.Popen = _Popen

_LAYER = sys.platform == "win32" or os.environ.get("SHUFFY_EMU_LAYER")
if os.environ.get("SHUFFY_EMU") and not _LAYER:
    import hashlib
    import tempfile

    def _short(address) -> str:
        """The same short path for the same long one, in a folder only this user can open."""
        folder = os.path.join(tempfile.gettempdir(), f"shuffy-emu-{os.getuid()}")
        os.makedirs(folder, 0o700, exist_ok=True)
        about = os.lstat(folder)
        if about.st_uid != os.getuid() or about.st_mode & 0o77:
            raise PermissionError(1, "Somebody else can open this folder", folder)
        return os.path.join(folder, hashlib.sha256(os.path.abspath(address).encode()).hexdigest()[:16])

    class _Long(socket.socket):
        def _place(self, address):
            long = self.family == socket.AF_UNIX and isinstance(address, str) and len(os.fsencode(address)) > 103
            return _short(address) if long else address

        def bind(self, address):
            place = self._place(address)
            if place != address:
                os.symlink(place, address)      # what the firmware sees: it can chmod and delete it
                try:
                    os.unlink(place)            # left by one that was cut off
                except FileNotFoundError:
                    pass
            return super().bind(place)

        def connect(self, address):
            place = self._place(address)
            if place != address and not os.path.lexists(address):
                raise FileNotFoundError(2, "No such file or directory")
            return super().connect(place)

    socket.socket = _Long

if os.environ.get("SHUFFY_EMU") and _LAYER:
    import unixlike  # noqa: F401
