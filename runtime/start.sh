#!/usr/bin/env bash
set -euo pipefail
export WECOM_SHARED_CEF_IMAGE="${WECOM_SHARED_CEF_IMAGE:-1}"
export WECOM_SHARED_PE_IMAGE="${WECOM_SHARED_PE_IMAGE:-1}"
unset WINEARCH WINESERVER WINELOADER WINELOADERNOEXEC WINEDLLPATH WINESERVERSOCKET
unset WECOM_REUSE_DESKTOP WECOM_STARTUP_PREPARED
# Wine regenerates locale-dependent font links when its ANSI codepage changes.
# Configure and upgrade the prefix in the same locale as launch-wecom.sh.
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
wecom_locale=$(python3 "$root/template/wecom-compat/scripts/select-locale.py")
unset LC_ALL
export LANG="$wecom_locale" LC_CTYPE="$wecom_locale" LC_MESSAGES="$wecom_locale"
export WINE_NATIVE_FILE_DIALOGS="${WINE_NATIVE_FILE_DIALOGS:-1}"
export WINE_NATIVE_FILE_MANAGER="${WINE_NATIVE_FILE_MANAGER:-1}"
state="${XDG_DATA_HOME:-$HOME/.local/share}/wecom"
mkdir -p -m 700 -- "$state"
exec 9>"$state/setup.lock"
flock 9
# Wine can start a long-lived Explorer during setup, so close fd 9 on direct Wine calls.
restored_registry=0
if [[ ! -f "$state/prefix/system.reg" ]]; then
  restore=()
  staging_parent="$state"
  if [[ -e "$state/prefix" || -L "$state/prefix" ]]; then
    target="$(realpath -e -- "$state/prefix")"
    if [[ ! -d "$target" ]]; then
      printf '企业微信用户目录无法恢复：%s 不是目录。\n' "$target" >&2
      exit 1
    fi
    python3 "$root/prefix-state.py" "$target" "$root/wine/bin/wineserver"
    restore=(--restore-to "$target")
    staging_parent="$target"
  fi
  temporary="$(mktemp -d "$staging_parent/setup.XXXXXXXX")"
  trap 'rm -rf -- "$temporary"' EXIT
  cp -a --reflink=auto --no-preserve=links -- "$root/template/." "$temporary/prefix"
  # Adapter resources are loaded from the installed package.
  rm -rf -- "$temporary/prefix/wecom-compat"
  python3 "$root/relocate-prefix.py" "$temporary/prefix" "$(id -un)" "${restore[@]}"
  if (( ! ${#restore[@]} )); then
    mv -T -- "$temporary/prefix" "$state/prefix"
  fi
  rm -rf -- "$temporary"
  trap - EXIT
  # Let Wine initialize the restored registry even when wine.inf has not changed.
  rm -f -- "$state/prefix/.update-timestamp"
  restored_registry=1
fi
read -r version revision < "$root/application-version"
if python3 "$root/prefix-state.py" "$state/prefix" "$root/wine/bin/wineserver"; then
  # Repair the idle prefix before the first Wine registry command.
  python3 "$root/template/wecom-compat/scripts/prepare-startup.py" \
    --prefix "$state/prefix" --prune-winebth --require-idle >>"$state/prefix/wecom-startup.log" 2>&1
  if (( restored_registry )); then
    WINEPREFIX="$state/prefix" WINESERVER="$root/wine/bin/wineserver" WINEDEBUG=-all \
      WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=' "$root/wine/bin/wine" wineboot --init 9>&-
    python3 "$root/prefix-state.py" "$state/prefix" "$root/wine/bin/wineserver"
  fi
  export WECOM_STARTUP_PREPARED=1
  python3 "$root/configure-prefix.py" "$root" "$state/prefix" --idle-checked --stage-settings
  marker="$state/prefix/.wecom-application"
  content="$(cat "$root/template/wecom-compat/configs/application.sha256")"
  installed="$state/prefix/.wecom-application.sha256"
  current="$(cat "$marker" 2>/dev/null || true)"
  # An older launcher can replace the files and release marker without updating the digest.
  if [[ -z "$current" ]] || { [[ "$current" != "$revision" || -f "$installed" ]] &&
                               [[ "$(cat "$installed" 2>/dev/null || true)" != "$current $content" ]]; }; then
    # An existing prefix owns account data; update only the packaged application files.
    rm -f -- "$marker"
    app='drive_c/Program Files (x86)/WXWork'
    backup='AppData/Roaming/Tencent/WeMail/WeMailBak/Base'
    mail_target="$state/prefix/drive_c/users/$(id -un)/$backup"
    mkdir -p -- "$state/prefix/$app" "$mail_target"
    cp -a --reflink=auto --no-preserve=links --remove-destination -- \
      "$root/template/$app/." "$state/prefix/$app/"
    cp -a --reflink=auto --no-preserve=links --remove-destination -- \
      "$root/template/drive_c/users/wecom/$backup/." "$mail_target/"
    for setting in "Version=$version" "WeMeetDir=C:\\Program Files (x86)\\WXWork\\$version\\WeMeet"; do
      WINEPREFIX="$state/prefix" WINESERVER="$root/wine/bin/wineserver" WINEDEBUG=-all \
        "$root/wine/bin/wine" reg add 'HKCU\Software\Tencent\WXWork' \
        /v "${setting%%=*}" /t REG_SZ /d "${setting#*=}" /f /reg:32 9>&-
    done
  fi
  python3 "$root/patch-wemail.py" --prefix "$state/prefix"
  mv -fT -- "$state/prefix/.wecom-display-fonts.new" "$state/prefix/.wecom-display-fonts.json"
  if [[ ! -f "$marker" || "$current" != "$revision" ]]; then
    # A runtime-only upgrade reuses the application files but must still retire old adapters.
    rm -rf -- "$state/prefix/wecom-compat/scripts" "$state/prefix/wecom-compat/configs"
    printf '%s %s\n' "$revision" "$content" > "$installed.new"
    mv -fT -- "$installed.new" "$installed"
    printf '%s\n' "$revision" > "$marker.new"
    mv -fT -- "$marker.new" "$marker"
  fi
else
  status=$?
  if [[ "$status" != 124 ]]; then
    exit "$status"
  fi
  if [[ "$(cat "$state/prefix/.wecom-application" 2>/dev/null || true)" != "$revision" ]]; then
    printf '%s\n' '企业微信已更新安装包；请关闭正在运行的企业微信后重新打开。' >&2
    exit 1
  fi
  if python3 "$root/prefix-state.py" --wecom-running "$state/prefix"; then
    # The running client already has an Explorer desktop. Wait for WeCom's own
    # second instance to finish forwarding this activation before returning.
    export WECOM_REUSE_DESKTOP=1
  else
    status=$?
    if [[ "$status" != 1 ]]; then
      exit "$status"
    fi
  fi
fi
export WECOM_PREFIX="$state/prefix"
export WECOM_LOG_DIR="$state/logs"
if [[ "${WECOM_REUSE_DESKTOP:-0}" != 1 ]]; then
  exec python3 "$root/prefix-state.py" --launch "$state/prefix"
fi
exec 9>&-
exec bash "$root/launch.sh"
