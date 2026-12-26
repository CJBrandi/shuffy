"""The commands for installing apps: they ask, say what happens, and return the exit code."""

import hashlib
import json
import logging
import os
import sys
from pathlib import Path

from .core.command import ask, command_path
from .installer import EXPECTED, Installer, InstallError, Offer, problem
from .manifest import PERMISSION_WORDS, load_manifest
from .package import PackageError, pack as pack_app
from .store import APPS_DATA, DEVICE, Store, default_root, locked_in

log = logging.getLogger("shuffy")
log.addHandler(logging.NullHandler())       # what only helps to find mistakes is shown with --verbose

SYSTEM = Path(__file__).resolve().parents[1] / "apps"       # shuffy's own apps


def make_installer() -> Installer:
    root = default_root()
    data = APPS_DATA if locked_in() else root / "data" if DEVICE.exists() else Path.home() / ".cache" / "shuffy-sim"
    installer = Installer(Store(root), SYSTEM, data)
    installer.changed = _tell
    return installer


def _tell():
    """Let a running shuffy know. Returns when a removed or replaced app has ended."""
    answer = ask(command_path(default_root()), "apps_changed")
    if answer and not answer["ok"]:
        _fail(f"{answer['error']}. It shows the change after its next start.")


def is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _fail(text: str) -> int:
    sys.stdout.flush()      # so that it comes after what was said before
    print(text, file=sys.stderr)
    return 1


def is_root() -> bool:
    return os.geteuid() == 0


def _needs_root(what: str) -> bool:
    """On the device, only root changes what is installed. Says so if it is somebody else."""
    if not locked_in() or is_root():
        return False
    _fail(f"Run it with sudo: sudo shuffy {what}")
    return True


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


def _words(permissions) -> str:
    return ", ".join(PERMISSION_WORDS[p] for p in permissions)


NOTHING = "Nothing was changed."
NO_TERMINAL = f"{NOTHING} There is nobody to ask here: add --yes to do it without asking."


# -- install --------------------------------------------------------------------------------
def _progress(done: int):
    if sys.stderr.isatty():
        print(f"\rDownloading, {done / 1e6:.1f} MB ", end="", file=sys.stderr, flush=True)


def _describe(offer: Offer):
    m = offer.manifest
    print(f"{m.name} {m.version} ({m.id})")
    if offer.old:
        print(f"{m.version} replaces {offer.old.manifest.version}")
    if m.permissions:
        print(f"It wants to: {_words(m.permissions)}")
    if m.requires:
        print(f"It brings Python packages: {', '.join(m.requires)}")
    if not offer.checked:
        print("It is not from the app list: nobody has looked at it. Install only what you trust.")
    if not locked_in():
        print("Apps are not locked in here: it can do whatever you can on this computer.")


def install(what: str, yes: bool) -> int:
    if _needs_root("install"):
        return 1
    installer, offer = make_installer(), None
    try:
        offer = installer.look(what, _progress)
        if sys.stderr.isatty():
            print(file=sys.stderr)
        _describe(offer)
        if offer.takes_over:
            what = (f"An app with this id is installed from {_from(offer.before)}." if offer.old else
                    f"An app with this id from {_from(offer.before)} was here, and what it saved still is.")
            if yes or not is_terminal():
                first = f"shuffy remove {offer.manifest.id}{'' if offer.old else ' --delete-data'}"
                return _fail(f"{NOTHING} {what}\nTo go on, first: {first}")
            print(f"{what} This one would get what it saved.")
        if not yes:
            if not is_terminal():
                return _fail(NO_TERMINAL)
            if not _ask("Install it?"):
                return _fail(NOTHING)
        app = installer.install(offer)
        print(f"{app.manifest.name} {app.manifest.version} is installed.")
        return 0
    except EXPECTED as exc:
        return _fail(problem(exc))
    except KeyboardInterrupt:
        changed = offer and installer.store.get(offer.manifest.id) != offer.old
        return _fail(f"\n{offer.manifest.name} is installed, but it may need a restart." if changed else f"\n{NOTHING}")


def _from(source: str) -> str:
    return {"catalog": "the app list", "file": "a file"}.get(source, source)


# -- remove and list ---------------------------------------------------------------------------
def remove(name: str, yes: bool, delete_data: bool | None) -> int:
    """`delete_data` None: ask."""
    if _needs_root("remove"):
        return 1
    installer, app_id = make_installer(), None
    try:
        if delete_data and name not in installer.store.ids() and installer.store.source_of(name) is not None:
            if not yes and not is_terminal():
                return _fail(NO_TERMINAL)
            if not yes and not _ask(f"Delete what {name} saved?"):
                return _fail(NOTHING)
            installer.forget(name)
            print(f"What {name} saved is deleted.")
            return 0
        broken = name in installer.store.ids() and installer.store.get(name) is None
        app_id = name if broken else installer.find(name).manifest.id
        title = name if broken else installer.find(name).manifest.name
        if not broken and installer.find(name).source == "system":
            raise InstallError(f"{title} is part of shuffy and cannot be removed")
        if not yes:
            if not is_terminal():
                return _fail(NO_TERMINAL)
            if not _ask(f"Remove {title} ({app_id})?"):
                return _fail(NOTHING)
            if delete_data is None and installer.saved(app_id):
                delete_data = _ask("Delete what it saved as well?")
        installer.remove(app_id, bool(delete_data))
        print(f"{title} is removed.")
        if saved := installer.saved(app_id):
            print(f"What it saved is still in {saved}\nTo delete that too: shuffy remove {app_id} --delete-data")
        return 0
    except EXPECTED as exc:
        return _fail(problem(exc))
    except KeyboardInterrupt:
        gone = app_id and app_id not in installer.store.ids()
        return _fail("\nThe app is removed. What it saved may still be there." if gone else f"\n{NOTHING}")


def show_list() -> int:
    installer = make_installer()
    apps = sorted(installer.installed(), key=lambda a: (a.source == "system", a.manifest.name.casefold()))
    for app in apps:
        m, where = app.manifest, {"system": "part of shuffy", "catalog": "from the app list", "file": "from a file"}
        print(f"{m.name:<20}  {m.version:<8}  {m.id}  {where.get(app.source, app.source)}")
    for app_id in sorted(set(installer.store.ids()) - {a.manifest.id for a in apps}):
        print(f"{app_id}  is damaged: install it again, or remove it")
    return 0


# -- update ----------------------------------------------------------------------------------------
def update(name: str | None, yes: bool) -> int:
    if _needs_root("update"):
        return 1
    installer, failures, updated = make_installer(), 0, 0

    def failed(app, exc):
        nonlocal failures
        failures += 1
        _fail(f"{app.manifest.name}: {problem(exc)}")

    try:
        only = installer.find(name) if name else None
        for app in [only] if only else installer.store.apps():
            if app.source == "system":
                print(f"{app.manifest.name} is part of shuffy and comes with its updates")
            elif app.source == "file":
                print(f"{app.manifest.name} was installed from a file: install the newer file to update it")
        offers = installer.updates(failed, only)
        for offer in offers:
            m = offer.manifest
            if offer.new_permissions and not yes:
                wants = f"{m.name} {m.version} now also wants to: {_words(offer.new_permissions)}."
                if not is_terminal():
                    failures += 1
                    _fail(f"{wants}\nIt was not updated: there is nobody to ask here. Add --yes to allow it.")
                    continue
                if not _ask(f"{wants} Update it?"):
                    continue
            try:
                installer.install(offer)
                updated += 1
                print(f"{m.name}: {offer.old.manifest.version} is now {m.version}")
            except EXPECTED as exc:
                failed(offer.old, exc)
        if not offers and not failures and not (only and only.source in ("system", "file")):
            print("Everything is up to date.")
        return 1 if failures else 0
    except EXPECTED as exc:
        return _fail(problem(exc))
    except KeyboardInterrupt:
        return _fail(f"\nStopped. {updated} updated." if updated else "\nStopped.")


# -- pack ---------------------------------------------------------------------------------------------
def pack(folder: Path, output: Path | None) -> int:
    try:
        data = pack_app(folder)
        m = load_manifest(folder)
        output = output or Path(f"{m.id.rsplit('.', 1)[-1]}-{m.version}.zip")
        output.write_bytes(data)
    except (PackageError, OSError) as exc:
        return _fail(f"{output or folder} cannot be written: {exc.strerror}" if isinstance(exc, OSError) else str(exc))
    entry = {"id": m.id, "name": m.name, "version": m.version, "summary": "", "author": "", "url": "",
             "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "permissions": list(m.permissions), "api": m.api}
    print(f"Made {output}\nTry it:  shuffy install \"{output}\"\n\nIts entry for the app list, with summary, author "
          f"and url still to fill in:\n{json.dumps(entry, indent=2, ensure_ascii=False)}")
    return 0


# -- talking to a running shuffy ------------------------------------------------------------------------
def _ask_shuffy(do: str, app: str | None = None) -> dict | None:
    """None: it did not work, and the user knows why."""
    answer = ask(command_path(default_root()), do, app)
    if answer is None:
        _fail("shuffy is not running")
    elif not answer["ok"]:
        _fail(answer["error"])
    else:
        return answer
    return None


def run(app: str) -> int:
    answer = _ask_shuffy("run", app)
    if answer:
        print(f"{answer['name']} opens.")
    return 0 if answer else 1


def logs(app: str | None) -> int:
    answer = _ask_shuffy("logs", app)
    if answer:
        print("\n".join(answer["lines"]) if answer["name"] else "No app has run yet.")
    return 0 if answer else 1


def status() -> int:
    answer = _ask_shuffy("status")
    if answer:
        count = f"{answer['apps']} app{'' if answer['apps'] == 1 else 's'}"
        print(f"shuffy is running with {count}. {answer['open'] or 'The menu'} is open.")
    return 0 if answer else 1
