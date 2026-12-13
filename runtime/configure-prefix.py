#!/usr/bin/env python3
"""Apply desktop DPI and packaged fonts to an idle WeCom prefix."""
import argparse
import ctypes
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import struct
import sys
import tempfile


def xsettings_dpi(data):
    if len(data) < 12 or data[0] not in (0, 1):
        return None
    order = '<' if data[0] == 0 else '>'
    offset = 12
    settings = {}
    try:
        for _ in range(struct.unpack_from(order + 'I', data, 8)[0]):
            kind, length = struct.unpack_from(order + 'BxH', data, offset)
            offset += 4
            name = data[offset:offset + length]
            offset = (offset + length + 3) & ~3
            offset += 4  # last-change serial
            if kind == 0:
                value = struct.unpack_from(order + 'i', data, offset)[0]
                offset += 4
                if name in (b'Xft/DPI', b'Gdk/UnscaledDPI', b'Gdk/WindowScalingFactor') and value > 0:
                    settings[name] = value
            elif kind == 1:
                length = struct.unpack_from(order + 'I', data, offset)[0]
                offset = (offset + 4 + length + 3) & ~3
            elif kind == 2:
                offset += 8
            else:
                return None
            if offset > len(data):
                return None
    except struct.error:
        return None
    # GTK uses UnscaledDPI when provided, then scales the entire surface. XFCE
    # publishes Xft/DPI and WindowScalingFactor separately; GNOME also publishes
    # UnscaledDPI, so its already-scaled Xft/DPI must not be multiplied again.
    dpi = settings.get(b'Gdk/UnscaledDPI', settings.get(b'Xft/DPI'))
    scale = settings.get(b'Gdk/WindowScalingFactor', 1)
    if dpi is None and b'Gdk/WindowScalingFactor' not in settings:
        return None
    return round((dpi if dpi is not None else 96 * 1024) * scale / 1024)


def x11_dpi():
    x11 = ctypes.CDLL('libX11.so.6')
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
    x11.XDefaultScreen.restype = ctypes.c_int
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XGetSelectionOwner.restype = ctypes.c_ulong
    x11.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long,
                                     ctypes.c_long, ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                     ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
                                     ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XResourceManagerString.argtypes = [ctypes.c_void_p]
    x11.XResourceManagerString.restype = ctypes.c_char_p
    display = x11.XOpenDisplay(None)
    if not display:
        raise RuntimeError('Cannot detect desktop DPI without an X11 display; set WECOM_DPI explicitly')
    try:
        atom = x11.XInternAtom(display, f'_XSETTINGS_S{x11.XDefaultScreen(display)}'.encode(), False)
        owner = x11.XGetSelectionOwner(display, atom)
        if owner:
            atom = x11.XInternAtom(display, b'_XSETTINGS_SETTINGS', False)
            actual, format_ = ctypes.c_ulong(), ctypes.c_int()
            count, after, data = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
            status = x11.XGetWindowProperty(display, owner, atom, 0, 65536, False, 0, ctypes.byref(actual),
                                            ctypes.byref(format_), ctypes.byref(count), ctypes.byref(after),
                                            ctypes.byref(data))
            try:
                if status == 0 and format_.value == 8 and not after.value and data:
                    dpi = xsettings_dpi(ctypes.string_at(data, count.value))
                    if dpi:
                        return dpi
            finally:
                if data:
                    x11.XFree(data)
        resources = (x11.XResourceManagerString(display) or b'').decode('latin-1')
        match = re.search(r'^Xft\.dpi:\s*([\d.]+)\s*$', resources, re.MULTILINE)
        return round(float(match[1])) if match else None
    finally:
        x11.XCloseDisplay(display)


def output_dpi(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=3)
        data = json.loads(result.stdout)
        if command[0] == 'niri':
            scale = data['logical']['scale']
        else:
            outputs = [output for output in data['outputs'] if output['enabled']]
            if not outputs:
                return None
            scale = next((output for output in outputs if output.get('priority') == 1), outputs[0])['scale']
        if type(scale) not in (float, int) or not 0.5 <= scale <= 8:
            raise ValueError('Invalid output scale')
        return round(96 * scale)
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
        print(f'{command[0]} DPI probe failed ({error})', file=sys.stderr)
        return None


def desktop_dpi():
    dpi = x11_dpi()
    if dpi:
        return dpi
    if os.environ.get('NIRI_SOCKET'):
        dpi = output_dpi(['niri', 'msg', '--json', 'focused-output'])
        if dpi:
            return dpi
    if 'KDE' in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':') and shutil.which('kscreen-doctor'):
        dpi = output_dpi(['kscreen-doctor', '-j'])
        if dpi:
            return dpi
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        pass
    else:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            state = bus.call_sync('org.gnome.Mutter.DisplayConfig', '/org/gnome/Mutter/DisplayConfig',
                                  'org.gnome.Mutter.DisplayConfig', 'GetCurrentState', None, None,
                                  Gio.DBusCallFlags.NONE, 3000, None).unpack()
            if os.environ.get('XDG_SESSION_TYPE') == 'wayland':
                try:
                    from display_geometry import gnome_outputs, x11_monitors, xwayland_dpi
                    dpi = xwayland_dpi(x11_monitors(), gnome_outputs(state))
                except (AttributeError, ImportError, KeyError, OSError, TypeError, ValueError):
                    dpi = None
                if dpi:
                    return dpi
            if state[2]:
                logical = next((monitor for monitor in state[2] if monitor[4]), state[2][0])
                return round(96 * logical[2])
        except GLib.Error:
            pass  # Other desktops need not expose Mutter's display service.
    return 96


def registry_dword(text, key, name):
    section = '[' + key.replace('\\', '\\\\') + ']'
    header = re.search('^' + re.escape(section) + r'(?=\s|$)', text, re.MULTILINE | re.IGNORECASE)
    if not header:
        return None
    end = text.find('\n[', header.end())
    values = text[header.end():end if end >= 0 else None]
    match = re.search(r'^"' + re.escape(name) + r'"=dword:([0-9a-f]+)$', values, re.MULTILINE | re.IGNORECASE)
    return int(match[1], 16) if match else None


def configure(root, prefix, idle_checked=False, stage_settings=False):
    from prefix_processes import State, prefix_state, wait_idle

    wine = root / 'wine/bin/wine'
    server = root / 'wine/bin/wineserver'
    env = os.environ | {'WINEPREFIX': str(prefix), 'WINESERVER': str(server), 'WINEDEBUG': '-all',
                        'WINEDLLOVERRIDES': 'mscoree,mshtml,winemenubuilder='}
    if not idle_checked:
        idle = subprocess.run(['timeout', '3', str(server), '-w'], env=env)
        if idle.returncode == 124:
            return  # An already running client keeps its current configuration.
        idle.check_returncode()
    stamp = prefix / '.wecom-display-fonts.json'
    previous = json.loads(stamp.read_text()) if stamp.exists() else {}
    user_reg = (prefix / 'user.reg').read_text(encoding='utf-8', errors='replace')
    system_reg = (prefix / 'system.reg').read_text(encoding='utf-8', errors='replace')
    current = registry_dword(user_reg, r'Control Panel\Desktop', 'LogPixels') or None
    override = os.environ.get('WECOM_DPI')
    # A failed upgrade can leave the registry ahead of the committed application settings.
    managed = current == previous.get('pending_dpi') or (
        not previous.get('manual') and current == previous.get('dpi', 192))
    manual = current is not None and not override and not managed
    if manual:
        dpi, dpi_mode = current, 'manual'
    elif override and override != 'auto':
        dpi, dpi_mode = int(override), 'WECOM_DPI'
    else:
        dpi, dpi_mode = desktop_dpi(), 'desktop'
    if not isinstance(dpi, int) or not 48 <= dpi <= 768:
        raise ValueError('WECOM_DPI must be an integer between 48 and 768, or auto')
    track_dpi = int(dpi_mode == 'desktop' and os.environ.get('WECOM_TRACK_DESKTOP_DPI') == '1' and
                    os.environ.get('XDG_SESSION_TYPE') == 'wayland' and
                    'GNOME' in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':'))
    configs = root / 'template/wecom-compat/configs'
    font_configs = [configs / name for name in ('fonts-install.reg', 'fonts-replacements.reg')]
    font_revision = hashlib.sha256((root / 'application-version').read_bytes() +
                                  b''.join(path.read_bytes() for path in font_configs)).hexdigest()
    fonts = root / 'template/drive_c/windows/Fonts'
    runtime_revision = (root / 'wine-runtime-id').read_text().strip()
    modules = json.loads((root / 'wine-prefix-files.json').read_text())
    replacements = [(prefix / target, root / source) for target, source in modules.items()
                    if previous.get('runtime') != runtime_revision or not (prefix / target).is_file()
                    or not filecmp.cmp(root / source, prefix / target, shallow=False)]
    destination = prefix / 'drive_c/windows/Fonts'
    locale_name = env.get('LC_ALL') or env.get('LC_CTYPE') or env.get('LANG') or 'C'
    update_fonts = (previous.get('locale') != locale_name or previous.get('fonts') != font_revision or
                    any(not (destination / path.name).is_file() for path in fonts.iterdir() if path.is_file()))
    image_options = r'Software\Microsoft\Windows NT\CurrentVersion\Image File Execution Options'
    settings = (
        ('HKEY_CURRENT_USER', r'Control Panel\Desktop', 'LogPixels', dpi),
        ('HKEY_CURRENT_USER', r'Software\Wine\Fonts', 'LogPixels', dpi),
        ('HKEY_CURRENT_USER', r'Software\Wine\X11 Driver', 'TrackDesktopDpi', track_dpi),
        ('HKEY_LOCAL_MACHINE', image_options + r'\WeMail.exe', 'dpiAwareness', 1),
        ('HKEY_LOCAL_MACHINE', image_options + r'\FlutterPlugins.exe', 'dpiAwareness', 1),
        ('HKEY_LOCAL_MACHINE', image_options + r'\wwmapp.exe', 'wineInitialThreadDpiAwareness', 3),
    )
    registry_text = {'HKEY_CURRENT_USER': user_reg, 'HKEY_LOCAL_MACHINE': system_reg}
    registry_updates = [(hive, key, name, value) for hive, key, name, value in settings
                        if registry_dword(registry_text[hive], key, name) != value]
    rich_edit = r'Software\Wine\AppDefaults\WXWork.exe\RichEdit'
    if registry_dword(user_reg, rich_edit, 'DuiLibIMEContext') is not None:
        registry_updates.append(('HKEY_CURRENT_USER', rich_edit, 'DuiLibIMEContext', None))
    if registry_dword(system_reg, image_options + r'\wwmapp.exe', 'dpiAwareness') == 0:
        registry_updates.append(('HKEY_LOCAL_MACHINE', image_options + r'\wwmapp.exe', 'dpiAwareness', None))
    if not idle_checked and (update_fonts or registry_updates):
        subprocess.run([sys.executable, str(root / 'template/wecom-compat/scripts/prepare-startup.py'),
                        '--prefix', str(prefix), '--require-idle'], check=True)
    if prefix_state(prefix) != State.IDLE:
        raise SystemExit('Wine prefix is active or could not be inspected.')

    # A subsequent launch must not trust a revision whose files were only partially replaced.
    pending = stamp.with_suffix('.new')
    if replacements:
        previous.pop('runtime', None)
    if update_fonts:
        previous.pop('fonts', None)
    # Record intent before importing LogPixels. Only an exact match can resume automatic tracking.
    changing_dpi = current != dpi
    if changing_dpi:
        previous['pending_dpi'] = dpi
    if changing_dpi or ((replacements or update_fonts) and stamp.exists()):
        pending.write_text(json.dumps(previous) + '\n')
        os.replace(pending, stamp)
    for target, source in replacements:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + '.wecom-new')
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    if update_fonts or registry_updates:
        try:
            if update_fonts:
                destination.mkdir(exist_ok=True)
                for path in fonts.iterdir():
                    if path.is_file():
                        temporary = destination / (path.name + '.wecom-new')
                        shutil.copy2(path, temporary)
                        os.replace(temporary, destination / path.name)
                for path in font_configs:
                    subprocess.run([str(wine), 'reg', 'import', str(path)], env=env, check=True)
            if registry_updates:
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-16', suffix='.reg') as registry:
                    registry.write('Windows Registry Editor Version 5.00\n\n')
                    for hive, key, name, value in registry_updates:
                        encoded = '-' if value is None else f'dword:{value:08x}'
                        registry.write(f'[{hive}\\{key}]\n"{name}"={encoded}\n\n')
                    registry.flush()
                    subprocess.run([str(wine), 'reg', 'import', registry.name], env=env, check=True)
        finally:
            if wait_idle(prefix, server):
                raise SystemExit('Wine prefix did not become idle after registry import.')
    pending.write_text(json.dumps({'dpi': dpi, 'manual': manual, 'fonts': font_revision, 'locale': locale_name,
                                  'runtime': runtime_revision}) + '\n')
    if not stage_settings:
        os.replace(pending, stamp)
    print(f'WeCom prefix: {dpi} DPI ({dpi_mode}), fonts {"updated" if update_fonts else "current"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('--idle-checked', action='store_true',
                        help='Caller holds the setup lock and prepared the prefix')
    parser.add_argument('--stage-settings', action='store_true',
                        help='Let the launcher commit settings after updating application files')
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    sys.path.insert(0, str(root / 'template/wecom-compat/scripts'))
    configure(root, args.prefix.resolve(strict=True), args.idle_checked, args.stage_settings)
