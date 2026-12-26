"""app.files through the library and a real core."""

from helpers import write_app

CODE = """
from shuffy import App, FilesError
app = App()
@app.on("go")
def go(value):
    try:
        with app.files.open("music/x.mp3", "wb") as f:
            f.write(b"abc")
        print("saved", [e.name for e in app.files.list("music")], app.files.free() > 0)
    except FilesError as exc:
        print(exc)
    app.quit()
@app.on_draw
def draw(screen): screen.text(0, 0, "x")
app.run()
"""


def run(rig, tmp_path, permissions):
    app = write_app(tmp_path / "app", CODE)
    (tmp_path / "app" / "shuffy.toml").write_text(
        (tmp_path / "app" / "shuffy.toml").read_text() + f"permissions = {permissions}\n")
    from shuffy.manifest import load_manifest
    r = rig(load_manifest(tmp_path / "app"))
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    r.controls.push("go")
    r.until(lambda: r.core.front is None)
    r.until(lambda: r.runner.log())
    return r.runner.log()


def test_without_permission(rig, tmp_path):
    assert run(rig, tmp_path, "[]") == ["This app needs the permission files"]
    assert not (tmp_path / "files").exists()


def test_read_only(rig, tmp_path):
    assert run(rig, tmp_path, '["files"]') == ["This app needs the permission files-write"]


def test_write(rig, tmp_path):
    assert run(rig, tmp_path, '["files-write"]') == ["saved ['x.mp3'] True"]
    assert (tmp_path / "files" / "music" / "x.mp3").read_bytes() == b"abc"
