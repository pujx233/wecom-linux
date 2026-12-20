#!/usr/bin/env python3
"""Keep odd physical WM geometry stable across target-window DPI conversion."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import subprocess
import threading


def reader(process):
    replies = queue.Queue()

    def run():
        try:
            for line in process.stdout:
                replies.put(json.loads(line))
        except Exception as error:
            replies.put(error)
        replies.put(None)

    threading.Thread(target=run, daemon=True).start()
    return replies


def send(process, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()


def receive(replies, phase):
    try:
        event = replies.get(timeout=10)
    except queue.Empty as error:
        raise AssertionError('Timed out waiting for ' + phase) from error
    assert isinstance(event, dict) and event.get('phase', event.get('command')) == phase, (phase, event)
    return event


def stop(process):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def muldiv(value, numerator, denominator):
    result = (abs(value) * numerator + denominator // 2) // denominator
    return -result if value < 0 else result


def logical_rect(rect, metadata):
    dpi = metadata['window_dpi']
    default_x, default_y = metadata['monitor_default_dpi']
    return [muldiv(value, dpi, default_x if index % 2 == 0 else default_y)
            for index, value in enumerate(rect)]


def physical_rect(rect, metadata):
    dpi = metadata['window_dpi']
    default_x, default_y = metadata['monitor_default_dpi']
    return [muldiv(value, default_x if index % 2 == 0 else default_y, dpi)
            for index, value in enumerate(rect)]


def callbacks(event):
    return [event[key] for key in ('position_callbacks', 'moves', 'sizes')]


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), default='32')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
runtime = args.runtime.resolve(strict=True)
here = Path(__file__).resolve().parent
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'odd-geometry.c'),
                    '-o', str(qa / 'fixture.exe'), '-luser32', '-lshcore'], stdout=log, stderr=log, check=True)
    subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'frame-remap-wm.c'),
                    '-o', str(qa / 'wm'), '-lX11'], stdout=log, stderr=log, check=True)
env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY'):
    env.pop(key, None)
env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
           XDG_RUNTIME_DIR=str(qa / 'runtime'), XMODIFIERS='@im=none', WINEDEBUG='-all', TMPDIR=str(qa / 'tmp'),
           WECOM_ODD_GEOMETRY_FIXTURE='1',
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
report = {'bits': args.bits, 'host_desktop_used': False, 'account_used': False, 'passed': False,
          'complete': False, 'expected_cases': 6, 'cases': {},
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in (Path(__file__), here / 'odd-geometry.c', here / 'frame-remap-wm.c')}}
read_fd, write_fd = os.pipe()
with (qa / 'xvfb.log').open('w') as log:
    xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '1600x1000x24',
        '-dpi', '192', '-nolisten', 'tcp', '-noreset', '-ac'], pass_fds=(write_fd,), stdout=log, stderr=log)
os.close(write_fd)
wm = app = None
try:
    assert select.select([read_fd], [], [], 10)[0], 'Private X11 server did not start'
    number = os.read(read_fd, 40).decode().strip()
    assert number.isdigit(), number
    env['DISPLAY'] = ':' + number
    with (qa / 'boot.log').open('w') as log:
        subprocess.run([str(runtime / 'bin/wine'), 'wineboot.exe', '-u'], env=env,
                       stdout=log, stderr=log, check=True, timeout=45)
        subprocess.run([str(runtime / 'bin/wine'), 'reg.exe', 'add', 'HKCU\\Control Panel\\Desktop',
                        '/v', 'LogPixels', '/t', 'REG_DWORD', '/d', '192', '/f'], env=env,
                       stdout=log, stderr=log, check=True, timeout=15)
        for option in ('-k', '-w'):
            subprocess.run([str(runtime / 'bin/wineserver'), option], env=env,
                           stdout=log, stderr=log, check=True, timeout=15)
    with (qa / 'wm.log').open('w') as log:
        wm = subprocess.Popen([str(qa / 'wm')], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=log, text=True, bufsize=1)
    assert select.select([wm.stdout], [], [], 5)[0] and wm.stdout.readline().strip() == 'ready'
    wm_replies = reader(wm)

    def host(command='stats'):
        send(wm, command)
        return receive(wm_replies, command)

    for frame in ('0', '1'):
        for awareness in ('unaware', 'system', 'pm'):
            name = f'frame-{frame}-{awareness}'
            case = report['cases'][name] = {'passed': False, 'samples': [], 'checks': {}}
            try:
                env['WINE_X11_OWNED_FRAME'] = frame
                with (qa / (name + '.log')).open('w') as log:
                    app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), awareness],
                        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
                replies = reader(app)

                def wait(phase):
                    event = receive(replies, phase)
                    case['samples'].append({'application': event})
                    assert event['api_ok'], event
                    return event

                def request(command):
                    send(app, command)
                    return wait(command)

                def native():
                    event = host()
                    case['samples'].append({'native': event})
                    return event

                ready = wait('ready')
                host(f"target {ready['frame']} {ready['body']}")
                initial = native()
                assert ready['window_awareness'] == {'unaware': 0, 'system': 1, 'pm': 2}[awareness], ready
                assert ready['monitor_default_dpi'][0] == ready['monitor_default_dpi'][1] > 96, ready
                assert ready['window_dpi'] > 0 and all(ready['monitor_raw_dpi']), ready
                if awareness == 'unaware':
                    assert ready['window_dpi'] == 96, ready
                elif awareness == 'pm':
                    assert ready['window_dpi'] == ready['monitor_default_dpi'][0], ready
                case['dpi'] = {key: ready[key] for key in ('window_dpi', 'monitor_default_dpi', 'monitor_raw_dpi')}
                case['checks']['native_role'] = (ready['frame'] != ready['body']) == (frame == '1')
                bx, by = ready['border'] if frame == '1' else (0, 0)
                bx, by = bx + bx % 2, by + by % 2

                def outer(rect):
                    return [rect[0] - bx, rect[1] - by, rect[2] + bx, rect[3] + by]

                def matches(actual, body):
                    return actual['body_rect'] == body and actual['frame_rect'] == outer(body)

                expected_initial = physical_rect([200, 180, 520, 420], ready)
                case['checks']['initial_geometry'] = (ready['rect'] == [200, 180, 520, 420] and
                    matches(initial, expected_initial))
                for index, target in enumerate(([-21, -17, 782, 590], [37, 29, 846, 638])):
                    if index == 1 and frame == '1' and awareness == 'unaware':
                        switched = request('pump-pm')
                        case['checks']['target_context_preserved'] = (switched['window_awareness'] == 0 and
                            switched['pump_awareness'] == 2 and switched['window_dpi'] == 96)
                    x, y, right, bottom = outer(target)
                    host(f'host-move {x} {y} {right - x} {bottom - y}')
                    states = []
                    natives = []
                    for unused in range(3):
                        states.append(request('dispatch'))
                        natives.append(native())
                    logical = logical_rect(target, ready)
                    prefix = 'host-' + str(index)
                    case['checks'][prefix + '-geometry'] = all(
                        state['rect'] == logical and matches(physical, target)
                        for state, physical in zip(states, natives))
                    case['checks'][prefix + '-quiet-callbacks'] = all(
                        callbacks(state) == callbacks(states[0]) for state in states[1:])
                    case['checks'][prefix + '-quiet-configs'] = all(
                        physical['config_requests'] == natives[0]['config_requests'] for physical in natives[1:])
                moved = request('app-move')
                after_move = native()
                logical = [410, 230, 721, 487]
                physical = physical_rect(logical, ready)
                case['checks']['explicit_application_geometry'] = (moved['rect'] == logical and
                    matches(after_move, physical))
                quiet = request('dispatch')
                quiet_native = native()
                case['checks']['application_geometry_stable'] = (quiet['rect'] == logical and
                    callbacks(quiet) == callbacks(moved) and matches(quiet_native, physical) and
                    quiet_native['config_requests'] == after_move['config_requests'])
                send(app, 'quit')
                case['exit_code'] = app.wait(timeout=5)
                case['passed'] = case['exit_code'] == 0 and all(case['checks'].values())
            except Exception as error:
                case['error'] = str(error) or type(error).__name__
            finally:
                try:
                    stop(app)
                except Exception as error:
                    case['cleanup_error'] = str(error)
                    case['passed'] = False
                (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    report['complete'] = len(report['cases']) == report['expected_cases']
finally:
    cleanup_errors = []
    try:
        stop(app)
    except Exception as error:
        cleanup_errors.append({'process': 'fixture', 'error': str(error)})
    for option in ('-k', '-w'):
        try:
            result = subprocess.run([str(runtime / 'bin/wineserver'), option], env=env, timeout=10)
            assert result.returncode in ((0, 1) if option == '-k' else (0,)), result.returncode
        except Exception as error:
            cleanup_errors.append({'process': 'wineserver ' + option, 'error': str(error)})
    for name, process in (('wm', wm), ('xvfb', xserver)):
        try:
            stop(process)
        except Exception as error:
            cleanup_errors.append({'process': name, 'error': str(error)})
    os.close(read_fd)
if cleanup_errors:
    report['cleanup_errors'] = cleanup_errors
report['passed'] = (not cleanup_errors and report['complete'] and
                    all(case['passed'] for case in report['cases'].values()))
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(qa / 'result.json'), 'passed': report['passed'],
                  'cases': {name: {key: value for key, value in case.items() if key != 'samples'}
                            for name, case in report['cases'].items()}}))
raise SystemExit(0 if report['passed'] else 1)
