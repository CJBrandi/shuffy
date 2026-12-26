"""What Windows lacks. See sitecustomize.py."""

import contextlib
import os
import signal
import socket
import struct
import subprocess
import sys

UNIX = 1
PEERCRED = 17
DONTWAIT = 0x40
_WINDOWS = sys.platform == "win32"
_Base = socket.socket


class Socket(_Base):
    """AF_UNIX as a local TCP socket. The path is a small file that holds the port and a secret."""

    def __init__(self, family=-1, type=-1, proto=-1, fileno=None):
        self._unix = family == UNIX and fileno is None
        self._path = self._peer = self._secret = None
        super().__init__(socket.AF_INET if self._unix else family, type, 0 if self._unix else proto, fileno)

    def bind(self, address):
        if not self._unix:
            return super().bind(address)
        if os.path.exists(address):
            raise OSError(98, "Address already in use")
        super().bind(("127.0.0.1", 0))
        self._secret = os.urandom(16)
        with open(address, "wb") as f:
            f.write(struct.pack("!H", super().getsockname()[1]) + self._secret)

    def connect(self, address):
        if not self._unix:
            return super().connect(address)
        with open(address, "rb") as f:
            content = f.read()
        super().connect(("127.0.0.1", struct.unpack("!H", content[:2])[0]))
        super().sendall(content[2:] + struct.pack("!I", os.getpid()))

    def accept(self):
        connection, address = super().accept()
        if not self._unix:
            return connection, address
        connection.settimeout(2)
        hello = b""
        with contextlib.suppress(OSError):
            while len(hello) < 20 and (more := connection.recv(20 - len(hello))):
                hello += more
        if hello[:16] != self._secret or len(hello) < 20:
            connection.close()
            raise ConnectionAbortedError("a stranger")
        connection.settimeout(None)
        connection._peer = struct.unpack("!I", hello[16:])[0]
        return connection, ""

    def getsockopt(self, level, option, size=0):
        if self._peer is None:
            return super().getsockopt(level, option, size) if size else super().getsockopt(level, option)
        if (level, option) == (socket.SOL_SOCKET, PEERCRED):
            return struct.pack("3i", self._peer, 0, 0)
        if (level, option) == (0, 2):               # the Mac's way to ask, when the layer is tested there
            return struct.pack("i", self._peer)
        return super().getsockopt(level, option, size) if size else super().getsockopt(level, option)

    def recv(self, size, flags=0):
        if not (_WINDOWS and flags & DONTWAIT):
            return super().recv(size, flags)
        before = self.gettimeout()
        self.setblocking(False)
        try:
            return super().recv(size, flags & ~DONTWAIT)
        finally:
            self.settimeout(before)

    def recvmsg(self, size, extra=0, flags=0):
        return self.recv(size, flags), [], 0, None


socket.socket = Socket
socket.AF_UNIX = UNIX
if hasattr(socket, "SCM_RIGHTS"):       # Windows cannot hand an open file to another program: no app sounds, no file picker
    del socket.SCM_RIGHTS
if not hasattr(socket, "CMSG_SPACE"):
    socket.CMSG_SPACE = lambda size: size
if _WINDOWS:
    socket.SO_PEERCRED = PEERCRED
    socket.MSG_DONTWAIT = DONTWAIT

# -- pipes: select() on Windows only knows sockets -------------------------------------
_pipes: dict[int, _Base] = {}
_real = {name: getattr(os, name) for name in ("pipe", "read", "write", "close")}
_set_blocking = getattr(os, "set_blocking", None)


def _pipe():
    if sys._getframe(1).f_globals.get("__name__") == "subprocess":      # hands its pipes to C. Not on Windows
        return _real["pipe"]()
    a, b = socket.socketpair()
    for s in (a, b):
        s.setblocking(True)
        _pipes[s.fileno()] = s
    return a.fileno(), b.fileno()


def _read(fd, size):
    return _pipes[fd].recv(size) if fd in _pipes else _real["read"](fd, size)


def _write(fd, data):
    return _pipes[fd].send(data) if fd in _pipes else _real["write"](fd, data)


def _close(fd):
    if fd in _pipes:
        return _pipes.pop(fd).close()
    return _real["close"](fd)


def _blocking(fd, on):
    if fd in _pipes:
        return _pipes[fd].setblocking(on)
    return _set_blocking(fd, on)


os.pipe, os.read, os.write, os.close, os.set_blocking = _pipe, _read, _write, _close, _blocking

# -- a folder cannot be opened and synced on Windows ------------------------------------
if _WINDOWS:
    _open, _fsync = os.open, os.fsync
    _FOLDER = -7

    def _open_any(path, flags, *args, **kwargs):
        return _FOLDER if flags == os.O_RDONLY and os.path.isdir(path) else _open(path, flags, *args, **kwargs)

    def _close_any(fd):
        return None if fd == _FOLDER else _close(fd)

    os.open, os.close = _open_any, _close_any
    os.fsync = lambda fd: None if fd == _FOLDER else _fsync(fd)

# -- process groups ------------------------------------------------------------------------
if _WINDOWS:
    signal.SIGKILL = signal.SIGTERM
    _run = subprocess.run

    def _killpg(pid, sig):
        done = _run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode:
            raise ProcessLookupError(3, "No such process")

    os.killpg = _killpg
    os.getuid = os.geteuid = lambda: 0      # the service is root on the shuffy
    os.getpgid = lambda pid: pid        # the core only asks about programs it started itself

# -- file locks, and links to folders ------------------------------------------------------
if _WINDOWS:
    import _winapi
    import msvcrt
    import pathlib
    import types

    fcntl = types.ModuleType("fcntl")
    fcntl.LOCK_SH, fcntl.LOCK_EX, fcntl.LOCK_NB, fcntl.LOCK_UN = 1, 2, 4, 8

    def _flock(file, how):
        """Locks one byte far behind the end, so that the file can still be read and written."""
        fd = file if isinstance(file, int) else file.fileno()
        at = os.lseek(fd, 0, os.SEEK_CUR)
        os.lseek(fd, 0x7FFF0000, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK if how & 8 else msvcrt.LK_NBLCK if how & 4 else msvcrt.LK_LOCK, 1)
        except OSError:
            if not how & 8:
                raise BlockingIOError(11, "Resource temporarily unavailable") from None
        finally:
            os.lseek(fd, at, os.SEEK_SET)

    fcntl.flock = _flock
    sys.modules["fcntl"] = fcntl
    os.sync = lambda: None

    # A real link needs special rights on Windows. A junction does not, and is the same for a folder
    _symlink, _islink, _replace = os.symlink, os.path.islink, os.replace

    def _link(target, link, target_is_directory=False, *, dir_fd=None):
        folder = os.path.join(os.path.dirname(os.path.abspath(link)), target)
        if not os.path.isdir(folder):
            return _symlink(target, link, target_is_directory)
        if os.path.lexists(link):
            raise FileExistsError(17, "File exists", str(link))
        _winapi.CreateJunction(os.path.normpath(folder), os.path.abspath(link))

    def _is_link(path):
        return _islink(path) or os.path.isjunction(path)

    def _replace_any(source, target, **kwargs):
        if _is_link(source) and _is_link(target):       # Windows puts nothing in the place of a folder
            os.unlink(target)
        return _replace(source, target, **kwargs)

    os.symlink, os.path.islink, os.replace = _link, _is_link, _replace_any
    pathlib.Path.is_symlink = lambda self: _is_link(self)
