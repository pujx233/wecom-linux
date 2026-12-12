#!/usr/bin/env python3
"""Drag an owned layered window across the workarea boundary on an isolated desktop."""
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
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--shared-frame', action='store_true')
parser.add_argument('--transparent', action='store_true')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'tmp').mkdir()
(qa / 'wine').symlink_to(args.runtime.resolve(), target_is_directory=True)
os.environ.update(WECOM_QA_ROOT=str(qa), TMPDIR=str(qa / 'tmp'))
source = Path(__file__).resolve().parents[1] / 'owned-layered-placement.c'
fixture = qa / 'placement.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                '-o', str(fixture), '-lgdi32', '-luser32'], check=True)
report = {'shared_frame': args.shared_frame, 'transparent': args.transparent,
          'host_desktop_used': False, 'account_data_used': False, 'cases': [], 'passed': False,
          'runtime_sha256': {name: hashlib.sha256((qa / 'wine/lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')}}
try:
    with desktop(qa) as env:
        env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
                   WINEDEBUG='-all,+x11drv', WINE_X11_OWNED_FRAME='1' if args.shared_frame else '0',
                   WINE_X11_FRAME_ATTACHED_CLASSES='PlacementShadow',
                   WINE_X11_FRAME_DECORATION_CLASSES='PlacementShadow',
                   WINE_WECOM_FIRST_PRESENT_ARGB='1', WINE_X11_FIXED_TRANSIENT_ARGB='1',
                   WINE_X11_FIXED_TRANSIENT_UTILITY='1',
                   WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
        with recording(qa, env, 'placement', interactive=True) as capture, (qa / 'wine.log').open('w') as log:
            xlib = C.CDLL('libX11.so.6')
            xlib.XOpenDisplay.argtypes, xlib.XOpenDisplay.restype = [C.c_char_p], C.c_void_p
            xlib.XDefaultRootWindow.argtypes, xlib.XDefaultRootWindow.restype = [C.c_void_p], C.c_ulong
            xlib.XQueryPointer.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7
            xlib.XCloseDisplay.argtypes = [C.c_void_p]
            saved = os.environ.get('XAUTHORITY')
            os.environ['XAUTHORITY'] = env['XAUTHORITY']
            display = xlib.XOpenDisplay(env['DISPLAY'].encode())
            if saved is None:
                os.environ.pop('XAUTHORITY')
            else:
                os.environ['XAUTHORITY'] = saved
            assert display
            root = xlib.XDefaultRootWindow(display)
            app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(fixture)], env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True)
            replies = queue.Queue()

            def read():
                for line in app.stdout:
                    replies.put(json.loads(line))
                replies.put(None)

            threading.Thread(target=read, daemon=True).start()

            def command(value):
                app.stdin.write(value + '\n')
                app.stdin.flush()
                state = replies.get(timeout=10)
                assert state and state['stage'] == value, state
                return state

            def geometry(xid):
                output = subprocess.check_output(['xwininfo', '-stats', '-id', str(xid)], env=env,
                                                 text=True, timeout=3)
                return [int(re.search(pattern, output)[1]) for pattern in
                        (r'Absolute upper-left X:\s+(-?\d+)', r'Absolute upper-left Y:\s+(-?\d+)',
                         r'Width:\s+(\d+)', r'Height:\s+(\d+)')]

            def loaded_runtime():
                marker = b'WINEPREFIX=' + os.fsencode(qa / 'prefix')
                modules = {}
                for entry in Path('/proc').iterdir():
                    if not entry.name.isdigit():
                        continue
                    try:
                        if marker not in (entry / 'environ').read_bytes().split(b'\0'):
                            continue
                        for line in (entry / 'maps').read_text().splitlines():
                            fields = line.split(None, 5)
                            if len(fields) != 6 or Path(fields[5]).name not in report['runtime_sha256']:
                                continue
                            path = Path(fields[5])
                            digest = hashlib.sha256(path.read_bytes()).hexdigest()
                            assert digest == report['runtime_sha256'][path.name], fields[5]
                            modules[path.name] = {'path': str(path), 'sha256': digest}
                    except (FileNotFoundError, ProcessLookupError, PermissionError):
                        continue
                assert set(modules) == set(report['runtime_sha256']), modules
                report['loaded_runtime'] = modules

            def sample(label):
                state = command('sample')
                native = {role: geometry(state[role]['xid']) for role in ('owner', 'shadow')}
                offset = [native['shadow'][i] - native['owner'][i] for i in (0, 1)]
                case = dict(name=label, state=state, native=native, offset=offset, passed=offset == [-24, -24])
                report['cases'].append(case)
                capture(qa / (label + '.png'))
                return state

            def pointer(x, y):
                deadline = time.monotonic() + 3
                while True:
                    capture.pointer(x, y)
                    time.sleep(.05)
                    rr, child = C.c_ulong(), C.c_ulong()
                    rx, ry, wx, wy, keys = C.c_int(), C.c_int(), C.c_int(), C.c_int(), C.c_uint()
                    assert xlib.XQueryPointer(display, root, C.byref(rr), C.byref(child), C.byref(rx),
                                             C.byref(ry), C.byref(wx), C.byref(wy), C.byref(keys))
                    point = [rx.value, ry.value]
                    if point == [x, y]:
                        return
                    assert time.monotonic() < deadline, f'Private pointer {point} did not reach {[x, y]}'

            try:
                assert replies.get(timeout=15)['stage'] == 'ready'
                loaded_runtime()
                if args.transparent:
                    command('transparent')
                command('focus')
                time.sleep(.4)
                state = sample('initial')
                pointer(state['owner']['rect'][0] + 300, state['owner']['rect'][1] + 200)
                for _ in range(2):
                    capture.button(True)
                    time.sleep(.1)
                    capture.button(False)
                    time.sleep(.1)
                clicked = command('sample')
                report['body_clicks'] = clicked['body_clicks']
                assert clicked['body_clicks'] > 0, 'Client input did not reach the owner'
                start = [state['owner']['rect'][0] + 200, state['owner']['rect'][1] + 16]
                pointer(*start)
                time.sleep(.15)
                report['before_press'] = command('sample')
                capture.button(True)
                try:
                    time.sleep(.15)
                    for step in range(1, 31):
                        capture.pointer(start[0], start[1] + (950 - start[1]) * step / 30)
                        time.sleep(.03)
                    time.sleep(.3)
                finally:
                    capture.button(False)
                time.sleep(.5)
                state = sample('dragged-below-workarea')
                report['drag_delta'] = state['owner']['rect'][1] - report['cases'][0]['state']['owner']['rect'][1]
                report['passed'] = report['drag_delta'] > 500 and all(case['passed'] for case in report['cases'])
            finally:
                app.stdin.close()
                try:
                    app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait(timeout=3)
                report['exit_code'] = app.returncode
                report['passed'] &= app.returncode == 0
                xlib.XCloseDisplay(display)
except Exception as error:
    report['error'] = str(error) or type(error).__name__
finally:
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
