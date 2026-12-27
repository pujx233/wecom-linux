#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export WECOM_PREFIX="${WECOM_PREFIX:-$root/prefix}"
export WECOM_WINE_BIN="$root/wine/bin/wine"
export WECOM_WINESERVER="$root/wine/bin/wineserver"
export WECOM_SHARED_CEF_IMAGE="${WECOM_SHARED_CEF_IMAGE:-1}"
export WECOM_SHARED_PE_IMAGE="${WECOM_SHARED_PE_IMAGE:-1}"
export WINE_IME_WINDOWLESS_CLASS=WeWorkWindow
export WINE_X11_OWNED_FRAME=1
export WINE_X11_FRAME_ATTACHED_CLASSES='PerryShadowWnd;TitleBarWindow'
export WINE_X11_FRAME_DECORATION_CLASSES=PerryShadowWnd
export WINE_X11_FRAME_CAPTION_CLASSES=TitleBarWindow
export WINE_X11_OVERLAY_EXE=wxwork.exe
export WINE_X11_OVERLAY_CLASSES=SnapshotWnd
export WINE_X11_OVERLAY_TOOL_CLASSES='WXworkWindow - SnapshotToolbarWindow;WXworkWindow'
export WINE_X11_SCREENCAST_EXE=wwmapp.exe
export WINE_X11_SCREENCAST_TRACKER=Qt5158QWindowIcon:screen_share_tracker
export WINE_X11_SCREENCAST_TOOLBAR='Qt5158QWindowToolSaveBits:共享工具栏'
export WINE_X11_CENTER_CLASSES=wwmapp.exe:Qt5158QWindowIcon
export WINE_X11_CENTER_ANCHOR_CLASSES=WeWorkWindow
export WINE_X11_CAPTURE_MENU_CLASSES=Qt5158QWindowPopupSaveBits
export WINE_DWM_DISABLE_COMPOSITION_EXE=wwmapp.exe
export WINE_WECOM_FIRST_PRESENT_ARGB=1
export WINE_X11_FIXED_TRANSIENT_ARGB=1
export WINE_X11_FIXED_TRANSIENT_UTILITY=1
export XMODIFIERS="${XMODIFIERS:-@im=ibus}"
unset WECOM_IBUS_XIM_HELPER WINE_X11_GNOME_TRAY_DPI WINE_X11_TRAY_ICONS
if [[ ${XDG_SESSION_TYPE:-} == wayland && :${XDG_CURRENT_DESKTOP:-}: == *:GNOME:* && -n ${DISPLAY:-} ]]; then
  scripts="$root/template/wecom-compat/scripts"
  # The GNOME panel uses stage coordinates even when the Wine prefix has a manual DPI.
  if dpi=$(python3 -B "$scripts/display_geometry.py") && [[ -n $dpi ]]; then
    export WINE_X11_GNOME_TRAY_DPI="$dpi"
    export WINE_X11_TRAY_ICONS="$root/template/wecom-compat/tray"
  fi
  if [[ -n ${XDG_RUNTIME_DIR:-} && $XMODIFIERS == '@im=ibus' && -x /usr/libexec/ibus-x11 ]]; then
    export WECOM_IBUS_XIM_HELPER="$scripts/ibus-xim.py"
  fi
fi
log_dir="${WECOM_LOG_DIR:-$root/logs}"
mkdir -p -- "$log_dir"
exec bash "$root/template/wecom-compat/scripts/launch-wecom.sh" >>"$log_dir/launch.log" 2>&1
