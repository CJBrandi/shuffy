"""Packages may come from anybody: every test with a bad one also checks that nothing is left behind."""

import io
import stat
import struct
import tracemalloc
import zipfile
from pathlib import Path

import pytest

from shuffy import package
from shuffy.package import PackageError, pack, unpack

TOML = 'id = "io.demo"\nname = "Demo"\nversion = "1.0.0"\napi = 1\nrun = "main.py"\n'


def make_app(folder: Path) -> Path:
    (folder / "pictures").mkdir(parents=True)
    (folder / "main.py").write_text("print('hi')\n")
    (folder / "shuffy.toml").write_text(TOML)
    (folder / "pictures" / "a b é.txt").write_text("x")
    (folder / "tool.sh").write_text("#!/bin/sh\n")
    (folder / "tool.sh").chmod(0o700)
    return folder


def files(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class Case:
    """A zip made by hand, unpacked into tmp/in/app."""

    def __init__(self, tmp_path):
        self.tmp, self.into = tmp_path, tmp_path / "in" / "app"
        self.into.parent.mkdir()
        self.file = tmp_path / "x.zip"

    def write(self, *extra, toml=TOML, top=""):
        with zipfile.ZipFile(self.file, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(top + "shuffy.toml", toml)
            z.writestr(top + "main.py", "")
            for name, content in extra:
                z.writestr(name, content)
        return self

    def refused(self, match=None):
        before = {p for p in self.tmp.rglob("*")}
        with pytest.raises(PackageError, match=match) as caught:
            unpack(self.file, self.into)
        assert {p for p in self.tmp.rglob("*")} == before and "\n" not in str(caught.value)


@pytest.fixture
def case(tmp_path):
    return Case(tmp_path)


def test_pack_and_unpack_give_the_same_app(tmp_path):
    app = make_app(tmp_path / "app")
    (tmp_path / "x.zip").write_bytes(pack(app))
    m = unpack(tmp_path / "x.zip", tmp_path / "out")
    assert (m.id, m.folder) == ("io.demo", tmp_path / "out") and files(tmp_path / "out") == files(app)
    modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in (tmp_path / "out").rglob("*")}
    assert modes == {"main.py": 0o644, "shuffy.toml": 0o644, "pictures": 0o755, "a b é.txt": 0o644, "tool.sh": 0o755}


def test_pack_twice_gives_the_same_bytes(tmp_path):
    a, b = make_app(tmp_path / "a"), make_app(tmp_path / "b")
    (b / "main.py").touch()
    assert pack(a) == pack(b)


def test_pack_leaves_out_hidden_and_cache_files(tmp_path):
    app = make_app(tmp_path / "app")
    for name in (".git/config", ".env", "__pycache__/main.pyc", "pictures/.DS_Store"):
        (app / name).parent.mkdir(exist_ok=True)
        (app / name).write_text("secret")
    names = zipfile.ZipFile(io.BytesIO(pack(app))).namelist()
    assert names == ["main.py", "pictures/a b é.txt", "shuffy.toml", "tool.sh"]


def test_pack_refuses_what_unpack_would_refuse(tmp_path, monkeypatch):
    app = make_app(tmp_path / "app")
    (app / "link").symlink_to("/etc/hosts")
    with pytest.raises(PackageError, match="link"):
        pack(app)
    (app / "link").unlink()
    (app / "a:b").write_text("")
    with pytest.raises(PackageError, match="a:b"):
        pack(app)
    (app / "a:b").unlink()
    monkeypatch.setattr(package, "MAX_UNPACKED", 20)
    with pytest.raises(PackageError, match="too big"):
        pack(app)
    with pytest.raises(PackageError, match="shuffy.toml"):
        pack(tmp_path)


def test_unpack_accepts_a_github_zip(case):
    case.write(top="demo-1a2b3c/")
    assert unpack(case.file, case.into).id == "io.demo" and (case.into / "main.py").exists()


def test_no_app_inside(case):
    case.write(("other/file", ""), top="demo/").refused("shuffy.toml")


@pytest.mark.parametrize("name", ["/etc/x", "../x", "a/../../x", "a\\x", "C:x", "a\x01", "a//x", "./x", "a\n"])
def test_paths_that_leave_the_folder_are_refused(case, name):
    case.write((name, "x")).refused("file name")


@pytest.mark.parametrize("kind", [stat.S_IFLNK, stat.S_IFCHR, stat.S_IFIFO, stat.S_IFSOCK])
def test_links_and_devices_are_refused(case, kind):
    info = zipfile.ZipInfo("odd")
    info.create_system, info.external_attr = 3, (kind | 0o777) << 16
    case.write((info, "/etc/passwd")).refused("odd")


def patch_table(file: Path, offset: int, value: bytes):
    """Change a field in every entry of the zip's table."""
    data, at = bytearray(file.read_bytes()), 0
    while (at := data.find(b"PK\x01\x02", at)) >= 0:
        data[at + offset:at + offset + len(value)] = value
        at += 4
    file.write_bytes(data)


def test_encrypted_files_and_odd_compression_are_refused(case):
    case.write()
    patch_table(case.file, 8, b"\x01\x00")
    case.refused("password")
    with zipfile.ZipFile(case.file, "w", zipfile.ZIP_BZIP2) as z:
        z.writestr("shuffy.toml", TOML)
    case.refused("compress")


@pytest.mark.parametrize("a, b", [("Read.txt", "read.TXT"), ("\u00e9", "e\u0301"), ("x", "x/y"), ("x/y", "X")])
def test_names_that_clash_are_refused(case, a, b):
    case.write((a, ""), (b, "")).refused("twice")


def test_small_file_that_unpacks_to_gigabytes_stops_early(case, monkeypatch):
    monkeypatch.setattr(package, "MAX_UNPACKED", 1_000_000)
    case.write(("big", bytes(5_000_000)))
    assert case.file.stat().st_size < 10_000
    case.refused("too big")
    patch_table(case.file, 24, struct.pack("<I", 10))       # the table says: every file has 10 bytes
    case.refused()


def test_too_many_files(case, monkeypatch):
    monkeypatch.setattr(package, "MAX_FILES", 10)
    case.write(*((f"f{i}", "") for i in range(9))).refused("too many")


def test_huge_table_is_not_even_read(case, monkeypatch):
    case.write(*((f"f{i}", "") for i in range(200)))
    monkeypatch.setattr(package, "MAX_TABLE", 1000)
    monkeypatch.setattr(zipfile, "ZipFile", None)
    case.refused("too many")


def test_not_a_zip_and_a_cut_off_zip(case):
    case.write(("x", bytes(range(256)) * 50))
    whole = case.file.read_bytes()
    for data in (b"", b"<html>not found</html>", whole[:-30], whole[:200], whole[:60] + b"\xff" * 40 + whole[100:]):
        case.file.write_bytes(data)
        case.refused()


def test_program_becomes_executable(case):
    case.write(("game", b"\x7fELF"), toml=TOML.replace("main.py", "game"))
    unpack(case.file, case.into)
    assert (case.into / "game").stat().st_mode & 0o777 == 0o755


def test_broken_manifest_is_refused(case):
    case.write(toml="id = 1").refused("id")


def test_folder_that_exists_is_left_alone(case):
    case.write()
    case.into.mkdir()
    with pytest.raises(FileExistsError):
        unpack(case.file, case.into)
    assert case.into.exists()


def test_interrupted_unpacking_leaves_nothing(case, monkeypatch):
    case.write()
    monkeypatch.setattr(package, "load_manifest", lambda folder: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        unpack(case.file, case.into)
    assert not case.into.exists()


@pytest.mark.parametrize("name", ["a/" * 16000 + "x", "a/" * 21 + "x", "x" * 256, "é" * 200], ids=["deep", "21", "long", "bytes"])
def test_deep_and_long_names_are_refused_before_they_cost_memory(case, name):
    case.write((name, ""))
    tracemalloc.start()
    try:
        case.refused("file name")
        assert tracemalloc.get_traced_memory()[1] < 5_000_000
    finally:
        tracemalloc.stop()


def test_pack_leaves_out_what_it_made_before(tmp_path):
    app = make_app(tmp_path / "app")
    before = pack(app)
    (app / "demo-1.0.0.zip").write_bytes(before)
    (app / "demo-levels.zip").write_bytes(b"x")
    names = zipfile.ZipFile(io.BytesIO(pack(app))).namelist()
    assert "demo-1.0.0.zip" not in names and "demo-levels.zip" in names


@pytest.mark.parametrize("name", ["main.py", "pictures"])
def test_pack_names_what_it_cannot_read(tmp_path, name):
    app = make_app(tmp_path / "app")
    (app / name).chmod(0)
    try:
        with pytest.raises(PackageError, match=f"{name} cannot be read"):
            pack(app)
    finally:
        (app / name).chmod(0o755)
