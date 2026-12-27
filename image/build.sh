#!/bin/sh
# Makes the SD card image: Raspberry Pi OS Lite with shuffy installed. On Linux on an ARM computer, as root:
#
#   sudo image/build.sh <official .img.xz, see base.txt> <shuffy.tar.gz from tools/make_release.py> <folder for the result>
#
# The result is shuffy-<version>.img.xz and shuffy-os.rpi-imager-manifest, which Raspberry Pi Imager opens with a double-click.
# It needs 8 GB of space, the internet for Debian's packages, and the programs xz, sfdisk, losetup and resize2fs.
set -eu

stop() { echo "$*" >&2; exit 1; }
say() { echo "== $*"; }
[ $# -eq 3 ] || stop "sudo image/build.sh <official .img.xz> <shuffy.tar.gz> <folder>"
[ "$(id -u)" -eq 0 ] || stop "It needs root, to mount the image."
[ "$(uname -m)" = aarch64 ] || stop "It runs programs from the image, so it needs an ARM computer with 64 bits."

HERE="$(cd "$(dirname "$0")" && pwd)"
OFFICIAL="$(realpath "$1")"; SHUFFY="$(realpath "$2")"; mkdir -p "$3"; OUT="$(realpath "$3")"
{ read -r _; read -r SUM; } < "$HERE/base.txt"
say "Checking the official image"
echo "$SUM  $OFFICIAL" | sha256sum -c --quiet || stop "This is not the image that base.txt describes."

IMG="$OUT/work.img"; ROOT="$OUT/mounted"; LOOP=
clean() {
    code=$?
    trap - EXIT HUP INT TERM
    if mountpoint -q "$ROOT"; then umount -R "$ROOT" || umount -Rl "$ROOT"; fi
    [ -z "$LOOP" ] || losetup -d "$LOOP" || true
    rmdir "$ROOT" 2>/dev/null || true
    rm -f "$IMG"
    exit $code
}
trap clean EXIT
trap 'exit 1' HUP INT TERM

say "Unpacking it and making room"
xz -dc "$OFFICIAL" > "$IMG"
truncate -s +1536M "$IMG"
echo ", +" | sfdisk -q --no-reread -N 2 "$IMG"
LOOP="$(losetup --show -Pf "$IMG")"
e2fsck -fp "${LOOP}p2" || [ $? -eq 1 ]
resize2fs "${LOOP}p2" 2>/dev/null
mkdir -p "$ROOT"
mount -o discard "${LOOP}p2" "$ROOT"
mount "${LOOP}p1" "$ROOT/boot/firmware"
mount -t proc proc "$ROOT/proc"; mount -t sysfs -o ro sys "$ROOT/sys"; mount -t tmpfs tmp "$ROOT/tmp"; mount -t tmpfs run "$ROOT/run"
mount --bind /dev "$ROOT/dev"; mount -t devpts -o ptmxmode=666 pts "$ROOT/dev/pts"
mkdir -p "$ROOT/run/lock"

say "Installing shuffy"
RESOLV="$ROOT/etc/resolv.conf"          # the image needs the internet for a moment
[ ! -e "$RESOLV" ] && [ ! -L "$RESOLV" ] || mv "$RESOLV" "$RESOLV.official"
cp -L /etc/resolv.conf "$RESOLV"
tar -xzf "$SHUFFY" -C "$ROOT/tmp"
VERSION="$(cat "$ROOT/tmp/shuffy/VERSION")"
chroot "$ROOT" /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 SHUFFY_IMAGE=1 \
    sh /tmp/shuffy/software/install.sh < /dev/null
rm "$RESOLV"
[ ! -e "$RESOLV.official" ] && [ ! -L "$RESOLV.official" ] || mv "$RESOLV.official" "$RESOLV"

say "Cleaning up"
chroot "$ROOT" apt-get clean
rm -rf "$ROOT"/var/lib/apt/lists/* "$ROOT"/var/cache/apt/*.bin "$ROOT"/var/cache/debconf/*-old "$ROOT"/var/lib/dpkg/*-old "$ROOT"/var/cache/ldconfig/aux-cache \
    "$ROOT"/root/.cache "$ROOT"/root/.bash_history "$ROOT"/etc/ssh/ssh_host_* "$ROOT"/var/lib/systemd/random-seed "$ROOT"/var/lib/dbus/machine-id
find "$ROOT/var/log" -type f -delete
echo uninitialized > "$ROOT/etc/machine-id"     # as in the official image: systemd makes a new one at the first start

say "Making it small"
fstrim "$ROOT"
umount -R "$ROOT"
e2fsck -fp "${LOOP}p2" || [ $? -eq 1 ]
resize2fs -M "${LOOP}p2" 2>/dev/null
blocks() { dumpe2fs -h "${LOOP}p2" 2>/dev/null | sed -n "s/^$1: *//p"; }
SIZE=$(( ($(blocks "Block count") * $(blocks "Block size") / 1048576 + 250) * 2048 ))       # and 250 MB free, in case the enlarging fails
START="$(sfdisk -d "$IMG" | sed -n 's/.*img2 : start= *\([0-9]*\),.*/\1/p')"
resize2fs "${LOOP}p2" "${SIZE}s" 2>/dev/null
losetup -d "$LOOP"; LOOP=
echo ", $SIZE" | sfdisk -q --no-reread -N 2 "$IMG"
truncate -s $(( (START + SIZE) * 512 )) "$IMG"

say "Packing it"
xz -T0 -c "$IMG" > "$OUT/shuffy-$VERSION.img.xz.new"
mv "$OUT/shuffy-$VERSION.img.xz.new" "$OUT/shuffy-$VERSION.img.xz"
python3 "$HERE/manifest.py" "$VERSION" "$(date -u +%F)" "https://github.com/CJBrandi/shuffy/releases/download/v$VERSION/shuffy-$VERSION.img.xz" \
    "$OUT/shuffy-$VERSION.img.xz" "$IMG" > "$OUT/shuffy-os.rpi-imager-manifest"
ls -l "$OUT"
