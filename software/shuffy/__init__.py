"""shuffy: software for the shuffy pocket computer (Raspberry Pi Zero 2 W). Apps start with: from shuffy import App"""


def __getattr__(name):      # loaded only when asked for: the music player starts without it
    if name == "App":
        from .sdk.app import App
        return App
    if name == "Screen":
        from .sdk.screen import Screen
        return Screen
    if name in ("FilesError", "FileTaken", "Entry"):
        from . import files
        return getattr(files, name)
    raise AttributeError(f"module 'shuffy' has no attribute {name!r}")


def version() -> str:
    """The installer writes the file VERSION. On a computer, pip knows it."""
    from importlib import metadata
    from pathlib import Path
    try:
        return (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        return metadata.version("shuffy")
    except metadata.PackageNotFoundError:
        return "unknown"
