#!/usr/bin/env bash
# Build private Unix dependencies from verified archives in an offline Wine SDK.
set -euo pipefail
archives=$(realpath "${1:?source directory}")
work=$(realpath -m "${2:?dependency build directory}")
root=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
jobs=${WECOM_BUILD_JOBS:-4}
(cd "$archives" && sha256sum -c "$root/private.sha256")
mkdir "$work"
cd "$work"
export CFLAGS="-O2 -fPIC -g0"
unpack() {
    local name=$1 src=$2 delta=${3:-} item rest
    mkdir "$name"
    tar xf "$archives/$src" --strip-components=1 -C "$name"
    if [[ $delta ]]; then
        tar xf "$archives/$delta" -C "$name"
        while read -r item rest; do
            [[ -n "$item" && $item != \#* ]] || continue
            patch --batch --fuzz=0 -d "$name" -p1 <"$name/debian/patches/$item"
        done <"$name/debian/patches/series"
    fi
}
build_media() {
    unpack nasm nasm_2.16.01.orig.tar.xz
    (cd nasm
     ./configure --prefix="$work/tools"
     make -j"$jobs" nasm
     install -Dm755 nasm "$work/tools/bin/nasm")
    export PATH="$work/tools/bin:$PATH"
    unpack ffmpeg ffmpeg-8.0.4.tar.xz
    (cd ffmpeg
     ./configure --prefix=/usr --enable-static --disable-shared \
       --enable-pic --disable-autodetect --enable-zlib --disable-programs --disable-doc --disable-debug \
       --disable-network --disable-avdevice --disable-avfilter --disable-swscale --disable-encoders \
       --disable-muxers --extra-cflags="$CFLAGS"
     make -j"$jobs"
     make DESTDIR="$work/ff" install-libs install-headers)
}
build_keyboard() {
    unpack libxml2 libxml2_2.15.2+dfsg.orig.tar.xz libxml2_2.15.2+dfsg-0.1ubuntu0.3.debian.tar.xz
    (cd libxml2
     ./configure --prefix="$work/xml" --sysconfdir=/etc --disable-shared --enable-static --with-pic \
       --without-python --without-modules --without-zlib
     make -j"$jobs"
     make install)
    unpack xkb libxkbcommon_1.4.0.orig.tar.xz
    (cd xkb
     patch --batch --fuzz=0 -p1 <"$root/xkbregistry-dtd.patch"
     export PKG_CONFIG_PATH="$work/xml/lib/pkgconfig"
     export LDFLAGS="-Wl,--exclude-libs,ALL"
     test "$(pkg-config --modversion libxml-2.0)" = 2.15.2
     meson setup build --prefix=/usr --libdir=lib --buildtype=release \
       -Denable-docs=false -Denable-x11=false -Denable-tools=false -Denable-wayland=false \
       -Denable-xkbregistry=true -Dxkb-config-root=/usr/share/X11/xkb -Dxkb-config-extra-path=/etc/xkb \
       -Dx-locale-root=/usr/share/X11/locale
     ninja -C build -j"$jobs" libxkbregistry.so.0.0.0
     install -Dm755 build/libxkbregistry.so.0.0.0 "$work/registry/lib/libxkbregistry.so.0"
     ln -sf libxkbregistry.so.0 "$work/registry/lib/libxkbregistry.so"
     install -Dm644 include/xkbcommon/xkbregistry.h "$work/registry/include/xkbcommon/xkbregistry.h")
}
build_pcap() {
    unpack libpcap libpcap_1.10.6.orig.tar.xz libpcap_1.10.6-1ubuntu1.2.debian.tar.xz
    (cd libpcap
     ./configure --prefix="$work/pcap" --disable-shared --without-libnl \
       --disable-dbus --disable-rdma --disable-usb --disable-bluetooth
     make -j"$jobs"
     make install)
}
build_media
build_keyboard
build_pcap
