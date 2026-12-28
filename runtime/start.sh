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
  if [[ -e "$state/prefix" || -L "$state/prefix" ]]; then
    target="$(realpath -e -- "$state/prefix")"
    if [[ ! -d "$target" ]]; then
      printf '企业微信用户目录无法恢复：%s 不是目录。\n' "$target" >&2
      exit 1
    fi
    python3 "$root/prefix-state.py" "$target" "$root/wine/bin/wineserver"
    python3 "$root/relocate-prefix.py" "$root/template" "$(id -un)" --restore-to "$target"
  else
    temporary="$(mktemp -d "$state/setup.XXXXXXXX")"
    trap 'rm -rf -- "$temporary"' EXIT
    cp -a --reflink=auto --no-preserve=links -- "$root/template/." "$temporary/prefix"
    # Adapter resources are loaded from the installed package.
    rm -rf -- "$temporary/prefix/wecom-compat"
    python3 "$root/relocate-prefix.py" "$temporary/prefix" "$(id -un)"
    mv -T -- "$temporary/prefix" "$state/prefix"
    rmdir -- "$temporary"
    trap - EXIT
  fi
  # Let Wine initialize the restored registry even when wine.inf has not changed.
  rm -f -- "$state/prefix/.update-timestamp"
  restored_registry=1
fi
read -r version revision < "$root/application-version"
client=$(python3 "$root/prefix-state.py" --startup "$state/prefix" "$revision")
if [[ "$client" == IDLE ]]; then
  # Repair the idle prefix before the first Wine registry command.
  prepare_args=(--prefix "$state/prefix" --prune-devices --require-idle)
  if [[ "${WECOM_PRUNE_DUMPS:-1}" == 1 ]]; then
    prepare_args+=(--prune-dumps)
  fi
  python3 "$root/template/wecom-compat/scripts/prepare-startup.py" \
    "${prepare_args[@]}" >>"$state/prefix/wecom-startup.log" 2>&1
  if (( restored_registry )); then
    WINEPREFIX="$state/prefix" WINESERVER="$root/wine/bin/wineserver" WINEDEBUG=-all \
      WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=' "$root/wine/bin/wine" wineboot --init 9>&-
    WINEPREFIX="$state/prefix" timeout 15 "$root/wine/bin/wineserver" -w 9>&-
  fi
  python3 "$root/configure-prefix.py" "$root" "$state/prefix" --idle-checked --stage-settings
  marker="$state/prefix/.wecom-application"
  content="$(cat "$root/template/wecom-compat/configs/application.sha256")"
  installed="$state/prefix/.wecom-application.sha256"
  current="$(cat "$marker" 2>/dev/null || true)"
  app='drive_c/Program Files (x86)/WXWork'
  # An older launcher can replace the files and release marker without updating the digest.
  if [[ -z "$current" || ! -f "$state/prefix/$app/WXWork.exe" ||
        "$(cat "$installed" 2>/dev/null || true)" != "$current $content" ]]; then
    # An existing prefix owns account data; update only the packaged application files.
    rm -f -- "$marker"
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
  if [[ -d "$state/prefix/$app" ]]; then
    if [[ "${WECOM_DISABLE_UPDATER:-0}" == 1 ]]; then
      while IFS= read -r -d '' upgrader; do
        mv -f -- "$upgrader" "$upgrader.wecom-disabled"
      done < <(find "$state/prefix/$app" -type f -iname 'WXWorkUpgrader.exe' -print0 2>/dev/null || true)
    else
      while IFS= read -r -d '' upgrader; do
        target="${upgrader%.wecom-disabled}"
        if [[ -e "$target" ]]; then
          rm -f -- "$upgrader"
        else
          mv -- "$upgrader" "$target"
        fi
      done < <(find "$state/prefix/$app" -type f -iname 'WXWorkUpgrader.exe.wecom-disabled' -print0 2>/dev/null || true)
    fi
  fi
  python3 "$root/patch-wemail.py" --prefix "$state/prefix"
  settings="$state/prefix/.wecom-display-fonts"
  if [[ -f "$settings.new" ]]; then
    mv -fT -- "$settings.new" "$settings.json"
  fi
  if [[ ! -f "$marker" || "$current" != "$revision" ]]; then
    # A runtime-only upgrade reuses the application files but must still retire old adapters.
    rm -rf -- "$state/prefix/wecom-compat/scripts" "$state/prefix/wecom-compat/configs"
    printf '%s %s\n' "$revision" "$content" > "$installed.new"
    mv -fT -- "$installed.new" "$installed"
    printf '%s\n' "$revision" > "$marker.new"
    mv -fT -- "$marker.new" "$marker"
  fi
elif [[ "$client" == WECOM ]]; then
  export WECOM_REUSE_DESKTOP=1
fi
# The desktop launcher already selected the locale and checked prefix state under setup.lock.
# Only an idle prefix may be repaired, even if a different client still owns the desktop.
export WECOM_STARTUP_PREPARED=1
export WECOM_PREFIX="$state/prefix"
export WECOM_LOG_DIR="$state/logs"
if [[ "${WECOM_REUSE_DESKTOP:-0}" != 1 ]]; then
  exec python3 "$root/prefix-state.py" --launch "$state/prefix"
fi
exec 9>&-
exec bash "$root/launch.sh"
