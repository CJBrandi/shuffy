#!/usr/bin/env python3
"""Signs the Mac emulator with the owner's certificate and has Apple notarize it. Only works on the owner's Mac.

    tools/notarize_mac.py v0.4.0            # the one in this draft release, before it is published
    tools/notarize_mac.py some/file.zip     # one on this computer

The Apple login is in the keychain: xcrun notarytool store-credentials. GifRelay uses the same one.
"""

import hashlib
import json
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

IDENTITY = os.environ.get("SHUFFY_SIGN", "Developer ID Application")
PROFILE = os.environ.get("SHUFFY_NOTARY", "GifRelay")
NAME = "shuffy-emulator-mac.zip"
MACH_O = (b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe")
# Apps for the shuffy may bring Python packages, and those are not signed with this certificate
ENTITLEMENTS = {"com.apple.security.cs.disable-library-validation": True}


def run(*command, **options):
    return subprocess.run([str(c) for c in command], check=True, **options)


def notarize(file: Path):
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        run("ditto", "-x", "-k", file, work / "app")
        app = next((work / "app").glob("*.app"))
        entitlements = work / "entitlements.plist"
        entitlements.write_bytes(plistlib.dumps(ENTITLEMENTS))
        sign = ["codesign", "--force", "--options", "runtime", "--timestamp", "--sign", IDENTITY]

        python = app / "Contents/Resources/python/bin/python3"
        libraries = [f for f in app.rglob("*") if f.is_file() and not f.is_symlink() and f.parent.name != "MacOS"
                     and f != python and f.open("rb").read(4) in MACH_O]
        run(*sign, *libraries, stderr=subprocess.DEVNULL)
        run(*sign, "--entitlements", entitlements, python)
        run(*sign, "--entitlements", entitlements, app)
        run("codesign", "--verify", "--deep", "--strict", app)

        run("ditto", "-c", "-k", "--norsrc", "--keepParent", app, work / "submit.zip")
        answer = json.loads(run("xcrun", "notarytool", "submit", work / "submit.zip", "--keychain-profile", PROFILE, "--wait",
                                "--output-format", "json", stdout=subprocess.PIPE).stdout)
        print(f"Apple: {answer['status']}, {answer['id']}")
        if answer["status"] != "Accepted":
            run("xcrun", "notarytool", "log", answer["id"], "--keychain-profile", PROFILE)
            sys.exit(1)
        run("xcrun", "stapler", "staple", app)
        run("spctl", "--assess", "--type", "execute", "--verbose", app)
        run("ditto", "-c", "-k", "--norsrc", "--keepParent", app, work / NAME)
        (work / NAME).replace(file)


def release(tag: str):
    draft = json.loads(run("gh", "release", "view", tag, "--json", "isDraft", stdout=subprocess.PIPE).stdout)["isDraft"]
    if not draft:
        sys.exit(f"{tag} is published already: its files must not change any more")
    with tempfile.TemporaryDirectory() as temporary:
        file, sums = Path(temporary, NAME), Path(temporary, "SHA256SUMS")
        run("gh", "release", "download", tag, "--dir", temporary, "--pattern", NAME, "--pattern", sums.name)
        old = hashlib.sha256(file.read_bytes()).hexdigest()
        text = sums.read_text()
        if old not in text:
            sys.exit(f"{NAME} is not the file in SHA256SUMS")
        notarize(file)
        sums.write_text(text.replace(old, hashlib.sha256(file.read_bytes()).hexdigest()))
        run("gh", "release", "upload", tag, file, sums, "--clobber")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1].endswith(".zip"):
        notarize(Path(sys.argv[1]).resolve())
    else:
        release(sys.argv[1])
