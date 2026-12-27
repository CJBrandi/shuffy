#!/usr/bin/env python3
"""Signs the Mac emulator with the owner's certificate and has Apple notarize it. release.yml does this for every release.

    tools/notarize_mac.py emulator/dist/shuffy-emulator-mac.zip

The certificate must be in the keychain. The Apple login is a key in NOTARY_KEY_FILE, NOTARY_KEY_ID and NOTARY_ISSUER_ID,
or without those the one that `xcrun notarytool store-credentials GifRelay` has put into the keychain.
"""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IDENTITY = os.environ.get("SHUFFY_SIGN", "Developer ID Application")
LOGIN = (["--key", os.environ["NOTARY_KEY_FILE"], "--key-id", os.environ["NOTARY_KEY_ID"], "--issuer", os.environ["NOTARY_ISSUER_ID"]]
         if "NOTARY_KEY_FILE" in os.environ else ["--keychain-profile", "GifRelay"])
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
        answer = json.loads(run("xcrun", "notarytool", "submit", work / "submit.zip", *LOGIN, "--wait",
                                "--output-format", "json", stdout=subprocess.PIPE).stdout)
        print(f"Apple: {answer['status']}, {answer['id']}")
        if answer["status"] != "Accepted":
            run("xcrun", "notarytool", "log", answer["id"], *LOGIN)
            sys.exit(1)
        run("xcrun", "stapler", "staple", app)
        run("spctl", "--assess", "--type", "execute", "--verbose", app)
        run("ditto", "-c", "-k", "--norsrc", "--keepParent", app, work / "stapled.zip")
        shutil.move(work / "stapled.zip", file)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    notarize(Path(sys.argv[1]).resolve())
