"""Downloads. No test here uses the internet: the server and the Python packages are made on the spot."""

import errno
import hashlib
import json
import os
import socket
import tarfile
import time

import pytest
from helpers import make_wheel, write_app

from shuffy import fetch
from shuffy.fetch import FetchError, download, get_packages, github_zip, load_catalog


def refused(tmp_path, url, match, limit=1000, **options):
    with pytest.raises(FetchError, match=match) as caught:
        download(url, tmp_path / "x", limit, **options)
    assert not (tmp_path / "x").exists() and "\n" not in str(caught.value)


# -- downloads -----------------------------------------------------------------------
def test_download_checks_size_and_checksum(web, tmp_path):
    web.pages["/a"] = data = b"hello" * 100
    seen = []
    right = hashlib.sha256(data).hexdigest()
    download(web.url + "/a", tmp_path / "ok", 500, sha256=right, progress=seen.append)
    assert (tmp_path / "ok").read_bytes() == data and seen[-1] == 500
    refused(tmp_path, web.url + "/a", "too big", limit=499)
    refused(tmp_path, web.url + "/a", "not the file", sha256="0" * 64)
    refused(tmp_path, web.url + "/missing", "nothing at this address")


def test_requests_say_nothing_about_the_user(web, tmp_path):
    web.pages["/a"] = b"x"
    download(web.url + "/a", tmp_path / "ok", 10)
    [(_, headers)] = web.asked
    assert {k.lower() for k in headers} <= {"host", "user-agent", "accept-encoding", "connection"}
    assert headers["User-Agent"] == "shuffy"


def test_download_that_stops_halfway(web, tmp_path):
    def cut(request):
        request.send_response(200)
        request.send_header("Content-Length", "500")
        request.end_headers()
        request.wfile.write(b"x" * 100)
    web.pages["/cut"] = cut
    refused(tmp_path, web.url + "/cut", "connection was lost")


def test_download_without_end_stops_at_the_limit(web, tmp_path):
    def endless(request):
        request.send_response(200)
        request.end_headers()
        while True:
            request.wfile.write(b"x" * 1000)
    web.pages["/endless"] = endless
    refused(tmp_path, web.url + "/endless", "too big", limit=100_000)


def test_server_that_goes_silent(web, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "SILENCE_S", 0.3)
    web.pages["/silent"] = lambda request: time.sleep(2)
    refused(tmp_path, web.url + "/silent", "No connection")


@pytest.mark.parametrize("url", ["http://example.com/x", "file:///etc/hosts", "ftp://example.com/x", "/etc/hosts",
                                 "http://127.0.0.1.example.com/x", "http://127.0.0.1@example.com/x", "https://", ""])
def test_only_https(tmp_path, url):
    refused(tmp_path, url, "https")


@pytest.mark.parametrize("to", ["http://example.com/x", "file:///etc/hosts", "ftp://example.com/x"])
def test_only_https_after_a_redirect_too(web, tmp_path, to):
    def elsewhere(request):
        request.send_response(302)
        request.send_header("Location", to)
        request.end_headers()
    web.pages["/there"] = elsewhere
    refused(tmp_path, web.url + "/there", "https|error 302")      # Python refuses file: by itself


def test_redirect_in_a_circle(web, tmp_path):
    def circle(request):
        request.send_response(302)
        request.send_header("Location", web.url + "/circle")
        request.end_headers()
    web.pages["/circle"] = circle
    refused(tmp_path, web.url + "/circle", "302")


def test_full_disk(web, tmp_path, monkeypatch):
    web.pages["/a"] = b"x"

    class Full:
        def __init__(self, path, mode):
            path.touch()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def write(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(fetch, "open", Full, raising=False)
    refused(tmp_path, web.url + "/a", "disk is full")


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_no_connection(tmp_path):
    refused(tmp_path, f"http://127.0.0.1:{closed_port()}/x", "No connection")


def test_github_links():
    zip_file = "https://github.com/someone/snake/archive/HEAD.zip"
    for link in ("github.com/someone/snake", "https://github.com/someone/snake", "https://github.com/someone/snake/",
                 "https://www.github.com/someone/snake.git"):
        assert github_zip(link) == zip_file
    for other in ("github.com/someone", "https://example.com/someone/snake", "github.com/a/b/c", "github.com/../x",
                  "github.com/someone/..", "github.com/a/b?c", "snake", "evilgithub.com/a/b", "github.com/a/b\n"):
        assert github_zip(other) is None


# -- the app list ------------------------------------------------------------------------
ENTRY = {"id": "io.github.someone.snake", "name": "Snake", "version": "1.2.0", "summary": "Eat and grow.",
         "author": "Someone", "url": "https://example.com/snake.zip", "sha256": "ab" * 32, "size": 1234,
         "permissions": ["sound"], "api": 1}


def catalog(tmp_path, *entries, version=1):
    file = tmp_path / "index.json"
    file.write_text(json.dumps({"version": version, "apps": list(entries)}))
    return str(file)


def test_catalog(web, tmp_path, monkeypatch):
    where = catalog(tmp_path, ENTRY)
    [entry] = load_catalog(where)
    assert (entry.id, entry.permissions, entry.size, entry.usable) == (ENTRY["id"], ("sound",), 1234, True)
    web.pages["/index.json"] = (tmp_path / "index.json").read_bytes()
    assert load_catalog(web.url + "/index.json") == [entry]
    monkeypatch.setenv("SHUFFY_CATALOG", where)
    assert load_catalog() == [entry]


@pytest.mark.parametrize("change", [
    {"id": "../x"}, {"id": None}, {"id": "shuffy.music"}, {"name": ""}, {"name": "x" * 21}, {"name": "a\nb"},
    {"version": "1"}, {"url": "http://example.com/x"}, {"url": 5}, {"sha256": "xyz"}, {"sha256": "AB" * 32}, {"size": 0},
    {"size": True}, {"size": 10 ** 9}, {"permissions": ["root"]}, {"permissions": "sound"}, {"api": "1"}, {"api": 0},
    {"summary": 5}, {"author": None},
])
def test_catalog_skips_wrong_entries(tmp_path, caplog, change):
    good = {**ENTRY, "id": "io.good"}
    assert [e.id for e in load_catalog(catalog(tmp_path, {**ENTRY, **change}, 5, {}, good, good))] == ["io.good"]
    assert "left out" in caplog.text


def test_catalog_texts_are_one_line(tmp_path):
    [e] = load_catalog(catalog(tmp_path, {**ENTRY, "summary": "a\n\n b\x1b[31m\u202e" + "c" * 500, "author": " x\ty "}))
    assert e.summary.startswith("a b[31mc") and len(e.summary) == 200 and e.author == "x y"


def test_catalog_entry_for_a_newer_shuffy(tmp_path):
    [e] = load_catalog(catalog(tmp_path, {**ENTRY, "api": 2, "permissions": ["teleport"]}))
    assert not e.usable


def test_catalog_that_cannot_be_read(tmp_path):
    for text in ("", "[]", "{", '{"version": 1}', '{"version": 1, "apps": {}}', "[" * 100_000):
        (tmp_path / "index.json").write_text(text)
        with pytest.raises(FetchError, match="app list is damaged"):
            load_catalog(str(tmp_path / "index.json"))
    with pytest.raises(FetchError, match="newer shuffy"):
        load_catalog(catalog(tmp_path, version=2))
    with pytest.raises(FetchError, match="app list"):
        load_catalog(str(tmp_path / "missing.json"))


# -- Python packages -----------------------------------------------------------------------
@pytest.fixture
def wheels(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP_SOURCE", ("--no-index", "--find-links", str(tmp_path / "wheels")))
    (tmp_path / "wheels").mkdir()
    return tmp_path / "wheels"


def test_packages_with_what_they_need(wheels, tmp_path):
    make_wheel(wheels, "one", "1.0")
    make_wheel(wheels, "one", "2.0", requires="two")
    make_wheel(wheels, "two")
    get_packages((), tmp_path / "none")
    assert not (tmp_path / "none").exists()
    before = os.umask(0o077)
    try:
        get_packages(("one<3",), tmp_path / "out")
    finally:
        os.umask(before)
    assert "2.0" in (tmp_path / "out" / "one.py").read_text() and (tmp_path / "out" / "two.py").exists()
    assert (tmp_path / "out").stat().st_mode & 0o777 == 0o755       # an app runs as another user on the device
    assert (tmp_path / "out" / "one.py").stat().st_mode & 0o777 == 0o644


def test_source_packages_are_refused_and_do_not_run(wheels, tmp_path):
    (tmp_path / "setup.py").write_text(f"open({str(tmp_path / 'ran')!r}, 'w')\n")
    with tarfile.open(wheels / "onlysource-1.0.tar.gz", "w:gz") as t:
        t.add(tmp_path / "setup.py", "onlysource-1.0/setup.py")
    with pytest.raises(FetchError, match='needs "onlysource", which is not available') as caught:
        get_packages(("onlysource",), tmp_path / "out")
    assert not (tmp_path / "ran").exists() and "\n" not in str(caught.value)


def test_pip_py_in_the_current_folder_does_not_run(wheels, tmp_path, monkeypatch):
    make_wheel(wheels, "one")
    (tmp_path / "evil").mkdir()
    (tmp_path / "evil" / "pip.py").write_text(f"open({str(tmp_path / 'ran')!r}, 'w')\n")
    monkeypatch.chdir(tmp_path / "evil")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "evil"))
    get_packages(("one",), tmp_path / "out")
    assert (tmp_path / "out" / "one.py").exists() and not (tmp_path / "ran").exists()


def test_packages_without_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP_SOURCE", ("--index-url", f"http://127.0.0.1:{closed_port()}/simple"))
    with pytest.raises(FetchError, match="No connection"):
        get_packages(("one",), tmp_path / "out")


def test_without_pip(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP", "pip_that_is_not_there")
    with pytest.raises(FetchError, match="pip is missing"):
        get_packages(("one",), tmp_path / "out")


def test_app_finds_its_packages_but_cannot_replace_the_library(rig, wheels, tmp_path):
    import dataclasses
    make_wheel(wheels, "tinything", code="word = 'found'\n")
    make_wheel(wheels, "shuffy", code="raise SystemExit('wrong library')\n")
    get_packages(("tinything", "shuffy"), tmp_path / "packages")
    app = write_app(tmp_path / "app", "import shuffy, tinything\nprint(tinything.word, hasattr(shuffy, 'App'))\n")
    r = rig(dataclasses.replace(app, packages=tmp_path / "packages"))
    r.core.launch("test.demo")
    r.until(r.said("found True"))
