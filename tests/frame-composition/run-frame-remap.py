#!/usr/bin/env python3
"""Preserve requested geometry when a withdrawing WM reparents without ConfigureNotify."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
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


def shifted(rect, dx, dy, dw=0, dh=0):
    return [rect[0] + dx, rect[1] + dy, rect[2] + dx + dw, rect[3] + dy + dh]


def stop(process):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), default='32')
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--full-workarea', action='store_true', help='Exercise SW_SHOW when the work area fills the monitor')
mode.add_argument('--pending-map-only', action='store_true', help='Run only first-map protocol cases')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
runtime = args.runtime.resolve(strict=True)
here = Path(__file__).resolve().parent
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'frame-remap.c'),
                    '-o', str(qa / 'fixture.exe'), '-luser32', '-lgdi32'], stdout=log, stderr=log, check=True)
    subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'frame-remap-wm.c'),
                    '-o', str(qa / 'wm'), '-lX11'], stdout=log, stderr=log, check=True)
env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY'):
    env.pop(key, None)
env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
           XDG_RUNTIME_DIR=str(qa / 'runtime'), XMODIFIERS='@im=none', WINEDEBUG='-all', TMPDIR=str(qa / 'tmp'),
           WECOM_FRAME_REMAP_FIXTURE='1', WINE_X11_FIXED_TRANSIENT_ARGB='1',
           WINE_X11_FIXED_TRANSIENT_UTILITY='1', WINE_X11_FRAME_ATTACHED_CLASSES='FrameRemapDecoration',
           WINE_X11_FRAME_DECORATION_CLASSES='FrameRemapDecoration',
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
report = {'bits': args.bits, 'host_desktop_used': False, 'account_used': False, 'passed': False, 'cases': {},
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in (Path(__file__), here / 'frame-remap.c', here / 'frame-remap-wm.c')}}
read_fd, write_fd = os.pipe()
with (qa / 'xvfb.log').open('w') as log:
    screen = '1600x960x24' if args.full_workarea else '1600x1000x24'
    xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', screen,
        '-nolisten', 'tcp', '-noreset', '-ac'], pass_fds=(write_fd,), stdout=log, stderr=log)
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
    with (qa / 'wm.log').open('w') as log:
        wm = subprocess.Popen([str(qa / 'wm')], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=log, text=True, bufsize=1)
    assert select.select([wm.stdout], [], [], 5)[0] and wm.stdout.readline().strip() == 'ready'
    wm_replies = reader(wm)

    def host(command='stats'):
        send(wm, command)
        return receive(wm_replies, command)

    variants = [('shared-shadow', '1', 'shadow'), ('shared-plain', '1', 'plain'),
                ('ordinary', '0', 'plain')]
    if args.pending_map_only:
        variants = []
    for variant, frame, decoration in variants:
        operations = ('maximize',) if args.full_workarea else ('initial-move', 'remap', 'hidden-move', 'maximize')
        for operation in operations:
            if decoration == 'shadow' and operation in ('initial-move', 'maximize'):
                continue
            name = variant + '-' + operation
            case = report['cases'][name] = {'passed': False, 'samples': [], 'checks': {}}
            try:
                env['WINE_X11_OWNED_FRAME'] = frame
                with (qa / (name + '.log')).open('w') as log:
                    initial_move = 'initial-move' if operation == 'initial-move' else 'normal'
                    app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'),
                        decoration, initial_move],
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

                def settle(managed):
                    deadline = time.monotonic() + 5
                    while True:
                        event = native()
                        if bool(event['managed']) == managed:
                            request('dispatch')
                            return native()
                        assert time.monotonic() < deadline, ('WM state did not settle', event)
                        request('dispatch')

                ready = wait('ready')
                host(f"target {ready['frame']} {ready['body']}")
                initial = settle(True)
                normal = [650, 320, 1030, 600] if operation == 'initial-move' else [200, 180, 520, 420]
                assert ready['rect'] == normal and initial['body_rect'] == normal, (ready, initial)
                assert initial['parent'] != initial['root'], 'WM container was not installed'
                case['checks']['native_role'] = (ready['frame'] != ready['body']) == (frame == '1')
                expected_extents = [4] * 4 if frame == '1' else [0] * 4
                case['checks']['declared_extents'] = initial['gtk_extents'] == expected_extents
                original_frame = initial['frame_rect']
                if operation == 'initial-move':
                    case['checks']['first_map_request'] = initial['first_map_xy'] == original_frame[:2]
                if operation == 'maximize':
                    maximized = request('maximize')
                    maximum = native()
                    case['checks']['maximized'] = (maximized['maximized'] and maximum['maximized'] and
                        maximized['rect'] == maximum['body_rect'] == [0, 0, 1600, 960])
                cycles = 0 if operation == 'initial-move' else 3 if operation == 'remap' else 1
                stable = True
                hidden_unchanged = True
                protocol = True
                for cycle in range(cycles):
                    before = request('dispatch')
                    previous = native()
                    request('hide')
                    hidden_native = settle(False)
                    hidden = request('dispatch')
                    hidden_unchanged &= hidden['rect'] == before['rect'] and not hidden['visible']
                    protocol &= (hidden_native['withdrawals'] == previous['withdrawals'] + 1 and
                        hidden_native['parent'] == hidden_native['root'] and
                        hidden_native['frame_rect'][:2] == hidden_native['withdrawn_xy'] and
                        hidden_native['withdrawn_xy'] ==
                        [hidden_native['withdrawn_from_xy'][0] + expected_extents[0],
                         hidden_native['withdrawn_from_xy'][1] + expected_extents[2]] and
                        hidden_native['configs'] == hidden_native['withdraw_configs'])
                    if operation == 'hidden-move':
                        moved = request('move-hidden')
                        case['checks']['hidden_request'] = (not moved['visible'] and
                            moved['rect'] == [650, 320, 1030, 600])
                    request('show')
                    shown_native = settle(True)
                    shown = request('dispatch')
                    shown_native = native()
                    expected = [650, 320, 1030, 600] if operation == 'hidden-move' else normal
                    expected_frame = (shifted(original_frame, 450, 140, 60, 40)
                                      if operation == 'hidden-move' else original_frame)
                    if operation == 'maximize':
                        expected = [0, 0, 1600, 960]
                        expected_frame = [-4, -4, 1604, 964] if frame == '1' else expected
                        states = subprocess.check_output(['xprop', '-id', str(shown['frame']), '_NET_WM_STATE'],
                                                         env=env, text=True)
                        case['shown_state'] = states.strip()
                        case['checks']['show_maximized'] = (shown['maximized'] and shown_native['maximized'] and
                            '_NET_WM_STATE_MAXIMIZED_VERT' in states and '_NET_WM_STATE_MAXIMIZED_HORZ' in states and
                            '_NET_WM_STATE_FULLSCREEN' not in states)
                    stable &= (shown['rect'] == shown_native['body_rect'] == expected and
                        shown_native['frame_rect'] == expected_frame and shown['visible'] and
                        shown_native['parent'] != shown_native['root'] and
                        shown_native['maps'] == previous['maps'] + 1 and
                        shown['frame'] == ready['frame'] and shown['body'] == ready['body'])
                    case.setdefault('show_rects', []).append(shown['rect'])
                case['checks'].update(hidden_unchanged=hidden_unchanged, withdrawal_protocol=protocol,
                                      requested_geometry_preserved=stable)
                if operation == 'maximize':
                    restored = request('restore')
                    restored_native = native()
                    case['checks']['normal_restore'] = (not restored['maximized'] and
                        not restored_native['maximized'] and restored['rect'] == restored_native['body_rect'] == normal
                        and restored_native['frame_rect'] == original_frame)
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
    pending_variants = () if args.full_workarea else ('stale-config', 'readback', 'wm-placement')
    for variant in pending_variants:
        name = 'shared-shadow-pending-map-' + variant
        case = report['cases'][name] = {'passed': False, 'samples': [], 'checks': {}}
        try:
            clean = variant != 'stale-config'
            env['WINE_X11_OWNED_FRAME'] = '1'
            with (qa / (name + '.log')).open('w') as log:
                mode = 'pending-map-clean' if clean else 'pending-map-stale'
                app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), 'shadow', mode],
                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
            replies = reader(app)

            def pending_request(command):
                send(app, command)
                event = receive(replies, command)
                case['samples'].append({'application': event})
                assert event['api_ok'], event
                return event

            def pending_native():
                event = host()
                case['samples'].append({'native': event})
                return event

            def barrier():
                token = host('ping')['ping_sent']
                deadline = time.monotonic() + 5
                while True:
                    pending_request('dispatch')
                    native = pending_native()
                    if native['ping_reply'] == token:
                        return native
                    assert time.monotonic() < deadline, 'Native event protocol barrier did not reply'

            ready = receive(replies, 'ready')
            case['samples'].append({'application': ready})
            host(f"target {ready['frame']} {ready['body']}")
            if clean:
                hidden = barrier()
                case['checks']['hidden_event_barrier'] = (not hidden['maps'] and
                    hidden['body_rect'] == [400, 300, 640, 460] and hidden['ping_reply'] == hidden['ping_sent'])
            else:
                hidden = host('stale-config')
                case['samples'].append({'native': hidden})
                case['checks']['stale_config_protocol'] = (not hidden['maps'] and
                    hidden['frame_rect'] == hidden['body_rect'] == [400, 300, 640, 460])
            host('hold-map')
            pending_request('show')
            host(f"target {ready['frame']} {ready['body']}")
            before = pending_native()
            case['checks']['pending_map_protocol'] = (before['mapping_held'] and before['maps'] == 1
                and before['first_map_xy'] == [400, 300] and before['held_map_origin'] == [0, 0]
                and ready['rect'] == [400, 300, 640, 460])
            if clean:
                case['checks']['unconsumed_native_origin'] = before['body_rect'] == [0, 0, 240, 160]
            else:
                # Temporary reparent coordinates can become the final WM placement if there
                # is no later client move (readback). Queue a known move behind the stale event.
                pending_request('move-pending')
                before = barrier()
                case['checks']['explicit_move_pending'] = (
                    before['mapping_held'] and before['frame_rect'] == [400, 300, 640, 460] and
                    before['held_requests'] and before['held_requests'][-1]['x'] == 400 and
                    before['held_requests'][-1]['y'] == 300)
            attached = pending_request('attach')
            case['checks']['late_declared_layer'] = attached['shadow_frame'] == ready['frame']
            # The owner is still waiting for the Map ACK. A late shadow must not
            # move or resize that native window, even at a temporary WM origin.
            pending = barrier()
            case['checks']['pending_native_config'] = (
                pending['frame_rect'] == before['frame_rect'] and
                pending['held_requests'] == before['held_requests'])
            case['checks']['pending_application_position'] = attached['rect'] == [400, 300, 640, 460]
            expected, frame_rect = [400, 300, 640, 460], [400, 300, 640, 460]
            if variant == 'readback':
                # No application move is outstanding. Once acknowledged, the WM's origin is authoritative.
                assert pending['frame_rect'] == [0, 0, 240, 160] and not pending['held_requests']
                expected = frame_rect = [0, 0, 240, 160]
            if variant == 'wm-placement':
                host('host-config-pending 700 500 240 160')
                moved = barrier()
                case['checks']['post_map_native_config'] = (moved['mapping_held'] and
                    moved['body_rect'] == [700, 500, 940, 660])
                expected, frame_rect = [700, 500, 940, 660], [700, 500, 940, 660]
            host('release-map')
            deadline = time.monotonic() + 5
            while True:
                final = pending_request('dispatch')
                native = pending_native()
                if final['rect'] == native['body_rect']: break
                assert time.monotonic() < deadline, 'Map acknowledgement did not settle'
            case['checks']['completed_map'] = (not native['mapping_held'] and final['rect'] == expected
                and native['body_rect'] == final['rect'] and native['frame_rect'] == frame_rect
                and final['frame'] == ready['frame'] and final['body'] == ready['body'])
            if variant == 'wm-placement':
                host('host-move 800 600 240 160')
                barrier()
                moved = pending_request('dispatch')
                case['checks']['normal_wm_move'] = (moved['rect'] == [800, 600, 1040, 760]
                    and pending_native()['body_rect'] == moved['rect'])
            send(app, 'quit')
            case['exit_code'] = app.wait(timeout=5)
            case['passed'] = case['exit_code'] == 0 and all(case['checks'].values())
        except Exception as error:
            case['error'] = str(error) or type(error).__name__
        finally:
            stop(app)
            (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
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
report['passed'] = (not cleanup_errors and bool(report['cases']) and
                    all(case['passed'] for case in report['cases'].values()))
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(qa / 'result.json'), 'passed': report['passed'],
                  'cases': {name: {key: value for key, value in case.items() if key != 'samples'}
                            for name, case in report['cases'].items()}}))
raise SystemExit(0 if report['passed'] else 1)
