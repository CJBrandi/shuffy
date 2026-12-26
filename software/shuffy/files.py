"""The shared folder: what app.files does, and what the core's file picker opens.

Paths are relative to the folder. Every part of a path is opened from the one before it and may
not be a link, so nothing leads outside, also while somebody else changes the folder. A file is
written beside its name and takes that name only when it is complete.
"""

import errno
import io
import os
import secrets
import stat
from pathlib import Path
from typing import NamedTuple

PART = ".shuffy-part-"      # how a file is named while it is written
OUTSIDE = "That is not in the shared folder"
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class FilesError(Exception):
    """It did not work. The text is short and fit for the screen."""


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

    def _folder(self, parts: list[str]) -> int:
        """The open folder these names lead to."""
        root = self._root
        if self._music and parts[:1] == ["music"]:
            root, parts = self._music, parts[1:]
        try:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        except OSError:
            raise FilesError("There is no shared folder") from None
        try:
            for name in parts:
                inner = os.open(name, _FOLDER, dir_fd=fd)
                os.close(fd)
                fd = inner
        except OSError as exc:
            os.close(fd)
            raise _why(exc) from None
        return fd

    def list(self, folder: str = "") -> list[Entry]:
        """What is in a folder, folders first. Links, and names that begin with a dot, are left out."""
        parts = self._parts(folder)
        fd = self._folder(parts)
        out = []
        try:
            for name in os.listdir(fd):
                if name.startswith("."):
                    continue
                try:
                    name.encode("utf-8")
                    found = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except (OSError, UnicodeError):
                    continue
                if stat.S_ISDIR(found.st_mode):
                    out.append(Entry(name, 0, True))
                elif stat.S_ISREG(found.st_mode):
                    out.append(Entry(name, found.st_size, False))
        except OSError as exc:
            raise _why(exc) from None
        finally:
            os.close(fd)
        if not parts and self._music and self._music.is_dir():
            out = [e for e in out if e.name != "music"] + [Entry("music", 0, True)]
        return sorted(out, key=lambda e: (not e.is_folder, e.name.lower(), e.name))

    def open(self, path: str, mode: str = "rb"):
        """An ordinary file object. "rb" or "r" reads. "wb" or "w" writes a new file, which appears under
        its name when it is closed; leaving a `with` block through an exception throws it away."""
        if mode not in ("rb", "r", "wb", "w"):
            raise FilesError('The mode is "rb" or "wb"')
        writing = "w" in mode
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
                out = _Writer(handed, parts[-1])
                return _Text(out, encoding="utf-8") if mode == "w" else out
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                raise FilesError("That is not a file")
            return open(fd, mode, encoding=None if "b" in mode else "utf-8")
        except OSError as exc:
            raise _why(exc) from None
        finally:
            if folder is not None:
                os.close(folder)

    def free(self) -> int:
        """Free bytes."""
        try:
            found = os.statvfs(self._root)
        except OSError:
            raise FilesError("There is no shared folder") from None
        return found.f_bavail * found.f_frsize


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

    def __init__(self, folder: int, name: str):
        self._folder, self._name, self._file = folder, name, None
        self._part = PART + secrets.token_hex(8)
        try:
            try:
                if not stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode):
                    raise FilesError("That is not a file")
            except FileNotFoundError:
                pass
            fd = os.open(self._part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o664, dir_fd=folder)
        except BaseException:
            os.close(folder)
            raise
        os.fchmod(fd, 0o664)        # MPD and who comes by SSH must be able to read it
        self._file = open(fd, "wb")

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
            self._file.flush()
            os.fsync(self._file.fileno())
            self._file.close()
            os.replace(self._part, self._name, src_dir_fd=self._folder, dst_dir_fd=self._folder)
        except OSError as exc:
            self.discard()
            raise _why(exc) from None
        try:
            os.fsync(self._folder)
        except OSError:
            pass
        self._done()

    def discard(self):
        """Throw it away."""
        if self.closed:
            return
        try:
            self._file.close()
        except OSError:
            pass
        try:
            os.unlink(self._part, dir_fd=self._folder)
        except OSError:
            pass
        self._done()

    def _done(self):
        os.close(self._folder)
        super().close()     # calls flush(), which sees that the file is closed

    def __exit__(self, kind, value, trace):
        self.discard() if kind else self.close()

    def __del__(self):
        if self._file is not None:
            self.discard()


def clean(*folders: Path):
    """Remove what was half written when an app was stopped. Only while no app runs."""
    for folder in folders:
        for place, _, names in os.walk(folder):
            for name in names:
                if name.startswith(PART):
                    try:
                        os.unlink(os.path.join(place, name))
                    except OSError:
                        pass
