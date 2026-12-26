"""Makes the file that the one-line installer downloads:   python tools/make_release.py 0.2.0 <folder>

It takes the files of the last commit, not those in the folder, so nothing private gets in by accident.
The same commit always gives the same bytes.
"""

import argparse
import gzip
import hashlib
import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WHAT = ["software", "catalog", "LICENSE", "THIRD_PARTY.md"]
LEAVE_OUT = "software/tests/"


def git(*args) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, stdout=subprocess.PIPE).stdout


def release(version: str) -> bytes:
    files = {"VERSION": (f"{version}\n".encode(), 0o644)}
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", "HEAD", *WHAT))) as tar:
        for member in tar:
            if member.isfile() and not member.name.startswith(LEAVE_OUT):
                files[member.name] = tar.extractfile(member).read(), 0o755 if member.mode & 0o100 else 0o644
            elif not member.isfile() and not member.isdir():
                sys.exit(f"{member.name} is neither a file nor a folder: the installer would refuse it")
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(files):
            data, mode = files[name]
            info = tarfile.TarInfo(f"shuffy/{name}")        # owner, group and time stay 0
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(out.getvalue(), mtime=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version"), parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    here = re.search(r'^version = "(.*)"', git("show", "HEAD:software/pyproject.toml").decode(), re.M)[1]
    if args.version != here:
        sys.exit(f"This commit is version {here}, not {args.version}: change software/pyproject.toml first")
    data = release(args.version)
    args.folder.mkdir(parents=True, exist_ok=True)
    (args.folder / "shuffy.tar.gz").write_bytes(data)
    (args.folder / "SHA256SUMS").write_text(f"{hashlib.sha256(data).hexdigest()}  shuffy.tar.gz\n")
    print(f"{args.folder / 'shuffy.tar.gz'}: {len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
