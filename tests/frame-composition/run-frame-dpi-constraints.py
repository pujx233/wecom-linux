#!/usr/bin/env python3
"""Check frame DPI transactions under WM constraints, concurrent moves and attached layer changes."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import select
import subprocess
import threading
import time


def reader(process):
    replies = queue.Queue()

    def run():
        try:
            for line in process.stdout:
                replies.put(json.loads(line))
        except Exception as error:
            replies.put(error)

    threading.Thread(target=run, daemon=True).start()
    return replies


def command(process, replies, text):
    process.stdin.write(text + '\n')
    process.stdin.flush()
    result = replies.get(timeout=10)
    if isinstance(result, Exception):
        raise result
    return result


def capture_errors(process, path):
    def run():
        total = 0
        limit = 1024 * 1024
        with path.open('wb') as log:
            while block := process.stderr.buffer.read(16384):
                if total < limit:
                    log.write(block[:limit - total])
                total += len(block)
            if total > limit:
                log.write(f'\n[Log capped at {limit} bytes; received {total} bytes]\n'.encode())

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), default='32')
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
here = Path(__file__).resolve().parent
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'dynamic-display-dpi.c'),
                    '-o', str(qa / 'fixture.exe'), '-lshcore', '-luser32', '-lgdi32'],
                   stdout=log, stderr=log, check=True)
    subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'state-refresh-wm.c'),
                    '-o', str(qa / 'wm'), '-lX11'], stdout=log, stderr=log, check=True)
env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY'):
    env.pop(key, None)
env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
           XDG_RUNTIME_DIR=str(qa / 'runtime'), TMPDIR=str(qa / 'tmp'), WINE_X11_OWNED_FRAME='1',
           WINE_X11_FRAME_ATTACHED_CLASSES='DynamicDisplayDpiCaption',
           WINEDEBUG='-all,+timestamp,+x11drv', XMODIFIERS='@im=none',
           DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(qa / 'no-system-bus'),
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
report = {'bits': args.bits, 'host_desktop_used': False, 'account_used': False, 'passed': False,
          'cases': [], 'runtime_sha256': {}, 'test_sha256': {}}
for name in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][name] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
for path in (Path(__file__), here / 'state-refresh-wm.c', here / 'dynamic-display-dpi.c'):
    report['test_sha256'][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
x = C.CDLL('libX11.so.6')
sync = C.CDLL('libXext.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XCloseDisplay.argtypes = [C.c_void_p]


class SyncValue(C.Structure):
    _fields_ = [('high', C.c_int), ('low', C.c_uint)]


sync.XSyncQueryCounter.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(SyncValue)]
sync.XSyncQueryCounter.restype = C.c_int
display = wm = app = None
log_threads = []
read_fd, write_fd = os.pipe()
with (qa / 'xvfb.log').open('w') as log:
    xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '1600x1000x24',
        '-nolisten', 'tcp', '-noreset', '-ac'], env=env, pass_fds=(write_fd,), stdout=log, stderr=log)
os.close(write_fd)


def resource(dpi):
    subprocess.run(['xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
                    f'Xft.dpi:\t{dpi}\n'], env=env, check=True)


def native(row):
    text = subprocess.check_output(['xwininfo', '-id', str(row['frame'])], env=env, text=True)
    rect = [int(value) for value in re.findall(
        r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)', text, re.M)]
    properties = subprocess.check_output(['xprop', '-id', str(row['frame']),
                                         '_NET_WM_SYNC_REQUEST_COUNTER'], env=env, text=True)
    counters = [int(value) for value in properties.split('=', 1)[1].split(',')]
    assert len(counters) == 2, properties
    values = []
    for counter in counters:
        value = SyncValue()
        assert sync.XSyncQueryCounter(display, counter, C.byref(value))
        values.append((value.high << 32) | value.low)
    return {'rect': rect, 'counters': counters, 'sync_values': values,
            'map_state': re.search(r'Map State:\s*(\w+)', text)[1]}


def snapshot(replies):
    row = command(app, replies, 's')
    row.update(native=native(row), host=command(wm, wm_replies, 'stats'), ns=time.monotonic_ns())
    return row


def wait_for(replies, predicate):
    deadline = time.monotonic() + 6
    while True:
        row = snapshot(replies)
        if predicate(row):
            return row
        assert time.monotonic() < deadline, ('Frame DPI transaction did not settle', row)
        time.sleep(.03)


def ready(row, dpi, size):
    return (row['native']['map_state'] == 'IsViewable' and
            row['window_dpi'] == row['monitor_dpi'] == dpi and row['client'] == size and
            row['native']['rect'][2:] == size and row['native']['sync_values'][1] % 2 == 0)


def cycle_system_window(replies, case):
    move = case['name'] == 'move-before-paint'
    if move:
        command(app, replies, 'p')
    resource(96)
    if move:
        # The WM sees the new body size before paint. The sync counter must still be odd.
        held = wait_for(replies, lambda row: row['monitor_dpi'] == 96 and
                        row['native']['rect'][2:] == [220, 170] and row['native']['sync_values'][1] % 2)
        case['snapshots'].append(dict(phase='before-move', **held))
        command(wm, wm_replies, 'geometry 450 270 220 170')
        moved = wait_for(replies, lambda row: row['native']['rect'] == [450, 270, 220, 170])
        assert moved['native']['sync_values'][1] % 2, moved
        case['snapshots'].append(dict(phase='moved', **moved))
        command(app, replies, 'u')

    # A fixed-width caption cannot enlarge the WM window beyond the body.
    small = wait_for(replies, lambda row: row['monitor_dpi'] == 96 and row['native']['rect'][2:] == [220, 170]
                     and row['native']['sync_values'][1] % 2 == 0)
    assert small['client'] == [440, 340] and small['window_dpi'] == 192, small
    if move:
        assert small['native']['rect'][:2] == [450, 270], small
    else:
        text = subprocess.check_output(['xwininfo', '-id', str(small['caption'])], env=env, text=True)
        caption = [int(v) for v in re.findall(r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)', text, re.M)]
        assert caption == small['native']['rect'][:2] + [440, 26] and 'IsViewable' in text, text
    case['snapshots'].append(dict(phase='changed-96', **small))
    resource(192)


def stop_server():
    stopped = subprocess.run([str(runtime / 'bin/wineserver'), '-k'], env=env)
    assert stopped.returncode in (0, 1), stopped
    subprocess.run([str(runtime / 'bin/wineserver'), '-w'], env=env, check=True, timeout=10)


try:
    assert select.select([read_fd], [], [], 10)[0], 'Private X11 server did not start'
    number = os.read(read_fd, 40).decode().strip()
    assert number.isdigit(), number
    env['DISPLAY'] = ':' + number
    display = x.XOpenDisplay(env['DISPLAY'].encode())
    assert display
    with (qa / 'wm.log').open('w') as log:
        wm = subprocess.Popen([str(qa / 'wm'), '--extended-sync'], env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
    assert select.select([wm.stdout], [], [], 5)[0] and wm.stdout.readline().strip() == 'ready'
    wm_replies = reader(wm)
    with (qa / 'registry.log').open('w') as log:
        for key, name, value in [(r'HKCU\Control Panel\Desktop', 'LogPixels', '192'),
                                  (r'HKCU\Software\Wine\X11 Driver', 'TrackDesktopDpi', '1')]:
            subprocess.run([str(runtime / 'bin/wine'), 'reg', 'add', key, '/v', name,
                            '/t', 'REG_DWORD', '/d', value, '/f'], env=env | {'WINEDEBUG': '-all'},
                           stdout=log, stderr=log, check=True, timeout=60)
    stop_server()
    modes = ('first-resource', 'old', 'even', 'bounds', 'direct-bounds', 'move-resize', 'late', 'hold',
             'fixed-caption', 'move-before-paint')
    for mode in modes:
        case = {'name': mode, 'passed': False, 'snapshots': []}
        report['cases'].append(case)
        bounded = mode in ('bounds', 'direct-bounds')
        try:
            if mode != 'first-resource':
                resource(192)
            fixture = {'fixed-caption': 'system-fixed-caption', 'move-before-paint': 'system'}.get(mode, 'pm-plain')
            app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), fixture],
                                   env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, bufsize=1)
            log_threads.append(capture_errors(app, qa / (mode + '.wine.log')))
            replies = reader(app)
            initial = replies.get(timeout=15)
            assert isinstance(initial, dict), initial
            command(wm, wm_replies, 'target ' + str(initial['frame']))
            initial = wait_for(replies, lambda row: ready(row, 192, [440, 340]))
            assert initial['initial_dpi_changes'] == 0, initial
            case['snapshots'].append(dict(phase='ready', **initial))
            if fixture == 'pm-plain':
                if mode == 'first-resource':
                    command(wm, wm_replies, mode)
                else:
                    command(wm, wm_replies, 'dpi-hold' if mode == 'late' else 'dpi-' + mode)
                    resource(96)
                changed = wait_for(replies, lambda row: row['window_dpi'] == 96 and
                                   row['initial_dpi_changes'] == 1)
                case['snapshots'].append(dict(phase='changed-96', **changed))
                expected_dpi, notifications = 96, 1
                expected_size = [260, 190] if bounded else [220, 170]
                if mode in ('late', 'hold'):
                    held = wait_for(replies, lambda row: row['host']['dpi_held'] == 1)
                    assert held['host']['dpi_requested'] == [221, 170], held
                    assert held['native']['sync_values'][1] % 2 == 1, held
                    case['snapshots'].append(dict(phase='held-neighbor', **held))
                    if mode == 'late':
                        # The WM completes the original request while the neighbouring resize is pending.
                        x_pos, y_pos = held['native']['rect'][:2]
                        command(wm, wm_replies, f'geometry {x_pos} {y_pos} 220 170')
                    else:
                        resource(192)
                        expected_dpi, expected_size, notifications = 192, [440, 340], 2
            else:
                cycle_system_window(replies, case)
                expected_dpi, expected_size, notifications = 192, [440, 340], 0
            settled = wait_for(replies, lambda row: ready(row, expected_dpi, expected_size))
            case['snapshots'].append(dict(phase='settled', **settled))
            assert settled['initial_dpi_changes'] == notifications, settled
            deadline = time.monotonic() + .25
            while time.monotonic() < deadline:
                quiet = snapshot(replies)
                assert ready(quiet, expected_dpi, expected_size), quiet
                assert quiet['host']['config_requests'] == settled['host']['config_requests'], quiet
                assert quiet['initial_dpi_changes'] == notifications, quiet
                time.sleep(.03)
            case['snapshots'].append(dict(phase='quiet', **quiet))
            assert quiet['native']['sync_values'][1] > initial['native']['sync_values'][1], quiet
            # WM_SIZE must not expose the neighbouring resize to the app.
            assert quiet['unexpected_client_size'] == (expected_size if bounded else [0, 0]), quiet
            if mode in ('direct-bounds', 'move-resize', 'old'):
                assert quiet['host']['dpi_requests'] == (2 if mode == 'old' else 1), quiet
                assert quiet['host']['dpi_requested'] == [220, 170], quiet
            elif mode == 'late':
                assert quiet['host']['dpi_requests'] == 2, quiet
            elif mode == 'move-before-paint':
                assert quiet['native']['rect'][:2] == quiet['position'] == [450, 270], quiet
            case['passed'] = True
        except Exception as error:
            case['error'] = repr(error)
        finally:
            if app and app.poll() is None:
                app.stdin.write('q\n')
                app.stdin.flush()
                app.wait(timeout=5)
            app = None
            stop_server()
    report['passed'] = len(report['cases']) == len(modes) and all(case['passed'] for case in report['cases'])
except Exception as error:
    report['error'] = repr(error)
finally:
    if app and app.poll() is None:
        app.terminate()
        app.wait(timeout=5)
    stop_server()
    if wm and wm.poll() is None:
        wm.stdin.write('quit\n')
        wm.stdin.flush()
        wm.wait(timeout=5)
    if display:
        x.XCloseDisplay(display)
    xserver.terminate()
    xserver.wait(timeout=5)
    os.close(read_fd)
    for thread in log_threads:
        thread.join(timeout=5)
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
