#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$root/.local-build/helpers}"
mkdir -p -- "$out"
gcc -std=c11 -shared -fPIC -Wall -Wextra -Werror -O2 \
  "$root/helpers/ime-bridge.c" -o "$out/ime-bridge.so" -ldl
clang="${CLANG:-clang-21}"
if [[ -z "${CLANG:-}" ]] && ! command -v "$clang" >/dev/null; then
  clang=clang
fi
for helper in titlebar-managed set-status-font; do
  epoch=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["helper_pe_timestamps"][sys.argv[2]])' \
    "$root/packaging/release.json" "$helper.exe")
  "$clang" --target=i686-pc-windows-msvc -ffreestanding -fno-stack-protector \
    -Wall -Wextra -Werror -Wno-unused-parameter \
    -c "$root/helpers/$helper.c" -o "$out/$helper.obj"
  SOURCE_DATE_EPOCH="$epoch" i686-w64-mingw32-gcc -nostdlib -Wl,--entry=_mainCRTStartup -Wl,--subsystem,console \
    "$out/$helper.obj" -o "$out/$helper.exe" -lkernel32 -luser32
done
