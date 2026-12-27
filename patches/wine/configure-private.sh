#!/usr/bin/env bash
# Run in Wine's out-of-tree build directory, next to source/ and deps/.
set -euo pipefail
deps=$(realpath ../deps)
ff=$deps/ff/usr/lib
export CFLAGS="-O2 -g0" CROSSCFLAGS="-O2 -g0"
export FFMPEG_CFLAGS="-I$deps/ff/usr/include"
export FFMPEG_LIBS="-Wl,--exclude-libs,ALL -Wl,--start-group $ff/libavformat.a $ff/libavcodec.a \
$ff/libswresample.a $ff/libavutil.a -Wl,--end-group -lm -latomic -lpthread -lz"
export PCAP_CFLAGS="-I$deps/pcap/include" PCAP_LIBS="-Wl,--exclude-libs,ALL $deps/pcap/lib/libpcap.a"
export XKBREGISTRY_CFLAGS="-I$deps/registry/include" XKBREGISTRY_LIBS="-L$deps/registry/lib -lxkbregistry"
../source/configure --prefix=/opt/apps/com.qq.wecom.spark/files/wine --enable-archs=i386,x86_64 \
    --disable-tests --with-x --with-wayland --with-opencl --with-ffmpeg --with-pcap
grep -q '^#define HAVE_FFMPEG 1' include/config.h
grep -q '^#define HAVE_LIBAVCODEC_BSF_H 1' include/config.h
grep -q '^#define SONAME_LIBXKBREGISTRY "libxkbregistry.so.0"' include/config.h
grep -q '^#define SONAME_LIBODBC "libodbc.so.2"' include/config.h
