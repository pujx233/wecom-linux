#!/usr/bin/env python3
"""Hold a host P1 callback, deliver P2, then optionally issue an application P3 request."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

from isolated import desktop

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', type=int, choices=(32, 64), default=64)
parser.add_argument('--frames', choices=('0', '1', 'both'), default='both')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'tmp').mkdir()
(qa / 'wine').symlink_to(args.runtime.resolve(), target_is_directory=True)
os.environ.update(WECOM_QA_ROOT=str(qa), TMPDIR=str(qa / 'tmp'))
source = Path(__file__).with_name('host-reentry.c')
fixture = qa / 'host-reentry.exe'
compiler = 'i686' if args.bits == 32 else 'x86_64'
subprocess.run([compiler + '-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                '-o', str(fixture), '-luser32'], check=True)
report = {'bits': args.bits, 'host_desktop_used': False, 'account_data_used': False, 'cases': {}, 'passed': False,
          'runtime_sha256': {name: hashlib.sha256((qa / 'wine/lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in (source, Path(__file__), Path(__file__).with_name('isolated.py'))}}

with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all,+x11drv', WECOM_HOST_REENTRY_FIXTURE='1',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    x = C.CDLL('libX11.so.6')
    x.XOpenDisplay.argtypes, x.XOpenDisplay.restype = [C.c_char_p], C.c_void_p
    x.XCloseDisplay.argtypes = [C.c_void_p]
    x.XMoveWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int]
    x.XSync.argtypes = [C.c_void_p, C.c_int]
    saved = os.environ.get('XAUTHORITY')
    os.environ['XAUTHORITY'] = env['XAUTHORITY']
    display = x.XOpenDisplay(env['DISPLAY'].encode())
    if saved is None:
        os.environ.pop('XAUTHORITY')
    else:
        os.environ['XAUTHORITY'] = saved
    assert display

    def position(xid):
        output = subprocess.check_output(['xwininfo', '-stats', '-id', str(xid)], env=env, text=True, timeout=2)
        return [int(re.search(pattern, output)[1]) for pattern in
                (r'Absolute upper-left X:\s+(-?\d+)', r'Absolute upper-left Y:\s+(-?\d+)')]

    def move(xid, point):
        native = [v - border for v in point]
        x.XMoveWindow(display, xid, *native)
        x.XSync(display, 0)
        deadline = time.monotonic() + 3
        while position(xid) != native:
            assert time.monotonic() < deadline, 'private WM did not apply external move'
            time.sleep(.01)

    try:
        for frame in (('0', '1') if args.frames == 'both' else (args.frames,)):
            env['WINE_X11_OWNED_FRAME'] = frame
            border = 4 if frame == '1' else 0  # System sizing border at 96 DPI
            for mode in ('host', 'frame', 'application', 'adjust'):
                name = f'frame-{frame}-{mode}'
                case = report['cases'][name] = {'events': [], 'passed': False}
                with (qa / (name + '.log')).open('w') as log:
                    app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(fixture), mode], env=env,
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                           text=True, bufsize=1)
                    replies = queue.Queue()

                    def read(process=app, target=replies):
                        for line in process.stdout:
                            target.put(json.loads(line))
                        target.put(None)

                    threading.Thread(target=read, daemon=True).start()

                    def send(command):
                        app.stdin.write(command + '\n')
                        app.stdin.flush()

                    def wait(phase):
                        event = replies.get(timeout=10)
                        assert event and event['phase'] == phase, event
                        event['native_position'] = position(event['native'])
                        case['events'].append(event)
                        return event

                    try:
                        state = wait('ready')
                        send('arm')
                        wait('arm')
                        move(state['native'], [400, 300])
                        send('dispatch')
                        wait('callback')
                        move(state['native'], [600, 350])
                        send('continue')
                        nested = wait('reentered')
                        assert nested['rect'][:2] == [600, 350], 'P2 was not consumed inside the P1 callback'
                        send('continue')
                        wait('dispatch')
                        send('dispatch')
                        final = wait('dispatch')
                        expected = [600, 350] if mode in ('host', 'frame') else [800, 400]
                        case['expected'] = expected
                        case['passed'] = final['rect'][:2] == expected and final['native_position'] == [
                            v - border for v in expected]
                    except Exception as error:
                        case['error'] = str(error) or type(error).__name__
                    finally:
                        if app.poll() is None:
                            try:
                                send('quit')
                                app.wait(timeout=3)
                            except (BrokenPipeError, subprocess.TimeoutExpired):
                                app.kill()
                                app.wait(timeout=3)
                        case['exit_code'] = app.returncode
                        case['passed'] &= app.returncode == 0
                (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    finally:
        x.XCloseDisplay(display)
        subprocess.run([env['WINESERVER'], '-k'], env=env, check=True, timeout=10)
        subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
report['passed'] = all(case['passed'] for case in report['cases'].values())
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(qa / 'result.json'), 'passed': report['passed'],
                  'cases': {name: {'passed': case['passed'], 'error': case.get('error'),
                                   'final': case['events'][-1] if case['events'] else None}
                            for name, case in report['cases'].items()}}))
raise SystemExit(0 if report['passed'] else 1)
