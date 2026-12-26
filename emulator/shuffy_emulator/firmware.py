"""Firmware versions: install, check, choose, and read what they say about themselves.

A firmware is what lies in software/: the `shuffy` package and `etc/`. Its shuffy.service
says which program to start, and its config.txt block says how the pins start.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

UNIT = "etc/systemd/system/shuffy.service"
MAX_FILES, MAX_BYTES = 5000, 100_000_000
_SKIP = shutil.ignore_patterns(".*", "__pycache__", "*.egg-info", "node_modules")


class FirmwareError(Exception):
    pass


@dataclass
class Service:
    module: str
    restart: bool = True
    restart_s: float = 2.0
    watchdog_s: float = 0.0
    stop_s: float = 15.0
    environment: dict[str, str] = field(default_factory=dict)
    state: str = ""             # StateDirectory=, a folder in /var/lib
    wants_mpd: bool = False     # MPD starts together with it


@dataclass
class Pins:
    """What config.txt sets up."""
    latch: bool = False
    spi: bool = False
    encoder: bool = False


def _seconds(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s|sec|min)?", text)
    if not m:
        raise FirmwareError(f"{UNIT}: cannot read the time {text!r}")
    return float(m[1]) * {"ms": 0.001, "min": 60}.get(m[2], 1)


def _state(text: str) -> str:
    if text and not re.fullmatch(r"[\w-][\w.-]*", text):
        raise FirmwareError(f"{UNIT}: StateDirectory={text} is more than the emulator can do")
    return text


def read_service(root: Path) -> Service:
    try:
        text = (root / UNIT).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FirmwareError(f"no readable {UNIT}") from exc
    values, environment = {}, {}
    for line in text.splitlines():
        key, eq, value = line.strip().partition("=")
        if not eq or key.startswith(("#", ";")):
            continue
        if key == "Environment":
            for pair in re.findall(r'"([^"]*)"|(\S+)', value):
                name, _, content = (pair[0] or pair[1]).partition("=")
                environment[name] = content
        else:
            values[key] = value
    program = re.search(r"python\S*\s+(?:-u\s+)?-m\s+([\w.]+)", values.get("ExecStart", ""))
    if not program:
        raise FirmwareError(f"{UNIT}: ExecStart must be python -m <module>")
    environment.pop("PYTHONPATH", None)         # says /opt/shuffy, which is somewhere else here
    return Service(program[1], values.get("Restart", "no") in ("on-failure", "always"),
                   _seconds(values.get("RestartSec", "0.1")), _seconds(values.get("WatchdogSec", "0")),
                   _seconds(values.get("TimeoutStopSec", "15")), environment, _state(values.get("StateDirectory", "")),
                   "mpd.service" in (values.get("Wants", "") + " " + values.get("Requires", "")).split())


OS, PLAYER = "shuffy.core", "shuffy.app"        # shuffy.service may name either, as long as both are there


def has_choice(root: Path) -> bool:
    """Shuffy OS is in this firmware, and so is something else to start."""
    return (root / "shuffy" / "core" / "__main__.py").is_file() \
        and (read_service(root).module != OS or (root / "shuffy" / "app.py").is_file())


def read_config(text: str) -> Pins:
    pins, applies = Pins(), True
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("["):
            applies = line in ("[all]", "[pi02]")
        elif applies and (m := re.fullmatch(r"gpio=([\d,]+)=([\w,]+)", line)) and "24" in m[1].split(","):
            pins.latch = m[2].split(",") == ["op", "dh"]
        elif applies and line == "dtparam=spi=on":
            pins.spi = True
        elif applies and line.startswith("dtoverlay=rotary-encoder"):
            options = line.split(",")[1:]
            pins.encoder = {"pin_a=17", "pin_b=27", "relative_axis=1"} <= set(options)
    return pins


def make_config(root: Path) -> str:
    """Let the firmware write its own config.txt, as its installer does."""
    if not (root / "shuffy" / "bootconfig.py").is_file():
        return ""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder, "config.txt")
        file.write_text("# made by the emulator\n", encoding="utf-8")
        done = subprocess.run([sys.executable, "-m", "shuffy.bootconfig", str(file)], cwd=root, capture_output=True,
                              text=True, timeout=30, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise FirmwareError("its bootconfig failed: " + (done.stderr.strip().splitlines() or ["no reason given"])[-1])
        return file.read_text(encoding="utf-8")


def find_root(folder: Path) -> Path:
    """The folder itself, its software/, or the same one level down (as in zips from GitHub)."""
    inside = [p for p in sorted(folder.iterdir()) if p.is_dir()] if folder.is_dir() else []
    for place in [folder, *inside]:
        for root in (place, place / "software"):
            if (root / "shuffy" / "__init__.py").is_file() and (root / UNIT).is_file():
                return root
    raise FirmwareError(f"no firmware in {folder}: it needs shuffy/ and {UNIT}")


def check(root: Path):
    module = root.joinpath(*read_service(root).module.split("."))
    if not (module.with_suffix(".py").is_file() or (module / "__main__.py").is_file()):
        raise FirmwareError(f"{UNIT} starts {read_service(root).module}, which is not there")


def _unzip(file: Path, target: Path):
    try:
        with zipfile.ZipFile(file) as z:
            entries = z.infolist()
            if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_BYTES:
                raise FirmwareError(f"{file.name} is too big")
            for e in entries:
                if not (target / e.filename).resolve().is_relative_to(target.resolve()):
                    raise FirmwareError(f"{file.name} wants to write outside its folder: {e.filename}")
            z.extractall(target)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
        raise FirmwareError(f"{file.name} cannot be unpacked: {exc}") from exc


def _git(*args: str) -> bytes:
    try:
        done = subprocess.run(["git", "-C", str(paths.REPO), *args], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise FirmwareError("git is not installed") from None
    if done.returncode:
        raise FirmwareError("git: " + done.stderr.decode("utf-8", "replace").strip())
    return done.stdout


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")[:60] or "firmware"


def _fetch(source: str, folder: Path) -> str:
    """Put the source's files into `folder`. Returns a name for them."""
    if source.startswith("git:"):
        ref = source[4:]
        if not ref or ref.startswith("-"):
            raise FirmwareError("say which version: git:<branch, tag or commit>")
        commit = _git("rev-parse", "--verify", "--short", f"{ref}^{{commit}}").decode().strip()
        archive = folder / "archive.tar"
        archive.write_bytes(_git("archive", "--format=tar", commit, "software"))
        with tarfile.open(archive) as tar:
            tar.extractall(folder, filter="data")
        return _slug(ref) if ref.startswith(commit) else f"{_slug(ref)}-{commit}"
    path = Path(source).expanduser().resolve()
    if path.is_dir():
        shutil.copytree(find_root(path), folder / "software", ignore=_SKIP)
        return _slug("shuffy" if path == paths.BUNDLED.resolve() else path.parent.name if path.name == "software" else path.name)
    if path.is_file():
        _unzip(path, folder)
        return _slug(path.stem)
    raise FirmwareError(f"{source} does not exist")


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for file in sorted(p for p in root.rglob("*") if p.is_file()):
        h.update(file.relative_to(root).as_posix().encode() + b"\0" + file.read_bytes() + b"\0")
    return h.hexdigest()[:7]


def install(source: str) -> str:
    """Copy a firmware in from a folder, a .zip or git:<ref>, and check it. Returns its name."""
    paths.FIRMWARE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=paths.FIRMWARE, prefix=".new-") as folder:
        name = _fetch(source, Path(folder))
        root = find_root(Path(folder))
        check(root)
        config = make_config(root)
        for cache in list(root.rglob("__pycache__")):
            shutil.rmtree(cache)
        if not source.startswith("git:"):
            name += f"-{_digest(root)}"
        (root / "config.txt").write_text(config, encoding="utf-8")
        (root / "firmware.json").write_text(json.dumps({"source": source if source.startswith("git:") else str(
            Path(source).expanduser().resolve())}), encoding="utf-8")
        target = paths.FIRMWARE / name
        if not target.exists():         # the name holds a fingerprint: the same name is the same firmware
            root.rename(target)
    return name


def versions() -> list[str]:
    """Newest first."""
    if not paths.FIRMWARE.is_dir():
        return []
    found = [p for p in paths.FIRMWARE.iterdir() if not p.name.startswith(".") and (p / "firmware.json").is_file()]
    return [p.name for p in sorted(found, key=lambda p: (p / "firmware.json").stat().st_mtime, reverse=True)]


def source(name: str) -> str:
    return json.loads((paths.FIRMWARE / name / "firmware.json").read_text(encoding="utf-8"))["source"]


def find(name: str) -> str:
    """A version by its name or the beginning of it."""
    matches = [v for v in versions() if v == name] or [v for v in versions() if v.startswith(name)]
    if len(matches) != 1:
        raise FirmwareError(f"{len(matches) or 'no'} versions match {name!r}. Installed: {', '.join(versions()) or 'none'}")
    return matches[0]


def remove(name: str):
    shutil.rmtree(paths.FIRMWARE / name)
