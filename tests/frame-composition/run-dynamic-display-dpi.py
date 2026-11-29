#!/usr/bin/env python3
"""Verify desktop DPI changes for new and existing windows in the same Wine process."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time

from gi.repository import Gio, GLib
from PIL import Image

from isolated import desktop
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True)
(qa / '.wecom-frame-qa').touch()
os.environ['WECOM_QA_ROOT'] = str(qa)

source = Path(__file__).with_name('dynamic-display-dpi.c')
probes = {}
for bits, tool in [(32, 'i686'), (64, 'x86_64')]:
    probe = probes[bits] = qa / f'dynamic-dpi-{bits}.exe'
    subprocess.run([f'{tool}-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                    '-o', str(probe), '-lshcore', '-luser32', '-lgdi32'], check=True)

service = 'org.gnome.Mutter.DisplayConfig'
location = '/org/gnome/Mutter/DisplayConfig'
wine, server = runtime / 'bin/wine', runtime / 'bin/wineserver'
cases, existing_windows = [], []
with desktop(qa, '1920x1080', second_monitor='3840x2160', boot_wine=False) as env, (qa / 'wine.log').open('w') as log:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(server), WINEDEBUG='-all',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    bus = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

    def run(*argv):
        subprocess.run(argv, env=env, stdout=log, stderr=log, check=True, timeout=45)

    def call(method, params=None):
        return bus.call_sync(service, location, service, method, params, None, Gio.DBusCallFlags.NONE, 5000, None)

    def apply_scale(factor):
        serial, outputs, _, _ = call('GetCurrentState').unpack()
        monitors = sorted((spec[0], next(mode for mode in modes if mode[6].get('is-current')))
                          for spec, modes, _ in outputs)
        assert len(monitors) == 2, monitors
        left, right = monitors
        config = [(0, 0, factor, 0, True, [(left[0], left[1][0], {})]),
                  (round(left[1][1] / factor), 0, factor, 0, False, [(right[0], right[1][0], {})])]
        call('ApplyMonitorsConfig', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})', (serial, 1, config, {})))
        return left[0]

    def publish_dpi(factor, suffix=''):
        # Publish the setting separately from RandR, as the GNOME XSettings daemon does.
        run('xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
            f'Xft.dpi:\t{int(96 * factor)}{suffix}\n')

    def scale(factor):
        monitor = apply_scale(factor)
        publish_dpi(factor)
        return monitor

    def receive(app, timeout=10):
        if not select.select([app.stdout], [], [], timeout)[0]:
            raise TimeoutError('DPI probe did not report an event')
        return json.loads(app.stdout.readline())

    def geometry(xid):
        info = subprocess.check_output(['xwininfo', '-id', str(xid)], env=env, text=True, timeout=5)
        return [int(value) for value in re.findall(r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)',
                                                   info, re.M)]

    def sample(app, dpi):
        entry = receive(app)
        if entry['monitor_dpi'] != dpi:
            return entry
        entry['drawable'] = geometry(entry['xid'])[2:]
        expected = [(size * dpi + 48) // 96 for size in (962, 642)]
        assert entry['window_dpi'] == dpi and entry['initial_dpi_changes'] == 0, entry
        assert entry['drawable'] == entry['client'] == expected, entry
        return entry

    def send(app, command):
        app.stdin.write(command + '\n')
        app.stdin.flush()

    def snapshot(app):
        send(app, 's')
        row = receive(app)
        row.update(drawable=geometry(row['xid']), outer=geometry(row['frame']), owned=geometry(row['caption']))
        return row

    def wait_for(app, predicate, description):
        deadline = time.monotonic() + 8
        while True:
            row = snapshot(app)
            if predicate(row):
                return row
            if time.monotonic() >= deadline:
                raise AssertionError(f'{description}: {row}')
            time.sleep(.05)

    def check_existing_window(app, monitor, dpi, tag):
        size = [440 * dpi // 192, 340 * dpi // 192]
        row = wait_for(app, lambda row: row['monitor_dpi'] == dpi and row['drawable'][2:] == size
                       and row['outer'] == row['drawable'] and row['owned'][2:] == [size[0], 26 * dpi // 192],
                       'native geometry did not settle')
        assert row['window_dpi'] == 192 and row['client'] == [440, 340] and row['initial_dpi_changes'] == 0, row
        assert row['position'] == [round(point * 192 / dpi) for point in row['drawable'][:2]], row
        assert row['owned'][:2] == row['drawable'][:2], row
        with recording(qa, env, tag, interactive=True, monitor=monitor) as capture:
            capture.pointer(180, 130)
            capture.button(True)
            capture.button(False)
            row['input'] = {}
            for target, offset, client in (
                ('top-level', (146, 120), [146, 120]), ('grandchild', (190, 120), [20, 20])
            ):
                point = [origin + value * dpi // 192 for origin, value in zip(row['drawable'][:2], offset)]
                frame = qa / f'{tag}-{target}-painted.png'
                deadline = time.monotonic() + 5
                while True:
                    capture(frame)
                    with Image.open(frame) as image:
                        pixel = image.convert('RGB').getpixel(tuple(point))
                    if all(abs(actual - expected) <= 3 for actual, expected in zip(pixel, (213, 43, 191))):
                        break
                    if time.monotonic() >= deadline:
                        raise AssertionError(f'expected a painted button at {point}, got {pixel}')
                    time.sleep(.05)
                deadline = time.monotonic() + 5
                while True:
                    capture.pointer(*point)
                    cursor = snapshot(app)['pointer']
                    if cursor == point:
                        break
                    if time.monotonic() >= deadline:
                        raise AssertionError(f'pointer did not reach the painted button at {point}: {cursor}')
                    time.sleep(.05)
                capture.button(True)
                capture.button(False)
                clicked = receive(app, 5)
                assert clicked == {'click': client, 'cursor': client}, (target, dpi, clicked)
                row['input'][target] = clicked | {'painted_pixel': pixel}
        return row

    def test_existing_window(bits, probe, early):
        monitor = scale(2.0)
        app_env = env | {'WINE_X11_OWNED_FRAME': '1', 'WINE_X11_FRAME_ATTACHED_CLASSES': 'DynamicDisplayDpiCaption'}
        tag = f'open-{bits}-' + ('resource-first' if early else 'layout-first')
        rows = []
        with subprocess.Popen([wine, probe, 'system'], env=app_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=log, text=True) as app:
            try:
                receive(app)
                rows.append(check_existing_window(app, monitor, 192, tag + '-200'))
                for factor, dpi in ((1.0, 96), (2.0, 192)):
                    previous = rows[-1]
                    if early:
                        publish_dpi(factor, ' \t')
                        wait_for(app, lambda row: row['monitor_dpi'] == dpi, 'DPI resource did not take effect')
                    apply_scale(factor)
                    if not early:
                        wait_for(app, lambda row: row['outer'][:2] != previous['outer'][:2]
                                 and row['position'] != previous['position'] and row['monitor_dpi'] != dpi,
                                 'expected the WM placement to arrive before the new DPI')
                        publish_dpi(factor, ' \t')
                    rows.append(check_existing_window(app, monitor, dpi, tag + f'-{dpi}-after'))
                assert all(row['xid'] == rows[0]['xid'] and row['frame'] == rows[0]['frame'] for row in rows), rows
            finally:
                finish(app)
        existing_windows.append({'bits': bits, 'resource_first': early, 'windows': rows})

    def finish(app):
        if app.poll() is not None:
            return
        try:
            send(app, 'q')
            app.wait(timeout=10)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            app.kill()
            app.wait(timeout=5)
            raise

    try:
        run(wine, 'wineboot.exe', '-u')
        for auto in (True, False):
            setting = 192 if auto else 120
            run(wine, 'reg', 'add', r'HKCU\Control Panel\Desktop', '/v', 'LogPixels',
                '/t', 'REG_DWORD', '/d', str(setting), '/f')
            run(wine, 'reg', 'add', r'HKCU\Software\Wine\X11 Driver', '/v', 'TrackDesktopDpi',
                '/t', 'REG_DWORD', '/d', str(int(auto)), '/f')
            run(server, '-k')
            run(server, '-w')
            for bits, probe in probes.items():
                scale(2.0)
                with subprocess.Popen([wine, probe], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=log, text=True) as app:
                    try:
                        entry = sample(app, setting)
                        assert entry['monitor_dpi'] == setting, entry
                        rows = [entry]
                        for factor in (1.0, 2.0):
                            scale(factor)
                            dpi = int(96 * factor) if auto else setting
                            deadline = time.monotonic() + 5
                            while True:
                                send(app, 'n')
                                entry = sample(app, dpi)
                                if entry['monitor_dpi'] == dpi:
                                    break
                                assert time.monotonic() < deadline, entry
                                time.sleep(.05)
                            rows.append(entry)
                        cases.append({'bits': bits, 'automatic': auto, 'windows': rows})
                    finally:
                        finish(app)
            if auto:
                for bits, probe in probes.items():
                    for early in (True, False):
                        test_existing_window(bits, probe, early)
    finally:
        run(server, '-k')
        run(server, '-w')
        bus.close_sync(None)

(qa / 'result.json').write_text(json.dumps({'passed': True, 'cases': cases, 'existing_windows': existing_windows},
                                         indent=2) + '\n')
