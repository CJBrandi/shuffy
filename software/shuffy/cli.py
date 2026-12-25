"""The `shuffy` command."""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from .manifest import NAME_LENGTH, ManifestError, load_manifest

TEMPLATE = Path(__file__).with_name("template")


def _fail(text: str) -> int:
    print(text, file=sys.stderr)
    return 1


def new(folder: Path) -> int:
    folder = folder.absolute()
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        return _fail(f"{folder} already exists and is not empty")
    name = "".join(c for c in folder.name if c.isprintable())[:NAME_LENGTH].strip() or "My app"
    word = re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-")[:40].strip("-") or "app"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATE / "main.py", folder / "main.py")
    text = (TEMPLATE / "shuffy.toml").read_text(encoding="utf-8")
    text = text.replace('"ID"', json.dumps(f"com.example.{word}")).replace('"NAME"', json.dumps(name, ensure_ascii=False))
    (folder / "shuffy.toml").write_text(text, encoding="utf-8")
    print(f"Made {folder}\nTry it:  shuffy sim \"{folder}\"")
    return 0


def sim(folders: list[Path], port: int, browser: bool) -> int:
    from . import sim as simulator
    folders = folders or sorted(f.parent for f in simulator.APPS.glob("*/shuffy.toml"))
    if not folders:
        return _fail("name the folder of an app, like: shuffy sim my-game")
    apps = []
    for folder in folders:
        try:
            app = load_manifest(folder.absolute())
        except ManifestError as exc:
            return _fail(str(exc))
        if any(a.id == app.id for a in apps):
            return _fail(f"two of these apps have the id {app.id}")
        apps.append(app)
    try:
        return simulator.simulate(apps, port, browser)
    except OSError as exc:
        return _fail(f"the simulator cannot start: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shuffy", description="Make and try apps for shuffy.")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("new", help="make a new app from a small example")
    p.add_argument("folder", type=Path)
    p = commands.add_parser("sim", help="run apps in the simulator, on this computer")
    p.add_argument("folder", type=Path, nargs="*", help="without one: shuffy's own apps")
    p.add_argument("--port", type=int, default=8128)
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    args = parser.parse_args(argv)
    if args.command == "new":
        return new(args.folder)
    return sim(args.folder, args.port, not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
