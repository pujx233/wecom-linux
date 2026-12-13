#!/usr/bin/env bash
set -euo pipefail
: "${WECOM_PREFIX:?Set WECOM_PREFIX to the intended WeCom prefix}"
: "${WECOM_WINE_BIN:?Set WECOM_WINE_BIN to the private Wine runtime}"
: "${WECOM_WINESERVER:?Set WECOM_WINESERVER to the private Wine server}"
WECOM_PREFIX="$(cd -- "$WECOM_PREFIX" && pwd -P)"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ${WECOM_STARTUP_PREPARED:-0} != 1 ]]; then
  wecom_locale=$(python3 "$script_dir/select-locale.py")
  unset LC_ALL
  export LANG="$wecom_locale" LC_CTYPE="$wecom_locale" LC_MESSAGES="$wecom_locale"
fi
app="$WECOM_PREFIX/drive_c/Program Files (x86)/WXWork/WXWork.exe"
app_args=()
if [[ "${WECOM_CEF_IME_FIX:-1}" == 1 ]]; then
  # This CEF version supports IMM32; Wine's native IME updates use that interface.
  app_args+=(--disable-features=TSFImeSupport)
fi
test -f "$WECOM_PREFIX/system.reg"
test -f "$app"
overrides="$(cat "$script_dir/../configs/dll-overrides.txt")"
cd -- "$(dirname -- "$app")"
wine_env=(env -u LC_ALL -u WINEARCH -u WINESERVER -u WINELOADER -u WINELOADERNOEXEC -u WINEDLLPATH
  -u WINESERVERSOCKET
  WINEPREFIX="$WECOM_PREFIX" WINEDLLOVERRIDES="$overrides" WINEDEBUG="${WINEDEBUG:--all}")
wine_bin="$WECOM_WINE_BIN"
test -x "$wine_bin"
test -x "$WECOM_WINESERVER"
wine_env+=(WINESERVER="$WECOM_WINESERVER")
if [[ "${XDG_SESSION_TYPE:-}" == wayland && -n "${WAYLAND_DISPLAY:-}" && "${WECOM_SCREENCAST:-1}" == 1 ]]; then
  wine_env+=(WINE_X11_SCREENCAST="$script_dir/screencast.py")
else
  wine_env+=(WINE_X11_SCREENCAST=)
fi
if [[ "${WECOM_STARTUP_PREPARED:-0}" != 1 ]]; then
  python3 "$script_dir/prepare-startup.py" --prefix "$WECOM_PREFIX" \
    >>"$WECOM_PREFIX/wecom-startup.log" 2>&1
fi
if [[ -n "${WECOM_IBUS_XIM_HELPER:-}" ]]; then
  wine_env=(/usr/bin/python3 "$WECOM_IBUS_XIM_HELPER" "${wine_env[@]}")
fi
if [[ "${WECOM_REUSE_DESKTOP:-0}" != 1 ]]; then
  exec "${wine_env[@]}" "$wine_bin" explorer.exe /desktop 'C:\Program Files (x86)\WXWork\WXWork.exe' "${app_args[@]}"
fi
exec "${wine_env[@]}" "$wine_bin" "$app" "${app_args[@]}"
