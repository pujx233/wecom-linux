#!/bin/sh
set -eu
test "$#" -eq 3 || {
  printf 'Usage: %s /absolute/wine-source.tar.gz /absolute/xlib-archives /absolute/new-output\n' "$0" >&2
  exit 2
}
archive=$1
xlib_archives=$2
output=$3
case "$archive:$xlib_archives:$output" in /*:/*:/*) ;; *) exit 2 ;; esac
test -f "$archive"
test -f "$xlib_archives/libx11_1.8.13.orig.tar.gz"
test -f "$xlib_archives/libx11_1.8.13-1ubuntu0.1.diff.gz"
test ! -e "$output"
root=$(CDPATH= cd -- "$(dirname -- "$(readlink -f -- "$0")")" && pwd)
spec="$root/../../packaging/release.json"
expected=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["wine_source_sha256"])' "$spec")
actual=$(sha256sum "$archive")
test "${actual%% *}" = "$expected"
mkdir -p "$output/source" "$output/build"
mkdir -p "$output/tmp"
export TMPDIR="$output/tmp"
tar -xf "$archive" --strip-components=1 -C "$output/source"
# MinGW writes the link time into PE headers. Use the pinned git archive's commit time.
SOURCE_DATE_EPOCH=$(stat -c %Y "$output/source/VERSION")
export SOURCE_DATE_EPOCH
while IFS= read -r patch_name; do
  patch --fuzz=0 -d "$output/source" -p1 < "$root/series/$patch_name"
done < "$root/series.txt"
private=${WECOM_PRIVATE_SOURCES:-$(dirname "$archive")/private}
bash "$root/build-private.sh" "$private" "$output/deps"
cd "$output/build"
bash "$root/configure-private.sh"
for feature in SONAME_LIBDBUS_1 SONAME_LIBXCOMPOSITE SONAME_LIBXRENDER HAVE_LIBXSHAPE \
               HAVE_X11_EXTENSIONS_SYNC_H \
               SONAME_LIBXRANDR SONAME_LIBXINERAMA HAVE_LINUX_VIDEODEV2_H SONAME_LIBV4L2; do
  grep -q "^#define $feature " include/config.h
done
make -j "${WECOM_BUILD_JOBS:-4}"
python3 "$root/../xlib/build.py" --archives "$xlib_archives" --output "$output/xlib"
python3 "$root/../../packaging/assemble-wine.py" --build "$output/build" \
  --xlib "$output/xlib/libX11.so.6" --registry "$output/deps/registry/lib/libxkbregistry.so.0" --output "$output/wine"
