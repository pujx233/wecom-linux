#!/usr/bin/env python3
"""Keep desktop DPI anchoring after the WM returns an offscreen window to its original rectangle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import select
import shutil
import subprocess
import threading
import time
import traceback

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), default='32')
args = parser.parse_args()
here = Path(__file__).resolve().parent
runtime, qa = args.runtime.resolve(), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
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
           WINEDEBUG='-all,+x11drv', XMODIFIERS='@im=none', LC_ALL='C',
           DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(qa / 'no-system-bus'),
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
case = {'passed': False, 'stages': []}
report = {'bits': args.bits, 'passed': False, 'host_desktop_used': False, 'account_used': False,
          'cases': {'offscreen-return-dpi': case},
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('winex11.so', 'win32u.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in
                          (Path(__file__), here / 'dynamic-display-dpi.c', here / 'state-refresh-wm.c')}}


def reader(process):
    replies = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                replies.put(json.loads(line))
        except Exception as error:
            replies.put(error)
        replies.put(None)

    threading.Thread(target=read, daemon=True).start()
    return replies


def command(process, replies, text):
    process.stdin.write(text + '\n')
    process.stdin.flush()
    value = replies.get(timeout=6)
    assert isinstance(value, dict), (text, value)
    return value


def native(window):
    text = subprocess.check_output(['xwininfo', '-id', str(window)], env=env, text=True, timeout=5)
    rect = [int(value) for value in re.findall(
        r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)', text, re.M)]
    assert len(rect) == 4, text
    props = subprocess.check_output(['xprop', '-id', str(window), 'WM_STATE'], env=env, text=True, timeout=5)
    return {'rect': rect, 'map_state': re.search(r'Map State:\s*(\w+)', text)[1], 'wm_state': props.strip()}


def resource(dpi):
    subprocess.run(['xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
                    f'Xft.dpi:\t{dpi}\n'], env=env, check=True, timeout=5)


def snapshot():
    row = command(app, app_replies, 's')
    row.update(native_frame=native(row['frame']), native_body=native(row['xid']),
               host=command(wm, wm_replies, 'stats'), monotonic=time.monotonic())
    return row


def wait_for(predicate, description):
    deadline = time.monotonic() + 6
    while True:
        row = snapshot()
        if predicate(row):
            return row
        if time.monotonic() >= deadline:
            case['last_sample'] = row
            raise AssertionError((description, row))
        time.sleep(.04)


def stage(name, row):
    case['stages'].append({'name': name, 'data': row})


def stop(process, text=None):
    if process is None or process.poll() is not None:
        return
    if text:
        try:
            process.stdin.write(text + '\n')
            process.stdin.flush()
        except OSError:
            pass
    else:
        process.terminate()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=4)


wm = app = xserver = None
read_fd, write_fd = os.pipe()
try:
    with (qa / 'xvfb.log').open('w') as log:
        xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '2000x1400x24',
                                    '-nolisten', 'tcp', '-noreset', '-ac'], env=env, pass_fds=(write_fd,),
                                   stdout=log, stderr=log)
    os.close(write_fd)
    write_fd = None
    assert select.select([read_fd], [], [], 8)[0], 'Private X11 server did not start'
    number = os.read(read_fd, 40).decode().strip()
    assert number.isdigit(), number
    env['DISPLAY'] = ':' + number
    with (qa / 'wm.log').open('w') as log:
        wm = subprocess.Popen([str(qa / 'wm'), '--extended-sync'], env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
    assert select.select([wm.stdout], [], [], 5)[0] and wm.stdout.readline().strip() == 'ready'
    wm_replies = reader(wm)
    resource(96)
    with (qa / 'registry.log').open('w') as log:
        for key, name, value in [(r'HKCU\Control Panel\Desktop', 'LogPixels', '96'),
                                (r'HKCU\Software\Wine\X11 Driver', 'TrackDesktopDpi', '1')]:
            subprocess.run([str(runtime / 'bin/wine'), 'reg', 'add', key, '/v', name,
                            '/t', 'REG_DWORD', '/d', value, '/f'], env=env | {'WINEDEBUG': '-all'},
                           stdout=log, stderr=log, check=True, timeout=40)
    for option in ('-k', '-w'):
        subprocess.run([str(runtime / 'bin/wineserver'), option], env=env, check=True, timeout=10)
    with (qa / 'wine.log').open('w') as log:
        app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), 'system-plain'],
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                               text=True, bufsize=1)
    app_replies = reader(app)
    initial = app_replies.get(timeout=12)
    assert isinstance(initial, dict) and initial['frame'] and initial['is_system_aware'], initial
    command(wm, wm_replies, 'target ' + str(initial['frame']))
    initial = wait_for(lambda row: row['monitor_dpi'] == row['window_dpi'] == 96 and
                      row['client'] == [440, 340] and row['native_body']['rect'][2:] == [440, 340] and
                      row['native_frame']['map_state'] == 'IsViewable', 'Initial window did not settle')
    stage('initial', initial)
    original = initial['native_frame']['rect']
    offscreen = [6000, 5000, *original[2:]]
    command(wm, wm_replies, 'geometry ' + ' '.join(map(str, offscreen)))
    moved = wait_for(lambda row: row['native_frame']['rect'] == offscreen, 'WM offscreen move did not settle')
    stage('offscreen', moved)
    assert moved['position'] == initial['position'] and moved['client'] == initial['client'], moved
    command(wm, wm_replies, 'geometry ' + ' '.join(map(str, original)))
    returned = wait_for(lambda row: row['native_frame']['rect'] == original and
                       row['native_body']['rect'] == initial['native_body']['rect'], 'WM return did not settle')
    stage('returned_exactly', returned)
    assert returned['position'] == initial['position'] and returned['client'] == initial['client'], returned
    for dpi in (192, 96):
        resource(dpi)
        expected = [size * dpi // 96 for size in initial['client']]
        resized = wait_for(lambda row: row['monitor_dpi'] == dpi and
                           row['native_body']['rect'][2:] == expected, 'Desktop DPI resize did not settle')
        stage(f'dpi-{dpi}', resized)
        time.sleep(.2)
        quiet = snapshot()
        stage(f'dpi-{dpi}-quiet', quiet)
        assert quiet['window_dpi'] == 96 and quiet['client'] == initial['client'], quiet
        assert quiet['native_body']['rect'] == [*initial['native_body']['rect'][:2], *expected], quiet
        assert quiet['native_frame']['rect'] == resized['native_frame']['rect'], quiet
        assert quiet['native_frame']['map_state'] == 'IsViewable' and 'Normal' in quiet['native_frame']['wm_state']
    stop(app, 'q')
    assert app.returncode == 0, app.returncode
    case['passed'] = report['passed'] = True
except Exception:
    case['error'] = traceback.format_exc()
finally:
    stop(app, 'q')
    cleanup_errors = []
    for option in ('-k', '-w'):
        try:
            subprocess.run([str(runtime / 'bin/wineserver'), option], env=env | {'WINEDEBUG': '-all'},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=8)
        except (OSError, subprocess.SubprocessError) as error:
            cleanup_errors.append(str(error))
    stop(wm, 'quit')
    stop(xserver)
    os.close(read_fd)
    if write_fd is not None:
        os.close(write_fd)
    report['cleanup_errors'] = cleanup_errors
    if cleanup_errors:
        case['passed'] = report['passed'] = False
    elif (qa / 'prefix').exists():
        shutil.rmtree(qa / 'prefix')
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed': report['passed'], 'result': str(qa / 'result.json')}))
raise SystemExit(0 if report['passed'] else 1)
