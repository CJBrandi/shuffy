#!/bin/sh
# Installs Shuffy OS on a Raspberry Pi with Raspberry Pi OS Lite, 64-bit, Trixie:
#
#   curl -fsSL https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh | sudo sh
#
# It downloads the newest release, checks that it arrived whole, and runs software/install.sh from it.
# SHUFFY_VERSION=0.2.0 takes that release instead. SHUFFY_FROM=<address or folder> takes the files from there.
#
# Everything is in one function that the last line calls: if the connection breaks, half a script does nothing.

one_line_install() {
    set -eu
    stop() { echo "$* Nothing was changed." >&2; exit 1; }

    [ "$(id -u)" -eq 0 ] || stop "This needs sudo: put it before sh, as in \"| sudo sh\"."
    PRETTY_NAME=; VERSION_CODENAME=
    [ ! -r /etc/os-release ] || . /etc/os-release
    if [ "$VERSION_CODENAME" != trixie ] || [ "$(dpkg --print-architecture 2>/dev/null)" != arm64 ] || [ ! -f /boot/firmware/config.txt ]; then
        stop "shuffy needs Raspberry Pi OS Lite, 64-bit, Trixie. This is ${PRETTY_NAME:-something else}."
    fi

    RELEASES=https://github.com/CJBrandi/shuffy/releases
    case "${SHUFFY_VERSION:-}" in
        *[!0-9.]*) stop "SHUFFY_VERSION is a number like 0.2.0." ;;
        "") FROM="${SHUFFY_FROM:-$RELEASES/latest/download}" ;;
        *) FROM="${SHUFFY_FROM:-$RELEASES/download/v$SHUFFY_VERSION}" ;;
    esac

    WORK="$(mktemp -d)"
    trap 'rm -rf "$WORK"' EXIT
    trap 'exit 1' HUP INT TERM
    for file in SHA256SUMS shuffy.tar.gz; do
        echo "== Downloading $file"
        case "$FROM" in
            /*) cp "$FROM/$file" "$WORK/$file" || stop "$FROM/$file cannot be read." ;;
            *)  code=0
                curl -fsSL --retry 2 --connect-timeout 20 -o "$WORK/$file" "$FROM/$file" || code=$?
                case $code in
                    0) ;;
                    22) stop "There is no release to download at $FROM." ;;
                    18) stop "The download is damaged. Try again." ;;
                    *) stop "The download did not work. Is this Pi connected to the internet?" ;;
                esac ;;
        esac
    done
    # This finds a broken download. It is no protection from somebody who can change the releases on GitHub.
    ( cd "$WORK"; grep -E '^[0-9a-f]{64}  shuffy\.tar\.gz$' SHA256SUMS > sum && sha256sum -c sum >/dev/null 2>&1 ) \
        || stop "The download is damaged. Try again."

    # only files and folders, all of them inside shuffy/
    tar -tzf "$WORK/shuffy.tar.gz" > "$WORK/names" && tar -tvzf "$WORK/shuffy.tar.gz" > "$WORK/kinds" || stop "The download is damaged. Try again."
    if grep -qvE '^shuffy/' "$WORK/names" || grep -qE '(^|/)\.\.(/|$)' "$WORK/names" || grep -qv '^[-d]' "$WORK/kinds"; then
        stop "The download has files in it that do not belong there."
    fi
    mkdir "$WORK/files"
    tar -xzf "$WORK/shuffy.tar.gz" -C "$WORK/files" --no-same-owner || stop "The download cannot be unpacked. Is the card full?"

    code=0
    sh "$WORK/files/shuffy/software/install.sh" < /dev/null || code=$?
    exit $code
}

one_line_install
