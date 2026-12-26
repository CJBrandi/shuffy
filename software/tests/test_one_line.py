"""The one-line installer (install.sh of the repository) and the release file that it downloads."""

import hashlib
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="a shell script for Linux")
if sys.platform != "win32":
    sys.path.insert(0, str(Path(__file__).parent / "platform"))
    from helpers import Web

SCRIPT = REPO / "install.sh"
PRETEND = '#!/bin/sh\ncat "$(dirname "$0")/../VERSION"\necho "installed from $PWD" > "$RECORD"\n'


@pytest.fixture
def web():
    w = Web()
    yield w
    w.close()


class Pi:
    """The script in a folder of its own, with programs in PATH that say it is root on a Raspberry Pi."""

    def __init__(self, tmp, web):
        self.tmp, self.web, self.record = tmp, web, tmp / "installed"
        self.bin, self.temp = tmp / "bin", tmp / "temp"
        self.bin.mkdir(), self.temp.mkdir()
        self.program("id", "echo 0"), self.program("dpkg", "echo arm64")
        self.program("curl", f'echo "$@" >> "{tmp}/asked"\nexec /usr/bin/curl "$@"')
        (tmp / "os-release").write_text('VERSION_CODENAME=trixie\nPRETTY_NAME="Raspberry Pi OS"\n')
        (tmp / "config.txt").write_text("")

    def program(self, name, text):
        (self.bin / name).write_text(f"#!/bin/sh\n{text}\n")
        (self.bin / name).chmod(0o755)

    def serves(self, archive: bytes, sums: str | None = None):
        self.web.pages["/shuffy.tar.gz"] = archive
        self.web.pages["/SHA256SUMS"] = (sums or f"{hashlib.sha256(archive).hexdigest()}  shuffy.tar.gz\n").encode()

    def run(self, script=None, **env):
        text = (SCRIPT.read_bytes() if script is None else script).replace(b"/etc/os-release", str(self.tmp / "os-release").encode()) \
            .replace(b"/boot/firmware/config.txt", str(self.tmp / "config.txt").encode())
        done = subprocess.run(["sh"], input=text, capture_output=True, cwd=self.tmp, timeout=30, env={
            "PATH": f"{self.bin}:{os.environ['PATH']}", "TMPDIR": str(self.temp), "RECORD": str(self.record),
            "SHUFFY_FROM": self.web.url, **env})
        done.text = (done.stdout + done.stderr).decode()
        return done

    def nothing_happened(self):
        return not self.record.exists() and list(self.temp.iterdir()) == []


@pytest.fixture
def pi(tmp_path, web):
    return Pi(tmp_path, web)


def archive(files: dict, links=()) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text.encode()))
        for name, to in links:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, to
            tar.addfile(info)
    return out.getvalue()


GOOD = {"shuffy/VERSION": "9.8.7\n", "shuffy/software/install.sh": PRETEND}


def test_good_release_runs_the_installer(pi):
    pi.serves(archive(GOOD))
    done = pi.run()
    assert done.returncode == 0 and "9.8.7" in done.text and pi.record.exists()
    assert list(pi.temp.iterdir()) == []            # and it cleans up


def test_from_a_folder(pi, tmp_path):
    folder = tmp_path / "my release"
    folder.mkdir()
    data = archive(GOOD)
    (folder / "shuffy.tar.gz").write_bytes(data)
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(data).hexdigest()}  shuffy.tar.gz\n")
    assert pi.run(SHUFFY_FROM=str(folder)).returncode == 0 and pi.record.exists()


def test_the_result_of_the_installer_is_the_result(pi):
    pi.serves(archive({**GOOD, "shuffy/software/install.sh": "exit 7\n"}))
    assert pi.run().returncode == 7 and pi.nothing_happened()


def test_every_cut_of_the_script_does_nothing(pi):
    """curl | sh runs what has arrived when the connection breaks."""
    pi.serves(archive(GOOD))
    whole = SCRIPT.read_bytes().rstrip()
    for i in range(50):
        pi.run(whole[:len(whole) * i // 50])
    pi.run(whole[:-1])
    assert pi.nothing_happened() and not (pi.tmp / "asked").exists()


@pytest.mark.parametrize("kind, words", [("sum", "damaged"), ("cut", "damaged"), ("page", "damaged"), ("404", "no release"), ("network", "internet"),
                                         ("no sum", "damaged"), ("other sum", "damaged")])
def test_bad_download(pi, kind, words):
    good = archive(GOOD)
    pi.serves(good)
    env = {}
    if kind == "sum":
        pi.serves(good, "0" * 64 + "  shuffy.tar.gz\n")
    elif kind == "cut":
        pi.serves(good)
        pi.web.pages["/shuffy.tar.gz"] = good[:-20]
    elif kind == "page":
        pi.web.pages["/shuffy.tar.gz"] = pi.web.pages["/SHA256SUMS"] = b"<html>Sign in to the hotel Wi-Fi</html>"
    elif kind == "404":
        pi.web.pages.clear()
    elif kind == "network":
        env["SHUFFY_FROM"] = "http://127.0.0.1:9"
    elif kind == "no sum":
        pi.web.pages["/SHA256SUMS"] = b""
    elif kind == "other sum":
        pi.web.pages["/SHA256SUMS"] = f"{hashlib.sha256(b'').hexdigest()}  other.tar.gz\n".encode()
    done = pi.run(**env)
    assert done.returncode == 1 and words in done.text and "Nothing was changed" in done.text and pi.nothing_happened()


@pytest.mark.parametrize("files, links", [
    ({**GOOD, "../evil": "x"}, ()), ({**GOOD, "/tmp/evil": "x"}, ()), ({**GOOD, "shuffy/../../evil": "x"}, ()), ({**GOOD, "other/x": "x"}, ()),
    (GOOD, [("shuffy/link", "/etc")])])
def test_paths_that_leave_the_folder_are_refused(pi, files, links):
    pi.serves(archive(files, links))
    done = pi.run()
    assert done.returncode == 1 and "Nothing was changed" in done.text and pi.nothing_happened()


@pytest.mark.parametrize("wrong, words", [("id", "sudo"), ("dpkg", "Lite"), ("release", "Lite"), ("config", "Lite")])
def test_wrong_system_downloads_nothing(pi, wrong, words):
    if wrong == "id":
        pi.program("id", "echo 1000")
    elif wrong == "dpkg":
        pi.program("dpkg", "echo armhf")
    elif wrong == "release":
        (pi.tmp / "os-release").write_text("VERSION_CODENAME=bookworm\n")
    else:
        (pi.tmp / "config.txt").unlink()
    done = pi.run()
    assert done.returncode == 1 and words in done.text and not (pi.tmp / "asked").exists()


def test_a_version_of_its_own(pi):
    done = pi.run(SHUFFY_FROM="", SHUFFY_VERSION="1.2; x")
    assert done.returncode == 1 and not (pi.tmp / "asked").exists()
    pi.program("curl", f'echo "$@" >> "{pi.tmp}/asked"; exit 7')
    for version, part in (("0.2.0", "/releases/download/v0.2.0/"), ("", "/releases/latest/download/")):
        pi.run(SHUFFY_FROM="", SHUFFY_VERSION=version)
        assert part in (pi.tmp / "asked").read_text()


# -- the release file --------------------------------------------------------------------------------

committed = pytest.mark.skipif(not (REPO / ".git").exists(), reason="it takes the files from git")


def make(folder, version=None):
    version = version or next(line.split('"')[1] for line in (REPO / "software/pyproject.toml").read_text().splitlines() if line.startswith("version"))
    return subprocess.run([sys.executable, str(REPO / "tools/make_release.py"), version, str(folder)], capture_output=True, text=True)


@committed
def test_release_is_the_same_twice(tmp_path):
    for name in ("a", "b"):
        assert (done := make(tmp_path / name)).returncode == 0, done.stderr
    a, b = ((tmp_path / n / "shuffy.tar.gz").read_bytes() for n in ("a", "b"))
    assert a == b
    assert (tmp_path / "a/SHA256SUMS").read_text() == f"{hashlib.sha256(a).hexdigest()}  shuffy.tar.gz\n"


@committed
def test_release_has_what_the_device_needs_and_no_private_files(tmp_path):
    assert make(tmp_path).returncode == 0
    with tarfile.open(tmp_path / "shuffy.tar.gz") as tar:
        members = tar.getmembers()
    names = {m.name for m in members}
    assert {f"shuffy/{n}" for n in ("VERSION", "LICENSE", "THIRD_PARTY.md", "catalog/index.json", "software/install.sh", "software/pyproject.toml",
                                    "software/shuffy/core/__main__.py", "software/etc/systemd/system/shuffy.service", "software/apps/breakout/main.py")} <= names
    assert not [n for n in names if "/tests/" in n or ".venv" in n or "__pycache__" in n or "private" in n or "egg-info" in n or n.endswith((".pyc", ".DS_Store"))]
    assert all(m.isfile() or m.isdir() for m in members) and {(m.uid, m.gid, m.uname, m.gname) for m in members} == {(0, 0, "", "")}


@committed
def test_release_with_the_wrong_version(tmp_path):
    done = make(tmp_path, "99.0.0")
    assert done.returncode == 1 and "99.0.0" in done.stderr and not (tmp_path / "shuffy.tar.gz").exists()
