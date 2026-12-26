#!/bin/sh
# Installs Shuffy OS on a Raspberry Pi with Raspberry Pi OS Lite, 64-bit, Trixie:   sudo sh install.sh
#
# Run it again to update, or to finish what was cut off. It never restarts the Pi: a restart cuts
# the power of a shuffy. What it changes on the system is listed in shuffy/system_setup.py, which
# keeps the originals: "sudo shuffy uninstall" puts them back.
#
# SHUFFY_IMAGE=1: this runs inside an SD card image that is being built, so nothing is started.
set -eu

stop() { echo "$*" >&2; exit 1; }
say() { echo "== $*"; }

# -- may it run here? Nothing is changed before this is known --------------------------------------
[ "$(id -u)" -eq 0 ] || stop "Run it with sudo: sudo sh install.sh"
[ -r /etc/os-release ] && . /etc/os-release
if [ "${VERSION_CODENAME:-}" != trixie ] || [ "$(dpkg --print-architecture 2>/dev/null)" != arm64 ] || [ ! -f /boot/firmware/config.txt ]; then
    stop "shuffy needs Raspberry Pi OS Lite, 64-bit, Trixie. This is ${PRETTY_NAME:-something else}. Nothing was changed."
fi
[ "$(df -m --output=avail /opt | tail -1)" -ge 1000 ] || stop "shuffy needs 1 GB of free space on the card. Nothing was changed."
exec 9> /run/lock/shuffy-install
flock -n 9 || stop "Another installation is running."
MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)"
case "${SHUFFY_IMAGE:-}$MODEL" in
    1*|*"Zero 2"*) ;;
    *) echo "This is not a Raspberry Pi Zero 2 W (${MODEL:-unknown}). shuffy was made for that one; going on anyway." ;;
esac

SRC="$(cd "$(dirname "$0")" && pwd)"
HOME_OF=/opt/shuffy
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$SRC/pyproject.toml")"
[ -n "$VERSION" ] || stop "$SRC is not complete. Nothing was changed."

# -- packages --------------------------------------------------------------------------------------
say "Packages"
KEEP=/var/lib/shuffy-setup
mkdir -p "$KEEP"
if [ ! -e "$KEEP/brought" ]; then       # written once: after a power cut, half of them may be there already
    BROUGHT=
    for p in mpd bluez-alsa-utils; do
        [ "$(dpkg-query -W -f '${db:Status-Status}' $p 2>/dev/null)" = installed ] || BROUGHT="$BROUGHT,$p"
    done
    echo "${BROUGHT#,}" > "$KEEP/brought.new"; sync "$KEEP/brought.new"; mv "$KEEP/brought.new" "$KEEP/brought"
fi
export DEBIAN_FRONTEND=noninteractive
PACKAGES="python3-pil python3-luma.oled python3-jeepney python3-spidev python3-lgpio python3-evdev python3-pip
    mpd alsa-utils bluez bluez-alsa-utils libasound2-plugin-bluez raspi-utils network-manager"
dpkg --force-confold --configure -a     # an installation that was cut off
MISSING=
for p in $PACKAGES; do
    [ "$(dpkg-query -W -f '${db:Status-Status}' $p 2>/dev/null)" = installed ] || MISSING="$MISSING $p"
done
if [ -n "$MISSING" ]; then              # an update of shuffy alone needs no network
    APT="apt-get -q -o DPkg::Lock::Timeout=300"
    $APT update
    $APT install -y --no-install-recommends $MISSING
fi

# -- the program: complete next to the old one, then one move switches over --------------------------
say "Shuffy OS $VERSION"
NEW=$HOME_OF/versions/.new
rm -rf "$NEW"; mkdir -p "$NEW"
for part in shuffy apps etc; do cp -r --preserve=timestamps "$SRC/$part" "$NEW/$part"; done
find "$NEW" \( -name __pycache__ -o -name .DS_Store \) -prune -exec rm -rf {} +
echo "$VERSION" > "$NEW/VERSION"
chown -R root:root "$NEW"; chmod -R u=rwX,go=rX "$NEW"
if [ -d $HOME_OF/current/shuffy ] && diff -rq -x __pycache__ "$NEW" $HOME_OF/current/ >/dev/null; then
    rm -rf "$NEW"                       # it is this one already
else
    python3 -m compileall -q "$NEW/shuffy" "$NEW/apps"
    N=1; while [ -e "$HOME_OF/versions/$VERSION-$N" ]; do N=$((N + 1)); done
    sync -f "$NEW"
    mv "$NEW" "$HOME_OF/versions/$VERSION-$N"
    ln -sfn "versions/$VERSION-$N" $HOME_OF/current.new
    mv -T $HOME_OF/current.new $HOME_OF/current
    sync -f $HOME_OF
fi

# -- the system --------------------------------------------------------------------------------------
say "Settings of the system"
cd $HOME_OF/current
PYTHONPATH=$HOME_OF/current python3 -m shuffy.system_setup install --brought "$(cat "$KEEP/brought")"

OWNER="${SUDO_USER:-}"
[ -n "$OWNER" ] && [ "$OWNER" != root ] || OWNER="$(getent passwd 1000 | cut -d: -f1)"
GROUP=shuffy                            # who is in it may use the shuffy command, and put music on it, without sudo
FILES_GROUP=shuffy-files                 # apps with files-write run in it, so it may do nothing else
groupadd -f --system "$GROUP"
groupadd -f --system "$FILES_GROUP"
[ -z "$OWNER" ] || usermod -aG "$GROUP,$FILES_GROUP" "$OWNER"

MUSIC=/srv/music
SHARED=/srv/shuffy                      # the shared folder of apps
HOME_DIR="$([ -z "$OWNER" ] || getent passwd "$OWNER" | cut -d: -f6)"
say "Music: $MUSIC"
if [ ! -d "$MUSIC" ]; then
    mkdir -p "$MUSIC.new"
    chown "$OWNER:$GROUP" "$MUSIC.new"
    chmod 2775 "$MUSIC.new"             # after chown, which may take the 2 away
    mv "$MUSIC.new" "$MUSIC"            # last, so that a power cut leaves nothing half done
fi
if [ -d "$HOME_DIR" ] && [ ! -e "$HOME_DIR/Music" ] && [ ! -L "$HOME_DIR/Music" ]; then
    ln -s "$MUSIC" "$HOME_DIR/Music"
    chown -h "$OWNER" "$HOME_DIR/Music"
fi

# apps with files-write add and replace files: they may write into the folders, old files stay as they are
# (not on another disk below it, and a card without rights must not stop the installation)
find -H "$MUSIC" -xdev -type d -exec chgrp "$FILES_GROUP" {} + && find -H "$MUSIC" -xdev -type d -exec chmod g+ws {} + ||     # after chgrp, which may take the s away
    echo "Apps cannot save into every folder of $MUSIC." >&2
mkdir -p "$SHARED"
chown "$OWNER:$FILES_GROUP" "$SHARED"
chmod 2775 "$SHARED"
if [ ! -e "$SHARED/music" ] && [ ! -L "$SHARED/music" ]; then
    ln -s "$MUSIC" "$SHARED/music"
fi

# -- what is not needed any more ---------------------------------------------------------------------
rm -rf $HOME_OF/shuffy $HOME_OF/venv    # the old player
ls -dt $HOME_OF/versions/*/ | tail -n +3 | while read -r old; do
    [ "$(readlink -f "$old")" = "$(readlink -f $HOME_OF/current)" ] || rm -rf "$old"
done

if [ -z "${SHUFFY_IMAGE:-}" ]; then
    systemctl stop mpd.service mpd.socket 2>/dev/null || true       # Debian starts it at once, with its own settings
    [ -x /usr/bin/pinctrl ] || echo "pinctrl is missing: shuffy could not switch its power off. Install raspi-utils." >&2
    cat <<END

Shuffy OS $VERSION is installed. It starts when the Pi starts the next time:
    sudo poweroff
then hold the knob until the screen lights up.
To remove it: sudo shuffy uninstall
END
fi
