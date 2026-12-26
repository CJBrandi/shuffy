import json

import pytest

from shuffy.manifest import PERMISSION_WORDS, PERMISSIONS, ManifestError, load_manifest

GOOD = {"id": "io.github.someone.demo", "name": "Demo", "version": "1.0.0", "api": 1, "run": "main.py"}


def make(folder, **changes):
    """Write a valid app folder, with some fields changed. JSON values are valid TOML values here."""
    (folder / "main.py").write_text("")
    fields = {**GOOD, **changes}
    (folder / "shuffy.toml").write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in fields.items()))
    return folder


def test_valid(tmp_path):
    m = load_manifest(make(tmp_path))
    assert (m.id, m.name, m.version, m.run) == ("io.github.someone.demo", "Demo", "1.0.0", "main.py")
    assert (m.permissions, m.requires, m.folder) == ((), (), tmp_path)


def test_permissions_and_requires(tmp_path):
    m = load_manifest(make(tmp_path, permissions=["wifi", "sound"], requires=["requests"]))
    assert m.permissions == ("wifi", "sound") and m.requires == ("requests",)


def test_unknown_fields_are_ignored(tmp_path):
    assert load_manifest(make(tmp_path, author="Someone")).name == "Demo"


@pytest.mark.parametrize("change, word", [
    ({"id": "../evil"}, "id"), ({"id": "single"}, "id"), ({"id": "a." + "b" * 100}, "id"), ({"id": 5}, "id"),
    ({"id": "io.demo\n"}, "id"),
    ({"name": ""}, "name"), ({"name": "  "}, "name"), ({"name": "a\nb"}, "name"), ({"name": "x" * 21}, "name"),
    ({"version": "1.0"}, "version"), ({"version": "1.0.x"}, "version"),
    ({"api": 2}, "api"), ({"api": "1"}, "api"), ({"api": True}, "api"),
    ({"run": "../main.py"}, "run"), ({"run": "/bin/sh"}, "run"), ({"run": "missing.py"}, "run"), ({"run": "."}, "run"),
    ({"permissions": ["root"]}, "permissions"), ({"permissions": ["bluetooth"]}, "permissions"), ({"permissions": "sound"}, "permissions"),
    ({"requires": [1]}, "requires"),
])
def test_refused(tmp_path, change, word):
    with pytest.raises(ManifestError, match=rf"\b{word}\b"):
        load_manifest(make(tmp_path, **change))


@pytest.mark.parametrize("missing", ["id", "name", "version", "api", "run"])
def test_missing_field_is_named(tmp_path, missing):
    make(tmp_path)
    lines = (tmp_path / "shuffy.toml").read_text().splitlines()
    (tmp_path / "shuffy.toml").write_text("\n".join(l for l in lines if not l.startswith(missing + " ")))
    with pytest.raises(ManifestError, match=missing):
        load_manifest(tmp_path)


def test_run_may_not_be_a_link_out_of_the_folder(tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("")
    folder = tmp_path / "app"
    folder.mkdir()
    make(folder)
    (folder / "main.py").unlink()
    (folder / "main.py").symlink_to(outside)
    with pytest.raises(ManifestError, match="run"):
        load_manifest(folder)


def test_missing_file_and_broken_toml(tmp_path):
    with pytest.raises(ManifestError, match="shuffy.toml"):
        load_manifest(tmp_path)
    for text in (b"id = ", b"id = \"\xff\""):
        (tmp_path / "shuffy.toml").write_bytes(text)
        with pytest.raises(ManifestError, match="shuffy.toml"):
            load_manifest(tmp_path)


def test_icon_is_optional(tmp_path):
    assert load_manifest(make(tmp_path)).icon is None
    (tmp_path / "icon.png").write_bytes(b"")
    assert load_manifest(make(tmp_path, icon="icon.png")).icon == "icon.png"


@pytest.mark.parametrize("icon", ["../icon.png", "/etc/hosts", "missing.png", 5])
def test_bad_icon_setting(tmp_path, icon):
    with pytest.raises(ManifestError, match="icon"):
        load_manifest(make(tmp_path, icon=icon))


def test_newer_api_says_so(tmp_path):
    with pytest.raises(ManifestError, match="needs a newer shuffy"):
        load_manifest(make(tmp_path, api=2))
    with pytest.raises(ManifestError, match="must be 1"):
        load_manifest(make(tmp_path, api=0))


@pytest.mark.parametrize("bad", ["--index-url=http://x", "-e .", "x @ https://y", "git+https://y", "./x", "", "x y",
                                 "x>=1 --pre", "x\n", "x>=", "/x", "x;python_version>'3'"])
def test_requires_takes_only_names_and_versions(tmp_path, bad):
    with pytest.raises(ManifestError, match="requires"):
        load_manifest(make(tmp_path, requires=[bad]))


@pytest.mark.parametrize("good", ["requests", "requests>=2.31,<3", "ruamel.yaml == 0.18.*", "bleak~=0.22", "a[b,c]>1"])
def test_requires_with_versions(tmp_path, good):
    assert load_manifest(make(tmp_path, requires=[good])).requires == (good,)


def test_every_permission_has_words():
    assert set(PERMISSION_WORDS) == set(PERMISSIONS)


@pytest.mark.parametrize("text", ['x = ' + '[' * 5000, 'x = "' + "y" * 200_000 + '"'], ids=["deep", "big"])
def test_toml_that_is_too_much(tmp_path, text):
    make(tmp_path)
    with (tmp_path / "shuffy.toml").open("a") as f:
        f.write(text)
    with pytest.raises(ManifestError, match="shuffy.toml"):
        load_manifest(tmp_path)


@pytest.mark.parametrize("field", ["run", "icon"])
@pytest.mark.parametrize("name", ["a\0b", "x" * 5000])
def test_file_names_that_the_system_refuses(tmp_path, field, name):
    with pytest.raises(ManifestError, match=field):
        load_manifest(make(tmp_path, **{field: name}))


def test_version_with_endless_digits(tmp_path):
    with pytest.raises(ManifestError, match="version"):
        load_manifest(make(tmp_path, version="1.0." + "9" * 5000))
