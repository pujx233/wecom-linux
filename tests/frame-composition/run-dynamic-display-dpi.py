#!/usr/bin/env python3
"""Verify fixed startup DPI by default, or opt in to desktop DPI tracking."""
import argparse
import hashlib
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
from native_input import activate_window, pointer_target
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--track-desktop-dpi', action='store_true', help='Enable experimental runtime DPI changes')
parser.add_argument('--external-caption', action='store_true', help='Extend the owned caption beyond the body')
parser.add_argument('--pm-only', action='store_true',
                    help='Test PM windows: ordinary resource-only cases and optional host state cycles')
parser.add_argument('--state', choices=('maximized', 'minimized'), action='append',
                    help='Also test PM state cycles with adjacent host and resource changes at 64 bits')
parser.add_argument('--restore-mode', choices=('application', 'native', 'both'), default='application',
                    help='Minimized restore paths; native/both covers PM and system awareness at 32/64 bits')
args = parser.parse_args()
if (args.pm_only or args.external_caption) and not args.track_desktop_dpi:
    parser.error('--pm-only and --external-caption require --track-desktop-dpi')
if args.state and not args.pm_only:
    parser.error('--state requires --pm-only')
if args.pm_only and args.external_caption:
    parser.error('--pm-only uses PM windows without an owned caption')
if args.restore_mode != 'application' and 'minimized' not in (args.state or []):
    parser.error('--restore-mode native/both requires --state minimized')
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
cases, existing_windows, errors = [], [], []
current_case = {'tag': 'setup'}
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
        if 'requests' in current_case:
            current_case['requests'].append(dict(type='layout', scale=factor, ns=time.monotonic_ns()))
        return left[0]

    def publish_dpi(factor, suffix=''):
        # Publish the setting separately from RandR, as the GNOME XSettings daemon does.
        run('xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
            f'Xft.dpi:\t{int(96 * factor)}{suffix}\n')
        if 'requests' in current_case:
            current_case['requests'].append(dict(type='resource', dpi=int(96 * factor), ns=time.monotonic_ns()))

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

    def sample(app, dpi, changes):
        entry = receive(app)
        if entry['monitor_dpi'] != dpi or entry['initial_dpi_changes'] != changes:
            return entry
        entry['drawable'] = geometry(entry['xid'])[2:]
        expected = [(size * dpi + 48) // 96 for size in (962, 642)]
        assert entry['window_dpi'] == dpi and entry['is_pm_v1'] and not entry['is_pm_v2'], entry
        assert entry['drawable'] == entry['client'] == expected, entry
        return entry

    def send(app, command):
        app.stdin.write(command + '\n')
        app.stdin.flush()

    def snapshot(app):
        send(app, 's')
        row = receive(app)
        row.update(drawable=geometry(row['xid']), outer=geometry(row['frame']),
                   owned=geometry(row['caption']) if row['caption'] else None)
        with (qa / 'snapshots.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(case=current_case['tag'], ns=time.monotonic_ns(), **row)) + '\n')
        return row

    def runtime_sources(row, probe):
        text = subprocess.check_output(['xprop', '-id', str(row['frame']), '_NET_WM_PID'],
                                       env=env, text=True, timeout=5)
        pid = int(re.search(r'=\s*(\d+)', text)[1])
        process = Path('/proc') / str(pid)
        command = (process / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
        assert probe.name.lower() in command.lower(), (pid, command)
        assert os.fsencode('WINEPREFIX=' + env['WINEPREFIX']) in (process / 'environ').read_bytes().split(b'\0')
        mappings = (process / 'maps').read_text().splitlines()
        libraries = {}
        for name in ('win32u.so', 'winex11.so'):
            paths = {line.split(None, 5)[5] for line in mappings if name in line}
            values = {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths}
            expected = hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
            assert values and all(value == expected for value in values.values()), (name, values, expected)
            libraries[name] = values
        return dict(pid=pid, command=command.strip(), libraries=libraries)

    def wait_for(app, predicate, description):
        deadline = time.monotonic() + 8
        while True:
            row = snapshot(app)
            if predicate(row):
                return row
            if time.monotonic() >= deadline:
                raise AssertionError(f'{description}: {row}')
            time.sleep(.05)

    def check_existing_window(app, monitor, dpi, tag, per_monitor=False, changes=0, state=None):
        size = [440 * dpi // 192, 340 * dpi // 192]
        window_dpi = dpi if per_monitor else 192
        client_size = size if per_monitor else [440, 340]
        margin = 16 * dpi // 192 if args.external_caption else 0
        row = wait_for(app, lambda row: row['monitor_dpi'] == dpi and row['drawable'][2:] == size
                       and row['outer'][2:] == [size[0] + 2 * margin, size[1] + margin]
                       and (row['owned'] is None or
                            row['owned'][2:] == [size[0] + 2 * margin, 26 * dpi // 192 + margin])
                       and row['drawable'][:2] == [point + margin for point in row['outer'][:2]]
                       and row['position'] == [round(point * window_dpi / dpi) for point in row['drawable'][:2]]
                       and (row['owned'] is None or row['owned'][:2] == row['outer'][:2])
                       and row['window_dpi'] == window_dpi
                       and row['client'] == client_size and row['initial_dpi_changes'] == changes,
                       'native geometry did not settle')
        assert bool(row['caption']) == (not args.pm_only), row
        if not state:
            assert row['unexpected_client_size'] == [0, 0], row
        assert row['tree_dpi'] == [window_dpi] * 3, row
        assert bool(row['is_pm_v1']) == per_monitor and not row['is_pm_v2'], row
        assert row['position'] == [round(point * window_dpi / dpi) for point in row['drawable'][:2]], row
        if per_monitor:
            assert len(row['changes']) == changes, row
            if changes:
                change = row['changes'][-1]
                old_dpi = 192 if changes == 1 else 96
                before = [change['before'][2] - change['before'][0], change['before'][3] - change['before'][1]]
                suggested = change['suggested']
                assert change['old_dpi'] == old_dpi and change['new_dpi'] == dpi, row
                assert change['inside'] == [dpi] * 3, row
                if state:
                    assert change['iconic' if state == 'minimized' else 'zoomed'], row
                    normal = change['normal']
                    assert [normal[2] - normal[0], normal[3] - normal[1]] == client_size, row
                    if state == 'minimized':
                        assert [suggested[2] - suggested[0], suggested[3] - suggested[1]] == client_size, row
                else:
                    assert [suggested[2] - suggested[0], suggested[3] - suggested[1]] == client_size, row
                    assert client_size == [round(value * dpi / old_dpi) for value in before], row
            # Re-publish the same numeric value after its first notification was consumed.
            publish_dpi(dpi / 96, '  \t')
        if args.external_caption:
            assert row['drawable'][0] - row['outer'][0] == margin > 0, row
            assert row['drawable'][1] - row['outer'][1] == margin, row
        else:
            assert row['outer'] == row['drawable'], row
            if row['owned']:
                assert row['owned'][:2] == row['drawable'][:2], row
        with recording(qa, env, tag, interactive=True, monitor=monitor) as capture:
            def pointer(point):
                deadline = time.monotonic() + 5
                capture.pointer(*point)
                win32 = None
                while True:
                    native = pointer_target(env)
                    # XQueryPointer can see the move before Wine has dispatched it.
                    if native['point'] == point:
                        win32 = snapshot(app)['pointer']
                        if win32 == point:
                            return
                    if time.monotonic() >= deadline:
                        raise AssertionError(f'{tag}: expected pointer {point}, X11={native}, Win32={win32}')
                    time.sleep(.01)
                    if native['point'] != point:
                        capture.pointer(*point)

            row['input'] = {}
            names = ('top-level', 'child', 'grandchild') if per_monitor else ('top-level', 'grandchild')
            colors = ((23, 181, 61), (213, 43, 191), (41, 92, 215)) if per_monitor else ((213, 43, 191),) * 2
            for target, control, color in zip(names, row['targets'], colors):
                client = control['client']
                point = [origin + round((value - position) * native / logical)
                         for origin, value, position, native, logical in
                         zip(row['drawable'][:2], control['screen'], row['position'], size, client_size)]
                frame = qa / f'{tag}-{target}-painted.png'
                deadline = time.monotonic() + 5
                while True:
                    capture(frame)
                    with Image.open(frame) as image:
                        pixel = image.convert('RGB').getpixel(tuple(point))
                    if all(abs(actual - expected) <= 3 for actual, expected in zip(pixel, color)):
                        break
                    if time.monotonic() >= deadline:
                        raise AssertionError(f'expected a painted button at {point}, got {pixel}')
                    time.sleep(.05)
                pointer(point)
                capture.button(True)
                capture.button(False)
                clicked = receive(app, 5)
                assert clicked == {'click': client, 'cursor': client}, (target, dpi, clicked)
                row['input'][target] = clicked | {'painted_pixel': pixel}
            after = snapshot(app)
            assert after['initial_dpi_changes'] == changes and after['hwnds'] == row['hwnds'], after
            row['after_input_notification_count'] = after['initial_dpi_changes']
        return row

    def test_existing_window(bits, probe, order, per_monitor, state=None, restore_mode='application'):
        app_env = env | {'WINE_X11_OWNED_FRAME': '1', 'WINE_X11_FRAME_ATTACHED_CLASSES': 'DynamicDisplayDpiCaption'}
        early = order.startswith('resource')
        adjacent = order.endswith('adjacent')
        tag = f'open-{bits}-' + ('pm-' if per_monitor else 'system-') + order + ('-' + state if state else '')
        if restore_mode == 'native':
            tag += '-native'
        current_case['tag'] = tag
        current_case['requests'] = []
        rows = []
        result = dict(bits=bits, resource_first=early, order=order, per_monitor=per_monitor,
                      state=state, windows=rows, requests=current_case['requests'],
                      host_scale_changed_after_creation=order != 'resource-only', passed=False)
        if state:
            result['restore_mode'] = restore_mode
        existing_windows.append(result)
        mode = ('pm' if per_monitor else 'system') + ('-outer' if args.external_caption else '')
        if order == 'resource-only':
            mode = 'pm-plain'
        elif state:
            mode = 'pm-plain' if per_monitor else 'system-plain'
        result['mode'] = mode
        try:
            monitor = scale(2.0)
            with subprocess.Popen([wine, probe, mode], env=app_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=log, text=True) as app:
                try:
                    receive(app)
                    rows.append(check_existing_window(app, monitor, 192, tag + '-200', per_monitor))
                    if state:
                        result['runtime_sources'] = runtime_sources(rows[-1], probe)
                        flag = 'zoomed' if state == 'maximized' else 'iconic'
                        send(app, 'x' if state == 'maximized' else 'm')
                        receive(app)
                        def acknowledged(row):
                            native = subprocess.check_output(['xprop', '-id', str(row['frame']),
                                                              'WM_STATE', '_NET_WM_STATE'], env=env,
                                                              text=True, timeout=5)
                            return row[flag] and ('_NET_WM_STATE_MAXIMIZED_VERT' in native if flag == 'zoomed'
                                                 else 'Iconic' in native)
                        result['state_before'] = wait_for(app, acknowledged, 'window state was not established')
                        if state == 'maximized':
                            apply_scale(1.0)
                            publish_dpi(1.0)
                        else:
                            publish_dpi(1.0)
                            apply_scale(1.0)
                        if per_monitor:
                            changed = wait_for(app, lambda row: row['window_dpi'] == 96
                                               and row['initial_dpi_changes'] == 1,
                                               'DPI notification was not delivered')
                            assert changed[flag] and changed['tree_dpi'] == [96] * 3, changed
                        else:
                            changed = wait_for(app, lambda row: row['monitor_dpi'] == 96 and row['window_dpi'] == 192,
                                               'system-aware desktop DPI did not update')
                            assert changed[flag] and changed['tree_dpi'] == [192] * 3, changed
                            assert changed['initial_dpi_changes'] == 0 and changed['is_system_aware'], changed
                        result['state_after_dpi'] = changed
                        if restore_mode == 'native':
                            activate_window(env, changed['frame'])
                        else:
                            send(app, 'r')
                            receive(app)
                        def restored(row):
                            native = subprocess.check_output(['xprop', '-id', str(row['frame']), 'WM_STATE'],
                                                              env=env, text=True, timeout=5)
                            return not row[flag] and 'Normal' in native
                        after = result['state_after_restore'] = wait_for(app, restored, 'WM restore did not finish')
                        assert after['application_restores'] == (0 if restore_mode == 'native' else 1), after
                        if restore_mode == 'native':
                            assert after['restore_commands'] > 0, after
                        before_size = [changed['normal'][2] - changed['normal'][0],
                                       changed['normal'][3] - changed['normal'][1]]
                        after_size = [after['normal'][2] - after['normal'][0],
                                      after['normal'][3] - after['normal'][1]]
                        result['restore_normal_sizes'] = dict(before=before_size, after=after_size)
                        assert before_size == after_size, ('saved normal size was overwritten', before_size, after_size)
                        row = check_existing_window(app, monitor, 96, tag + '-restored', per_monitor,
                                                    1 if per_monitor else 0, state)
                        assert not row['zoomed'] and not row['iconic'], row
                        rows.append(row)
                    else:
                        for change, (factor, dpi) in enumerate(((1.0, 96), (2.0, 192)), 1):
                            previous = rows[-1]
                            if order == 'resource-only':
                                publish_dpi(factor, ' \t')
                            else:
                                if early:
                                    publish_dpi(factor, ' \t')
                                    if not adjacent:
                                        wait_for(app, lambda row: row['monitor_dpi'] == dpi,
                                                 'DPI resource did not take effect')
                                apply_scale(factor)
                                if not early:
                                    if not adjacent:
                                        wait_for(app, lambda row: row['outer'][:2] != previous['outer'][:2]
                                                 and row['position'] != previous['position']
                                                 and row['monitor_dpi'] != dpi,
                                                 'expected the WM placement to arrive before the new DPI')
                                    publish_dpi(factor, ' \t')
                            rows.append(check_existing_window(app, monitor, dpi, tag + f'-{dpi}-after', per_monitor,
                                                              change if per_monitor else 0))
                    assert all(row['xid'] == rows[0]['xid'] and row['frame'] == rows[0]['frame'] for row in rows), rows
                    assert all(row['hwnds'] == rows[0]['hwnds'] for row in rows), rows
                    assert all(row['caption'] == rows[0]['caption'] for row in rows), rows
                finally:
                    finish(app)
            result['passed'] = True
        except Exception as error:
            result['error'] = str(error) or type(error).__name__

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

    def test_new_windows(bits, probe, setting):
        current_case['tag'] = f'new-{bits}-' + ('tracking' if args.track_desktop_dpi else f'fixed-{setting}')
        current_case['requests'] = []
        rows = []
        result = dict(bits=bits, startup_dpi=setting, windows=rows, requests=current_case['requests'], passed=False)
        cases.append(result)
        try:
            scale(2.0)
            with subprocess.Popen([wine, probe], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=log, text=True) as app:
                try:
                    entry = sample(app, setting, 0)
                    assert entry['monitor_dpi'] == setting and entry['initial_dpi_changes'] == 0, entry
                    rows.append(entry)
                    for change, factor in enumerate((1.0, 2.0), 1):
                        scale(factor)
                        dpi = int(96 * factor) if args.track_desktop_dpi else setting
                        deadline = time.monotonic() + 5
                        while True:
                            send(app, 'n')
                            expected_changes = change if args.track_desktop_dpi else 0
                            entry = sample(app, dpi, expected_changes)
                            if entry['monitor_dpi'] == dpi and entry['initial_dpi_changes'] == expected_changes:
                                break
                            assert time.monotonic() < deadline, entry
                            time.sleep(.05)
                        rows.append(entry)
                    assert all(row['initial_hwnd'] == rows[0]['initial_hwnd'] for row in rows), rows
                finally:
                    finish(app)
            result['passed'] = True
        except Exception as error:
            result['error'] = str(error) or type(error).__name__

    try:
        run(wine, 'wineboot.exe', '-u')
        for setting in ((192,) if args.track_desktop_dpi else (192, 120)):
            run(wine, 'reg', 'add', r'HKCU\Control Panel\Desktop', '/v', 'LogPixels',
                '/t', 'REG_DWORD', '/d', str(setting), '/f')
            run(wine, 'reg', 'add', r'HKCU\Software\Wine\X11 Driver', '/v', 'TrackDesktopDpi',
                '/t', 'REG_DWORD', '/d', str(int(args.track_desktop_dpi)), '/f')
            run(server, '-k')
            run(server, '-w')
            if not args.pm_only and not args.external_caption:
                for bits, probe in probes.items():
                    test_new_windows(bits, probe, setting)
            if args.track_desktop_dpi:
                for bits, probe in probes.items():
                    for per_monitor in ((True,) if args.pm_only else (False, True)):
                        orders = ('resource-only',) if args.pm_only else (
                            'resource-first', 'layout-first', 'resource-adjacent', 'layout-adjacent')
                        for order in orders:
                            test_existing_window(bits, probe, order, per_monitor)
                for state in args.state or []:
                    order = 'layout-adjacent' if state == 'maximized' else 'resource-adjacent'
                    if state == 'minimized' and args.restore_mode != 'application':
                        paths = ('application', 'native') if args.restore_mode == 'both' else ('native',)
                        for bits, probe in probes.items():
                            for per_monitor in (False, True):
                                for path in paths:
                                    test_existing_window(bits, probe, order, per_monitor, state, path)
                    else:
                        test_existing_window(64, probes[64], order, True, state)
    except Exception as error:
        errors.append(str(error) or type(error).__name__)
    finally:
        run(server, '-k')
        run(server, '-w')
        bus.close_sync(None)

report = dict(cases=cases, existing_windows=existing_windows, errors=errors, states=args.state or [],
              track_desktop_dpi=args.track_desktop_dpi,
              external_caption=args.external_caption, pm_only=args.pm_only, restore_mode=args.restore_mode,
              runtime_sha256={name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                              for name in ('win32u.so', 'winex11.so')},
              test_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                           for path in (source, Path(__file__))})
report['passed'] = bool(cases or existing_windows) and not errors and all(
    case['passed'] for case in cases + existing_windows)
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(qa / 'result.json'), 'passed': report['passed'],
                  'failed': [case.get('error') for case in cases + existing_windows if not case['passed']]}))
raise SystemExit(0 if report['passed'] else 1)
