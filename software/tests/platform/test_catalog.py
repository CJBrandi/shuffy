"""The app list of this repository, catalog/index.json: every entry, and its way onto a shuffy.

Adding an app and forgetting something makes one of these fail. How to add one: docs/apps/publishing.md
"""

import hashlib
import json
import re
import zipfile
from pathlib import Path

import pytest

from shuffy import fetch
from shuffy.manifest import load_manifest
from shuffy.package import pack, unpack

CATALOG = Path(__file__).resolve().parents[3] / "catalog"
# the address of catalog/ on the main branch: what is merged there is online
ONLINE = "https://raw.githubusercontent.com/CJBrandi/shuffy/main/catalog/"
FIELDS = {"id", "name", "version", "summary", "author", "url", "sha256", "size", "permissions", "api"}
LIST = json.loads((CATALOG / "index.json").read_text(encoding="utf-8"))
ENTRIES = LIST["apps"]


def short(entry) -> str:
    """The last part of the id: the name of the folder and of the packed file."""
    return entry["id"].rsplit(".", 1)[-1]


def packed(entry) -> Path:
    return CATALOG / "packages" / f"{short(entry)}-{entry['version']}.zip"


def contents(file: Path) -> dict:
    """What is in a packed file. Not its bytes: another computer may compress differently."""
    with zipfile.ZipFile(file) as z:
        return {i.filename: (i.external_attr >> 16, z.read(i)) for i in z.infolist()}


def test_the_list_is_read_as_a_whole():
    assert LIST["version"] == 1 and set(LIST) == {"version", "apps"}
    assert len(fetch.load_catalog(str(CATALOG / "index.json"))) == len(ENTRIES), "an entry is left out: see the log"


def test_the_list_online_is_this_one():
    assert fetch.CATALOG == ONLINE + "index.json"


@pytest.mark.parametrize("entry", ENTRIES, ids=short)
def test_entry(entry, tmp_path):
    assert set(entry) == FIELDS
    for field in ("summary", "author"):
        assert entry[field] == fetch._line(entry[field]) != "", f"{field}: one line, not empty"
    assert entry["url"] == f"{ONLINE}packages/{packed(entry).name}"
    data = packed(entry).read_bytes()
    assert (len(data), hashlib.sha256(data).hexdigest()) == (entry["size"], entry["sha256"])

    m = unpack(packed(entry), tmp_path / "app")
    assert (m.id, m.name, m.version, m.api, list(m.permissions)) == (
        entry["id"], entry["name"], entry["version"], entry["api"], entry["permissions"])


@pytest.mark.parametrize("entry", ENTRIES, ids=short)
def test_entry_is_packed_from_the_sources(entry, tmp_path):
    now = tmp_path / "now.zip"
    now.write_bytes(pack(CATALOG / "apps" / short(entry)))
    assert pack(CATALOG / "apps" / short(entry)) == now.read_bytes()
    assert contents(packed(entry)) == contents(now), "pack it again, with a higher version: see publishing.md"


def test_nothing_is_forgotten():
    assert sorted(short(e) for e in ENTRIES) == sorted(p.name for p in (CATALOG / "apps").iterdir() if p.is_dir())
    for file in (CATALOG / "packages").iterdir():
        name = re.fullmatch(r"([a-z0-9-]+)-(\d+\.\d+\.\d+)\.zip", file.name)
        assert name, f"{file.name} is not named like app-1.0.0.zip"
        entry = next((e for e in ENTRIES if short(e) == name[1]), None)
        assert entry, f"{file.name} belongs to no entry"
        # an older file stays for those who still have the older list, a newer one was not entered
        assert tuple(map(int, name[2].split("."))) <= tuple(map(int, entry["version"].split(".")))


@pytest.mark.parametrize("entry", ENTRIES, ids=short)
def test_the_apps_want_only_what_they_need(entry):
    """For the apps that are kept here. An app that needs more is fine: change this test with it."""
    m = load_manifest(CATALOG / "apps" / short(entry))
    assert (m.permissions, m.requires) == ({"timer": ("sound",)}.get(short(entry), ()), ())
