"""The shared folder: what app.files does, and what the core's file picker opens.

Paths are relative to the folder. Every part of a path is opened from the one before it and may
not be a link, so nothing leads outside, also while somebody else changes the folder. A file is
written beside its name and takes that name only when it is complete.

Windows, where only the emulator runs, cannot open a folder: _PathFolder does the same there with
paths, and looks for links before each step instead.
"""

import contextlib
import errno
import io
import os
import secrets
import shutil
import stat
from pathlib import Path
from typing import NamedTuple

try:
    import fcntl
except ImportError:     # Windows without the emulator
    fcntl = None

PART = ".shuffy-part-"      # how a file is named while it is written
OUTSIDE = "That is not in the shared folder"
BINARY = getattr(os, "O_BINARY", 0)     # Windows would change the line ends
READ = os.O_RDONLY | BINARY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)      # a pipe must not hang
CREATE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY


class FilesError(Exception):
    """It did not work. The text is short and fit for the screen."""


class FileTaken(FilesError):
    """Mode "xb": something has that name already."""

    def __init__(self):
        super().__init__("That name is taken")


class Entry(NamedTuple):
    name: str
    size: int
    is_folder: bool


def _why(exc: OSError) -> FilesError:
    return FilesError({errno.ENOENT: "That file is gone", errno.ENOSPC: "The card is full", errno.EDQUOT: "The card is full",
                       errno.ELOOP: OUTSIDE, errno.ENOTDIR: "That is not a folder", errno.EISDIR: "That is a folder",
                       errno.EACCES: "shuffy may not do that", errno.EPERM: "shuffy may not do that",
                       errno.EROFS: "shuffy may not do that", errno.ENAMETOOLONG: "The name is too long"}
                      .get(exc.errno, "That file does not work"))


class _FdFolder:
    """An open folder. What it is asked for is always directly inside, wherever its path leads by now."""

    def __init__(self, path, inside: int | None = None):
        flags = os.O_RDONLY | os.O_DIRECTORY | (0 if inside is None else os.O_NOFOLLOW)
        self._fd = os.open(path, flags, dir_fd=inside)

    def folder(self, name: str) -> "_FdFolder":
        return _FdFolder(name, self._fd)

    def names(self) -> list[str]:
        return os.listdir(self._fd)

    def stat(self, name: str) -> os.stat_result:
        return os.stat(name, dir_fd=self._fd, follow_symlinks=False)

    def open(self, name: str, flags: int) -> int:
        return os.open(name, flags, 0o664, dir_fd=self._fd)

    def replace(self, old: str, new: str):
        os.replace(old, new, src_dir_fd=self._fd, dst_dir_fd=self._fd)

    def rename_new(self, old: str, new: str):
        """FileExistsError if there is something of that name."""
        try:
            os.link(old, new, src_dir_fd=self._fd, dst_dir_fd=self._fd, follow_symlinks=False)
        except FileExistsError:
            raise
        except OSError:         # a card without links, such as exFAT
            try:
                self.stat(new)
            except FileNotFoundError:
                self.replace(old, new)
                return
            raise FileExistsError(errno.EEXIST, "File exists") from None
        self.unlink(old)

    def unlink(self, name: str):
        os.unlink(name, dir_fd=self._fd)

    def sync(self):
        os.fsync(self._fd)

    def close(self):
        os.close(self._fd)


class _PathFolder:
    def __init__(self, path):
        self._path = os.fspath(path)
        if not os.path.isdir(self._path):
            raise NotADirectoryError(errno.ENOTDIR, "Not a directory")

    def _at(self, name: str) -> str:
        if "\\" in name or ":" in name:         # Windows would read them as a way to another place
            raise OSError(errno.ELOOP, "Outside")
        return os.path.join(self._path, name)

    def folder(self, name: str) -> "_PathFolder":
        path = self._at(name)
        if os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path):
            raise OSError(errno.ELOOP, "A link")
        os.stat(path)       # says so if it is not there
        return _PathFolder(path)

    def names(self) -> list[str]:
        return os.listdir(self._path)

    def stat(self, name: str) -> os.stat_result:
        return os.lstat(self._at(name))

    def open(self, name: str, flags: int) -> int:
        path = self._at(name)
        if os.path.islink(path):
            raise OSError(errno.ELOOP, "A link")
        if os.path.isdir(path):
            raise IsADirectoryError(errno.EISDIR, "Is a directory")
        return os.open(path, flags, 0o664)

    def replace(self, old: str, new: str):
        os.replace(self._at(old), self._at(new))

    def rename_new(self, old: str, new: str):
        if os.path.lexists(self._at(new)):
            raise FileExistsError(errno.EEXIST, "File exists")
        os.rename(self._at(old), self._at(new))         # on Windows this never replaces

    def unlink(self, name: str):
        os.unlink(self._at(name))

    def sync(self):
        pass

    def close(self):
        pass


_Folder = _FdFolder if os.open in os.supports_dir_fd else _PathFolder


class Files:
    def __init__(self, root: Path, music: Path | None = None, write: bool = False):
        """`music`: where "music/..." really is, if not inside the folder."""
        self._root, self._music, self._write = Path(root), Path(music) if music else None, write

    def _parts(self, path: str) -> list[str]:
        if not isinstance(path, str) or "\0" in path or path.startswith("/"):
            raise FilesError(OUTSIDE)
        parts = [p for p in path.split("/") if p]
        if any(p in (".", "..") for p in parts):
            raise FilesError(OUTSIDE)
        return parts

    def _folder(self, parts: list[str]):
        """The open folder these names lead to."""
        root = self._root
        if self._music and parts[:1] == ["music"]:
            root, parts = self._music, parts[1:]
        try:
            at = _Folder(root)
        except OSError:
            raise FilesError("There is no shared folder") from None
        try:
            for name in parts:
                inner = at.folder(name)
                at.close()
                at = inner
        except OSError as exc:
            at.close()
            raise _why(exc) from None
        return at

    def list(self, folder: str = "") -> list[Entry]:
        """What is in a folder, folders first. Links, and names that begin with a dot, are left out."""
        parts = self._parts(folder)
        at = self._folder(parts)
        out = []
        try:
            for name in at.names():
                if name.startswith("."):
                    continue
                try:
                    name.encode("utf-8")
                    found = at.stat(name)
                except (OSError, UnicodeError):
                    continue
                if stat.S_ISDIR(found.st_mode):
                    out.append(Entry(name, 0, True))
                elif stat.S_ISREG(found.st_mode):
                    out.append(Entry(name, found.st_size, False))
        except OSError as exc:
            raise _why(exc) from None
        finally:
            at.close()
        if not parts and self._music and self._music.is_dir():
            out = [e for e in out if e.name != "music"] + [Entry("music", 0, True)]
        return sorted(out, key=lambda e: (not e.is_folder, e.name.lower(), e.name))

    def open(self, path: str, mode: str = "rb"):
        """An ordinary file object. "rb" or "r" reads. "wb" or "w" writes a new file, which appears under
        its name when it is closed; leaving a `with` block through an exception throws it away.
        "xb" is "wb" for a new file only: if the name is taken, now or when it is closed, FileTaken is
        raised. After the second, save_as(name) saves what was written under another name."""
        if mode not in ("rb", "r", "wb", "w", "xb"):
            raise FilesError('The mode is "rb", "wb" or "xb"')
        writing = mode[0] in "wx"
        if writing and not self._write:
            raise FilesError("This app needs the permission files-write")
        parts = self._parts(path)
        if not parts or (self._music and parts == ["music"]):
            raise FilesError("That is a folder")
        if writing and not self._music and parts[:-1] == ["music"]:
            try:
                os.mkdir(self._root / "music", 0o775)       # the one folder every shared folder has
            except OSError:
                pass        # it is there, or the next line says what is wrong
        folder = self._folder(parts[:-1])
        try:
            if writing:
                handed, folder = folder, None       # the writer closes it, also if it fails
                out = _Writer(handed, parts[-1], new=mode == "xb")
                return _Text(out, encoding="utf-8") if mode == "w" else out
            fd = folder.open(parts[-1], READ)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                raise FilesError("That is not a file")
            return open(fd, mode, encoding=None if "b" in mode else "utf-8")
        except OSError as exc:
            raise _why(exc) from None
        finally:
            if folder is not None:
                folder.close()

    def free(self) -> int:
        """Free bytes."""
        try:
            return shutil.disk_usage(self._root).free
        except OSError:
            raise FilesError("There is no shared folder") from None


class _Text(io.TextIOWrapper):
    """A _Writer for text. TextIOWrapper alone would save it in every case."""

    def __exit__(self, kind, value, trace):
        self.buffer.discard() if kind else self.close()

    def __del__(self):
        self.buffer.discard()


class _Writer(io.BufferedIOBase):
    """Only close() saves. A file that is dropped, or left through an exception, is thrown away.

    If the app is killed, the part stays until shuffy starts the next time (clean()).
    """

    def __init__(self, folder, name: str, new: bool = False):
        self._folder, self._name, self._new, self._file = folder, name, new, None
        try:
            try:
                there = folder.stat(name)
            except FileNotFoundError:
                pass
            else:
                if new:
                    raise FileTaken
                if not stat.S_ISREG(there.st_mode):
                    raise FilesError("That is not a file")
            while self._file is None:
                self._create()
        except BaseException:
            folder.close()
            raise

    def _create(self):
        """The lock tells clean() that somebody is writing."""
        self._part = PART + secrets.token_hex(8)
        file = open(self._folder.open(self._part, CREATE), "wb")
        with contextlib.suppress(OSError):          # a card that has no rights, or no locks
            if hasattr(os, "fchmod"):
                os.fchmod(file.fileno(), 0o664)     # MPD and who comes by SSH must be able to read it
            if fcntl:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if hasattr(os, "fchmod") and os.fstat(file.fileno()).st_nlink == 0:
            file.close()        # clean() was faster than the lock
            return
        self._file = file

    def writable(self):
        return True

    def seekable(self):
        return True

    def write(self, data):
        try:
            return self._file.write(data)
        except OSError as exc:
            self.discard()
            raise _why(exc) from None

    def seek(self, offset, whence=0):
        return self._file.seek(offset, whence)

    def tell(self):
        return self._file.tell()

    def flush(self):
        if self._file and not self._file.closed:
            try:
                self._file.flush()
            except OSError as exc:
                self.discard()
                raise _why(exc) from None

    def close(self):
        if self.closed:
            return
        try:
            if not self._file.closed:
                self._file.flush()
                os.fsync(self._file.fileno())
                self._file.close()
            (self._folder.rename_new if self._new else self._folder.replace)(self._part, self._name)
        except FileExistsError:
            raise FileTaken from None       # what was written is still there, for save_as()
        except OSError as exc:
            self.discard()
            raise _why(exc) from None
        with contextlib.suppress(OSError):
            self._folder.sync()
        self._done()

    def save_as(self, name: str):
        """After FileTaken: try another name in the same folder."""
        if self.closed or not self._file.closed:
            raise FilesError("There is nothing to save")
        if not name or name in (".", "..") or "/" in name or "\0" in name:
            raise FilesError(OUTSIDE)
        self._name = name
        self.close()

    def discard(self):
        """Throw it away."""
        if self.closed:
            return
        with contextlib.suppress(OSError):
            self._file.close()
        with contextlib.suppress(OSError):
            self._folder.unlink(self._part)
        self._done()

    def _done(self):
        self._folder.close()
        super().close()     # calls flush(), which sees that the file is closed

    def __exit__(self, kind, value, trace):
        try:
            if not kind:
                self.close()
        finally:
            self.discard()      # does nothing once it is saved

    def __del__(self):
        if self._file is not None:
            self.discard()


def clean(*folders: Path):
    """Remove what was half written when an app was stopped. What is being written has a lock, and stays."""
    for folder in folders:
        for place, _, names in os.walk(folder):
            for name in names:
                if name.startswith(PART):
                    with contextlib.suppress(OSError):
                        path = os.path.join(place, name)
                        with open(path, "rb") as file:
                            if fcntl:
                                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            if hasattr(os, "fchmod"):       # Windows cannot remove an open file
                                os.unlink(path)
                        if not hasattr(os, "fchmod"):
                            os.unlink(path)
