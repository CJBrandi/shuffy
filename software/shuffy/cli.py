"""The `shuffy` command."""

import argparse
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path

from . import commands as apps_commands, device_commands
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
    installed = not folders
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
        return simulator.simulate(apps, port, browser, installed)
    except OSError as exc:
        return _fail(f"the simulator cannot start: {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shuffy", description="Make, try and install apps for shuffy.")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("new", help="make a new app from a small example")
    p.add_argument("folder", type=Path)
    p = commands.add_parser("sim", help="run apps in the simulator, on this computer")
    p.add_argument("folder", type=Path, nargs="*", help="without one: shuffy's own and the installed apps")
    p.add_argument("--port", type=int, default=8128)
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p = commands.add_parser("install", help="install an app")
    p.add_argument("--verbose", action="store_true", help="also show what helps to find mistakes, like the words of pip")
    p.add_argument("what", help="a name from the app list, a link, github.com/someone/app, or a file or folder")
    p.add_argument("--yes", action="store_true", help="do not ask")
    p = commands.add_parser("remove", help="remove an app")
    p.add_argument("app")
    p.add_argument("--yes", action="store_true", help="do not ask, and keep what the app saved")
    saved = p.add_mutually_exclusive_group()
    saved.add_argument("--delete-data", dest="delete_data", action="store_true", default=None,
                       help="also delete what the app saved")
    saved.add_argument("--keep-data", dest="delete_data", action="store_false", help="keep what the app saved")
    commands.add_parser("list", help="show the installed apps")
    p = commands.add_parser("update", help="get newer versions of the installed apps")
    p.add_argument("--verbose", action="store_true", help="also show what helps to find mistakes, like the words of pip")
    p.add_argument("app", nargs="?", help="only this one")
    p.add_argument("--yes", action="store_true", help="do not ask, even if an app wants to do more than before")
    p.add_argument("--shuffy", action="store_true", help="on a shuffy: get the newest Shuffy OS instead")
    p.add_argument("--system", action="store_true", help="on a shuffy: update Raspberry Pi OS instead")
    p = commands.add_parser("pack", help="make one file of an app, to give it to others")
    p.add_argument("folder", type=Path)
    p.add_argument("-o", "--output", type=Path, help="name of the file")
    p = commands.add_parser("run", help="open an app on the shuffy or simulator that is running")
    p.add_argument("app")
    p = commands.add_parser("logs", help="show what the last app printed, also why it stopped")
    p.add_argument("app", nargs="?", help="only if it was this one")
    p = commands.add_parser("push", help="put an app from this computer on a shuffy, over SSH, and open it")
    p.add_argument("folder", type=Path)
    p.add_argument("to", help="like shuffy.local, or name@shuffy.local")
    p = commands.add_parser("uninstall", help="on a shuffy: remove Shuffy OS and put the system's settings back")
    p.add_argument("--yes", action="store_true", help="do not ask, and keep the apps and what they saved")
    p.add_argument("--delete-data", action="store_true", default=None, help="also delete the apps and what they saved")
    commands.add_parser("status", help="say if shuffy is running, and which app is open")
    args = parser.parse_args(argv)
    try:
        code = _run(args)
        sys.stdout.flush()
        return code
    except BrokenPipeError:         # shuffy list | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1


def _run(args) -> int:
    if getattr(args, "verbose", False):
        logging.basicConfig(format="%(message)s", stream=sys.stderr)
    if args.command == "new":
        return new(args.folder)
    if args.command == "install":
        return apps_commands.install(args.what, args.yes)
    if args.command == "remove":
        return apps_commands.remove(args.app, args.yes, args.delete_data)
    if args.command == "list":
        return apps_commands.show_list()
    if args.command == "update":
        if args.shuffy + args.system + bool(args.app) > 1:
            return _fail("Update one thing at a time")
        if args.shuffy or args.system:
            return device_commands.update_shuffy() if args.shuffy else device_commands.update_system()
        return apps_commands.update(args.app, args.yes)
    if args.command == "push":
        return device_commands.push(args.folder, args.to)
    if args.command == "uninstall":
        return device_commands.uninstall(args.yes, args.delete_data)
    if args.command == "pack":
        return apps_commands.pack(args.folder, args.output)
    if args.command == "run":
        return apps_commands.run(args.app)
    if args.command == "logs":
        return apps_commands.logs(args.app)
    if args.command == "status":
        return apps_commands.status()
    return sim(args.folder, args.port, not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
