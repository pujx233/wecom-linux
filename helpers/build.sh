#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$root/.local-build/helpers}"
mkdir -p -- "$out"
epoch=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["helper_pe_timestamps"]["set-status-font.exe"])' \
  "$root/packaging/release.json")
SOURCE_DATE_EPOCH="$epoch" i686-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror -O2 \
  -ffreestanding -fno-stack-protector -nostdlib -Wl,--entry=_mainCRTStartup -Wl,--subsystem,console \
  "$root/helpers/set-status-font.c" -o "$out/set-status-font.exe" -lkernel32 -luser32
