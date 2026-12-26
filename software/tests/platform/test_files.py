"""The shared folder: what an app can reach, and what a broken-off write leaves."""

import errno
import os

import pytest

import shuffy.files
from shuffy.files import Files, FilesError, FileTaken, clean


@pytest.fixture(params=["_FdFolder", "_PathFolder"], autouse=True)
def way(request, monkeypatch):
    """Both ways of getting at a folder, also the one for Windows."""
    monkeypatch.setattr(shuffy.files, "_Folder", getattr(shuffy.files, request.param))


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "shared" / "notes").mkdir(parents=True)
    (tmp_path / "shared" / "notes" / "a.txt").write_text("hello")
    (tmp_path / "secret.txt").write_text("secret")
    return tmp_path / "shared"


@pytest.fixture
def files(folder):
    return Files(folder, write=True)


def test_list(files, folder):
    (folder / ".hidden").write_text("x")
    assert [(e.name, e.size, e.is_folder) for e in files.list()] == [("notes", 0, True)]
    assert [(e.name, e.size, e.is_folder) for e in files.list("notes")] == [("a.txt", 5, False)]


def test_read_and_write(files, folder):
    with files.open("notes/a.txt") as f:
        assert f.read() == b"hello"
    with files.open("new.txt", "wb") as f:
        f.write(b"abc")
        assert not (folder / "new.txt").exists()       # not before it is closed
    assert (folder / "new.txt").read_bytes() == b"abc"
    assert (folder / "new.txt").stat().st_mode & 0o444 == 0o444       # MPD and SSH can read it
    with files.open("notes/a.txt", "w") as f:
        f.write("héllo")
    with files.open("notes/a.txt", "r") as f:
        assert f.read() == "héllo"
    assert files.free() > 0


@pytest.mark.parametrize("path", ["../secret.txt", "notes/../../secret.txt", "/etc/passwd", "a/\0b", "", ".", "notes/."])
def test_nothing_outside(files, path):
    for mode in ("rb", "wb"):
        with pytest.raises(FilesError):
            files.open(path, mode)


def test_links_are_refused(files, folder, tmp_path):
    os.symlink(tmp_path / "secret.txt", folder / "file-link")
    os.symlink(tmp_path, folder / "folder-link")
    for path in ("file-link", "folder-link/secret.txt"):
        with pytest.raises(FilesError):
            files.open(path)
        with pytest.raises(FilesError):
            files.open(path, "wb")
    with pytest.raises(FilesError):
        files.list("folder-link")
    assert [e.name for e in files.list()] == ["notes"]
    assert (tmp_path / "secret.txt").read_text() == "secret"


def test_a_pipe_does_not_hang(files, folder):
    os.mkfifo(folder / "pipe")
    with pytest.raises(FilesError):
        files.open("pipe")


def test_read_only(folder):
    files = Files(folder)
    with pytest.raises(FilesError, match="permission files-write"):
        files.open("x", "wb")


def test_a_broken_off_write_leaves_the_old_file(files, folder):
    with pytest.raises(KeyboardInterrupt):
        with files.open("notes/a.txt", "wb") as f:
            f.write(b"half")
            raise KeyboardInterrupt
    assert (folder / "notes" / "a.txt").read_text() == "hello"
    assert os.listdir(folder / "notes") == ["a.txt"]


def test_broken_off_text(files, folder):
    with pytest.raises(KeyboardInterrupt):
        with files.open("notes/a.txt", "w") as f:
            f.write("half")
            raise KeyboardInterrupt
    f = files.open("forgotten.txt", "w")
    f.write("x")
    del f
    assert (folder / "notes" / "a.txt").read_text() == "hello" and not (folder / "forgotten.txt").exists()


def test_a_forgotten_file_is_not_saved(files, folder):
    f = files.open("forgotten", "wb")
    f.write(b"x")
    del f
    assert not (folder / "forgotten").exists()


def test_a_full_disk(files, folder, monkeypatch):
    def full(fd):
        raise OSError(errno.ENOSPC, "full")

    with pytest.raises(FilesError, match="full"):
        with files.open("notes/a.txt", "wb") as f:
            f.write(b"new")
            monkeypatch.setattr(os, "fsync", full)
    monkeypatch.undo()
    assert (folder / "notes" / "a.txt").read_text() == "hello"
    assert os.listdir(folder / "notes") == ["a.txt"]


def test_music_is_another_folder(tmp_path, folder):
    music = tmp_path / "music"
    music.mkdir()
    os.symlink(music, folder / "music")        # for who comes by SSH
    files = Files(folder, music=music, write=True)
    with files.open("music/song.mp3", "wb") as f:
        f.write(b"la")
    assert (music / "song.mp3").read_bytes() == b"la"
    assert [(e.name, e.is_folder) for e in files.list()] == [("music", True), ("notes", True)]
    assert [e.name for e in files.list("music")] == ["song.mp3"]


def test_leftovers_are_removed_but_not_what_is_being_written(files, folder):
    (folder / "notes" / ".shuffy-part-old").write_text("half")
    with files.open("notes/x", "wb") as f:
        f.write(b"1")
        clean(folder)
    assert sorted(os.listdir(folder / "notes")) == ["a.txt", "x"]


def test_new_files_only(files, folder, tmp_path):
    os.symlink(tmp_path / "secret.txt", folder / "link")
    for name in ("notes/a.txt", "notes", "link"):
        with pytest.raises(FileTaken):
            files.open(name, "xb")
    with files.open("new", "xb") as f:
        f.write(b"mine")
        (folder / "new").write_text("came by SSH meanwhile")
        (folder / "new 2").write_text("this one too")
        for close in (f.close, lambda: f.save_as("new 2")):
            with pytest.raises(FileTaken):
                close()
        for outside in ("../x", "..", ""):
            with pytest.raises(FilesError):
                f.save_as(outside)
        f.save_as("new 3")
    assert {p.name: p.read_text() for p in folder.glob("*new*")} == {
        "new": "came by SSH meanwhile", "new 2": "this one too", "new 3": "mine"}
    assert not list(folder.glob(".*"))


def test_a_taken_name_leaves_nothing(files, folder):
    with pytest.raises(FileTaken):
        with files.open("new", "xb") as f:
            (folder / "new").write_text("theirs")
    assert (folder / "new").read_text() == "theirs" and not list(folder.glob(".*"))


def test_a_card_without_rights_and_links(files, folder, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(os, "fchmod", refuse)
    monkeypatch.setattr(os, "link", refuse)
    before = len(os.listdir("/dev/fd"))
    for mode, name in (("wb", "one"), ("xb", "two")):
        with files.open(name, mode) as f:
            f.write(b"x")
    assert (folder / "one").exists() and (folder / "two").exists() and not list(folder.glob(".*"))
    assert len(os.listdir("/dev/fd")) == before
