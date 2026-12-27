"""Builds the standalone app for the computer it runs on: nothing has to be installed to use it.
On a Mac it is one app for both Apple and Intel chips.

    uv run --no-project --python 3.13 emulator/build_app.py

It must run in a Python that can be moved, such as uv's. That Python goes into the app, because
firmware and its apps need a whole one. Result: emulator/dist/
"""

import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO, DIST = HERE.parent, HERE / "dist"
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
VERSION = re.search(r'^version = "(.*)"', (REPO / "software/pyproject.toml").read_text(encoding="utf-8"), re.M)[1]     # of the Shuffy OS in it
NOT_NEEDED = ["test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "config-*", "site-packages",
              "__pycache__", "_tkinter*", "turtle.py"]
SKIP = shutil.ignore_patterns("__pycache__", ".*", "*.egg-info", "tests", "dist", "make_font.py")

LAUNCHER = r"""
/* Makes the app its own program, with its own name and icon, and runs the Python inside it. */
#include <dlfcn.h>
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/param.h>
int main(int argc, char **argv) {
    char raw[MAXPATHLEN], path[MAXPATHLEN], a[MAXPATHLEN + 64];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, path)) return 1;
    const char *res = dirname(dirname(path));
    snprintf(a, sizeof a, "%s/Resources/python", res); setenv("PYTHONHOME", a, 1);
    snprintf(a, sizeof a, "%s/Resources/emulator", res); setenv("PYTHONPATH", a, 1);
    snprintf(a, sizeof a, "%s/Resources/python/bin/python3", res); setenv("PYTHONEXECUTABLE", a, 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    snprintf(a, sizeof a, "%s/Resources/python/lib/libpython@V@.dylib", res);
    void *lib = dlopen(a, RTLD_NOW | RTLD_GLOBAL);
    int (*run)(int, char **) = lib ? dlsym(lib, "Py_BytesMain") : 0;
    if (!run) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    char *args[] = {argv[0], "-P", "-m", "shuffy_emulator", 0};
    return run(4, args);
}
"""

WINDOWS_LAUNCHER = r"""
// Starts the Python inside the app, without a console window.
using System;
using System.Diagnostics;
using System.IO;
class Launcher {
    static void Main(string[] args) {
        string here = AppDomain.CurrentDomain.BaseDirectory;
        var start = new ProcessStartInfo(Path.Combine(here, "python", "pythonw.exe"));
        start.Arguments = "-P -m shuffy_emulator";
        foreach (string a in args) start.Arguments += " \"" + a.Replace("\"", "\\\"") + "\"";
        start.UseShellExecute = false;
        start.EnvironmentVariables["PYTHONPATH"] = Path.Combine(here, "emulator");
        start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        Process.Start(start);
    }
}
"""


def run(*command, **options):
    subprocess.run([str(c) for c in command], check=True, **options)


def check_python():
    base = Path(sys.base_prefix)
    if not (base / "BUILD").exists() and "uv" not in base.parts and "python-build" not in str(base):
        sys.exit("This Python cannot be moved. Use uv's: uv run --no-project --python 3.13 emulator/build_app.py")


def python_into(target: Path, base=Path(sys.base_prefix), requirements=HERE / "requirements.txt", pip_options=()) -> Path:
    """Copy a Python, without what nobody needs here, and add the packages. Returns its program."""
    if WINDOWS:
        ignore = shutil.ignore_patterns(*NOT_NEEDED, "tcl", "include", "libs", "tcl*.dll", "tk*.dll", "*.pdb", "Scripts")
        shutil.copytree(base, target, ignore=ignore)
        python, packages = target / "python.exe", target / "Lib" / "site-packages"
    else:
        v = f"{sys.version_info.major}.{sys.version_info.minor}"
        (target / "bin").mkdir(parents=True)
        shutil.copy2(base / "bin" / f"python{v}", target / "bin" / "python3")
        shutil.copytree(base / "lib" / f"python{v}", target / "lib" / f"python{v}", ignore=shutil.ignore_patterns(*NOT_NEEDED))
        for library in (base / "lib").glob(f"libpython{v}.*"):
            if library.suffix != ".a":
                shutil.copy2(library, target / "lib")
        python, packages = target / "bin" / "python3", target / "lib" / f"python{v}" / "site-packages"
    run(sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-compile", "--only-binary=:all:",
        "--target", packages, *pip_options, "-r", requirements, "pip")       # pip: apps may bring Python packages
    for extra in ("pygame/examples", "pygame/tests", "pygame/docs", "bin"):
        shutil.rmtree(packages / extra, ignore_errors=True)
    return python


def universal_python_into(target: Path) -> Path:
    """The Intel one, with the Apple half added to each of its programs and libraries."""
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)

        def one(chip, name, folder, requirements):
            run(os.environ.get("UV", "uv"), "python", "install", "-q", "--no-bin", "--install-dir", work / chip,
                f"cpython-{platform.python_version()}-macos-{name}-none")
            base = next(p for p in (work / chip).glob("cpython-*") if not p.is_symlink())
            return python_into(folder, base, requirements, ("--platform", f"macosx_11_0_{chip}", "--implementation", "cp",
                                                            "--python-version", platform.python_version()))

        python = one("x86_64", "x86_64", target, HERE / "requirements.txt")
        # Intel first: some packages have stopped making Intel versions, and both halves must be the same version
        packages = next(target.glob("lib/python*/site-packages"))
        with open(work / "same.txt", "w") as same:
            run(sys.executable, "-m", "pip", "freeze", "--all", "--disable-pip-version-check", "--path", packages, stdout=same)
        one("arm64", "aarch64", work / "apple", work / "same.txt")
        for file in target.rglob("*"):
            if file.is_file() and file.open("rb").read(4) == b"\xcf\xfa\xed\xfe":       # a program or library for one chip
                run("lipo", "-create", file, work / "apple" / file.relative_to(target), "-output", file)
    return python


def content_into(folder: Path) -> Path:
    """Python, emulator and today's firmware."""
    python = (universal_python_into if MAC else python_into)(folder / "python")
    shutil.copytree(HERE / "shuffy_emulator", folder / "emulator" / "shuffy_emulator", ignore=SKIP)
    shutil.copytree(REPO / "software", folder / "software", ignore=SKIP)
    shutil.copy2(REPO / "LICENSE", folder / "LICENSE.txt")
    # ready-made and never checked against dates: the app must not change itself, and zipping changes dates
    run(python, "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", folder / "python", folder / "emulator",
        stdout=subprocess.DEVNULL)
    return python


def icon(python: Path, file: Path):
    run(python, HERE / "shuffy_emulator" / "icon.py", file)


def mac() -> Path:
    app = DIST / "shuffy emulator.app"
    resources, programs = app / "Contents" / "Resources", app / "Contents" / "MacOS"
    programs.mkdir(parents=True)
    python = content_into(resources)
    icon(python, resources / "icon.icns")
    code = LAUNCHER.replace("@V@", f"{sys.version_info.major}.{sys.version_info.minor}")
    source = DIST / "launcher.c"
    source.write_text(code)
    run("clang", "-O2", "-arch", "arm64", "-arch", "x86_64", "-mmacosx-version-min=11.0", source, "-o", programs / "shuffy-emulator")
    source.unlink()
    # a script among the programs keeps its signature outside the file, where unzip loses it. A link does not need one
    (resources / "emu").write_text(
        '#!/bin/sh\nhere=$(cd "$(dirname "$0")/../Resources" && pwd)\n'
        'PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here/emulator" exec "$here/python/bin/python3" -P -m shuffy_emulator "$@"\n')
    (resources / "emu").chmod(0o755)
    (programs / "emu").symlink_to("../Resources/emu")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "shuffy emulator", "CFBundleIdentifier": "io.github.cjbrandi.shuffy-emulator", "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "shuffy-emulator", "CFBundleIconFile": "icon", "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION, "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True}))
    run("codesign", "--force", "--deep", "--sign", "-", app, stderr=subprocess.DEVNULL)
    run("codesign", "--verify", "--strict", app)
    return app


def windows() -> Path:
    folder = DIST / "shuffy emulator"
    python = content_into(folder)
    icon(python, folder / "icon.ico")
    source = folder / "launcher.cs"
    source.write_text(WINDOWS_LAUNCHER, encoding="utf-8")
    compiler = Path(os.environ["WINDIR"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")      # part of Windows
    run(compiler, "/nologo", "/target:winexe", f"/win32icon:{folder / 'icon.ico'}", f"/out:{folder / 'shuffy emulator.exe'}", source)
    source.unlink()
    (folder / "icon.ico").unlink()
    (folder / "emu.cmd").write_text('@echo off\r\nsetlocal\r\nset "PYTHONPATH=%~dp0emulator"\r\nset PYTHONDONTWRITEBYTECODE=1\r\n'
                                    '"%~dp0python\\python.exe" -P -m shuffy_emulator %*\r\nexit /b %errorlevel%\r\n', newline="")
    return folder


def linux() -> Path:
    folder = DIST / "shuffy-emulator"
    python = content_into(folder)
    icon(python, folder / "icon.png")
    # Python must be told its place through a link too, so readlink
    start = ('#!/bin/sh\nhere=$(dirname "$(readlink -f "$0")")\n'
             'PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here/emulator" exec "$here/python/bin/python3" -P -m shuffy_emulator "$@"\n')
    for name in ("shuffy-emulator", "emu"):
        (folder / name).write_text(start)
        (folder / name).chmod(0o755)
    return folder


def package(result: Path) -> Path:
    """The name has no version, so that a link to the newest release stays the same."""
    if MAC:
        file = DIST / "shuffy-emulator-mac.zip"
        run("ditto", "-c", "-k", "--norsrc", "--keepParent", result, file)
        return file
    arm = platform.machine().lower() in ("arm64", "aarch64")
    name, kind = ("windows", "zip") if WINDOWS else (f"linux-{'arm64' if arm else 'x64'}", "gztar")
    return Path(shutil.make_archive(str(DIST / f"shuffy-emulator-{name}"), kind, DIST, result.name))


def main():
    check_python()
    shutil.rmtree(DIST, ignore_errors=True)
    result = mac() if MAC else windows() if WINDOWS else linux()
    file = package(result)
    size = sum(f.stat().st_size for f in result.rglob("*") if f.is_file())
    print(f"{result}: {size / 1e6:.0f} MB, packed {file.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
