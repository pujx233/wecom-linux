#!/usr/bin/env python3
"""Require remapped windows to retain the Win32 position and explicit hidden moves."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading

assert Path('/etc/wecom-repro-profile').is_file(), 'Run in the disposable desktop VM'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--prefix', type=Path, required=True, help='Idle VM-owned blank prefix')
parser.add_argument('--bits', type=int, choices=[32, 64], default=64)
parser.add_argument('--keep-prefixes', action='store_true')
cases = ('shadow-normal', 'shadow-explicit', 'plain-normal', 'plain-explicit', 'shadow-max', 'plain-max')
parser.add_argument('--case', choices=['all', *cases], default='all')
args = parser.parse_args()
root = args.output.resolve()
assert root.is_relative_to(Path.home() / 'qa')
assert args.prefix.resolve().is_relative_to(Path.home() / 'qa')
root.mkdir(exist_ok=False)
(root / '.wecom-frame-qa').touch()
runtime = args.runtime.resolve()
source = Path(__file__).with_name('remap-position.c')
fixture = root / 'remap-position.exe'
compiler = 'i686' if args.bits == 32 else 'x86_64'
subprocess.run([compiler + '-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                '-o', str(fixture), '-luser32', '-lgdi32'], check=True)
report = {'bits': args.bits, 'cases': [], 'passed': False,
          'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
          'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'runtime_sha256': {n: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / n).read_bytes()).hexdigest()
                             for n in ('win32u.so', 'winex11.so')}}


def geometry(xid):
    text = subprocess.check_output(['xwininfo', '-all', '-tree', '-id', str(xid)], text=True)
    patterns = (r'Absolute upper-left X:\s+(-?\d+)', r'Absolute upper-left Y:\s+(-?\d+)',
                r'Relative upper-left X:\s+(-?\d+)', r'Relative upper-left Y:\s+(-?\d+)',
                r'Width:\s+(\d+)', r'Height:\s+(\d+)')
    values = [int(re.search(pattern, text)[1]) for pattern in patterns]
    return {'absolute': values[:2], 'relative': values[2:4], 'size': values[4:],
            'parent': int(re.search(r'Parent window id:\s+(0x[0-9a-f]+)', text)[1], 16),
            'map_state': re.search(r'Map State:\s+([^\n]+)', text)[1]}


for name in cases if args.case == 'all' else (args.case,):
    qa = root / name
    qa.mkdir()
    (qa / '.wecom-frame-qa').touch()
    shutil.copytree(args.prefix, qa / 'prefix', symlinks=True)
    env = os.environ | {
        'WINEPREFIX': str(qa / 'prefix'), 'WINESERVER': str(runtime / 'bin/wineserver'),
        'WINEDEBUG': '-all,+timestamp,+x11drv', 'WINE_X11_OWNED_FRAME': '1',
        'WINE_X11_FRAME_ATTACHED_CLASSES': 'RemapPositionShadow',
        'WINE_X11_FRAME_DECORATION_CLASSES': 'RemapPositionShadow',
        'WINEDLLOVERRIDES': 'winewayland.drv=d;mscoree,mshtml,winemenubuilder=',
        'DBUS_SYSTEM_BUS_ADDRESS': 'unix:path=' + str(qa / 'no-system-bus'),
    }
    plain, maximized = name.startswith('plain'), name.endswith('-max')
    commands = ['hide', 'show', 'hide', 'show']
    if name.endswith('-explicit'):
        commands = ['hide', 'move', 'show', 'hide', 'show']
    if maximized:
        commands = ['maximize', 'restore', 'maximize', 'hide', 'show', 'restore']
    options = (['--plain'] if plain else []) + (['--resizable'] if maximized else [])
    case = {'name': name, 'events': [], 'passed': False}
    report['cases'].append(case)
    with (qa / 'wine.log').open('w') as log:
        app = subprocess.Popen([str(runtime / 'bin/wine'), str(fixture), *options], env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True)
        replies = queue.Queue()

        def read(stream=app.stdout, target=replies):
            for line in stream:
                if line.startswith('{'):
                    target.put(json.loads(line))

        threading.Thread(target=read, daemon=True).start()
        desired, max_rect, initial = [400, 300, 640, 460], None, None
        try:
            for command in ['ready', *commands]:
                if command != 'ready':
                    app.stdin.write(command + '\n')
                    app.stdin.flush()
                state = replies.get(timeout=20)
                assert state['phase'] == command, state
                item = {'command': command, 'state': state}
                case['events'].append(item)
                native = {role: geometry(state[role]) for role in ('frame', 'body')}
                props = subprocess.check_output(['xprop', '-id', str(state['frame']), 'WM_NORMAL_HINTS',
                                                  '_GTK_FRAME_EXTENTS', 'WM_STATE'], text=True)
                item.update(native=native, properties=props)
                if initial is None:
                    initial = state
                if command == 'move':
                    desired = [650, 420, 890, 580]
                if command == 'maximize':
                    max_rect = state['rect']
                    assert state['maximized'] and max_rect != desired, state
                elif not state['maximized']:
                    assert state['rect'] == desired, (command, state['rect'], desired)
                elif command == 'show':
                    assert state['rect'] == max_rect, (state['rect'], max_rect)
                assert all(state[key] == initial[key] for key in ('hwnd', 'owner', 'frame', 'body'))
                if state['visible']:
                    assert native['body']['absolute'] == state['rect'][:2], item
                    assert native['body']['size'] == [state['rect'][2] - state['rect'][0],
                                                     state['rect'][3] - state['rect'][1]], item
                    margin = 0 if plain else 10
                    assert native['frame']['absolute'] == [state['rect'][0] - margin,
                                                           state['rect'][1] - margin], item
                    if not plain:
                        assert native['body']['relative'] == [10, 10], item
                        assert state['shadow_frame'] == state['frame'], state
                if command == 'restore':
                    assert not state['maximized'] and state['rect'] == desired, state
            case['passed'] = True
        except Exception as error:
            case['error'] = str(error) or type(error).__name__
        finally:
            if app.poll() is None:
                try:
                    app.stdin.write('quit\n')
                    app.stdin.flush()
                    app.wait(timeout=10)
                except (BrokenPipeError, subprocess.TimeoutExpired):
                    app.kill()
                    app.wait(timeout=5)
            case['exit_code'] = app.returncode
            case['passed'] &= app.returncode == 0
            subprocess.run([env['WINESERVER'], '-k'], env=env, timeout=10)
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
    if case['passed'] and not args.keep_prefixes:
        assert (qa / '.wecom-frame-qa').is_file() and not (qa / 'prefix').is_symlink()
        shutil.rmtree(qa / 'prefix')
    (root / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'name': name, 'passed': case['passed'], 'error': case.get('error')}), flush=True)
report['passed'] = all(case['passed'] for case in report['cases'])
(root / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
raise SystemExit(0 if report['passed'] else 1)
