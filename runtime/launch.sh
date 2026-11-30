#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export WECOM_PREFIX="${WECOM_PREFIX:-$root/prefix}"
export WECOM_WINE_BIN="$root/wine/bin/wine"
export WECOM_WINESERVER="$root/wine/bin/wineserver"
export WECOM_WIN32U_PATH="$root/wine/lib/wine/x86_64-unix/win32u.so"
export WECOM_VPROT_FIX=0
export WECOM_IME_FIX="${WECOM_IME_FIX:-0}"
export WECOM_CEF_IME_FIX="${WECOM_CEF_IME_FIX:-1}"
export WECOM_SHARED_CEF_IMAGE="${WECOM_SHARED_CEF_IMAGE:-1}"
export WECOM_SHARED_PE_IMAGE="${WECOM_SHARED_PE_IMAGE:-1}"
export WECOM_EMBEDDED_UI_DPI_FIX="${WECOM_EMBEDDED_UI_DPI_FIX:-1}"
export WECOM_WINE_INITIAL_THREAD_DPI=1
export WINE_X11_OWNED_FRAME=1
export WINE_X11_FRAME_ATTACHED_CLASSES='PerryShadowWnd;TitleBarWindow'
export WINE_X11_FRAME_DECORATION_CLASSES=PerryShadowWnd
export WINE_X11_FRAME_RESIZE_CLASSES=TitleBarWindow
export WINE_WECOM_SHADOW_STACK=1
export WINE_WECOM_FIRST_PRESENT_ARGB=1
export WINE_X11_FIXED_TRANSIENT_ARGB=1
export WINE_X11_FIXED_TRANSIENT_UTILITY=1
export XMODIFIERS="${XMODIFIERS:-@im=ibus}"
unset WECOM_IBUS_XIM_HELPER
if [[ ${XDG_SESSION_TYPE:-} == wayland && :${XDG_CURRENT_DESKTOP:-}: == *:GNOME:* &&
      -n ${DISPLAY:-} && -n ${XDG_RUNTIME_DIR:-} && $XMODIFIERS == '@im=ibus' && -x /usr/libexec/ibus-x11 ]]; then
  export WECOM_IBUS_XIM_HELPER="$root/template/wecom-compat/scripts/ibus-xim.py"
fi
log_dir="${WECOM_LOG_DIR:-$root/logs}"
mkdir -p -- "$log_dir"
if [[ ${WECOM_MAIL_PRELOAD:-1} == 0 ]]; then
  mail_preload_image="$WECOM_PREFIX/drive_c/Program Files (x86)/WXWork/WXWork.exe"
  # Keep the opt-in tied to the exact executable supported by the Wine preload entries.
  if ! digest=$(sha256sum 2>/dev/null <"$mail_preload_image") ||
      [[ "${digest%% *}" != 04bcfc37e1f6a2b4e8fefd266ad6eafe0944ce9f7fe9b1dda05396cafc9f9c8b ]]; then
    export WECOM_MAIL_PRELOAD=1
    printf '%s\n' '当前企微版本不匹配，采用默认邮件预加载设置。' >>"$log_dir/launch.log"
  fi
fi
exec bash "$root/template/wecom-compat/scripts/launch-wecom.sh" >>"$log_dir/launch.log" 2>&1
