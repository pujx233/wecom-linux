#!/usr/bin/env python3
"""Keep drawing and taskbar updates from undoing a split host restore acknowledgement."""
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


def capture_errors(process, path, details):
    limit = 1024 * 1024

    def run():
        total = 0
        with path.open('wb') as log:
            while block := process.stderr.buffer.read(16384):
                if total < limit:
                    log.write(block[:limit - total])
                    log.flush()
                total += len(block)
            if total > limit:
                log.write(f'\n[Log capped at {limit} bytes; received {total} bytes]\n'.encode())
        details.update(received_bytes=total, truncated=total > limit)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def send(process, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()


def receive(replies, phase):
    try:
        event = replies.get(timeout=15)
    except queue.Empty as error:
        raise AssertionError('Timed out waiting for ' + phase) from error
    assert isinstance(event, dict) and event.get('phase', event.get('command')) == phase, (phase, event)
    return event


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), default='32')
parser.add_argument('--frames', choices=('0', '1', 'both'), default='both')
parser.add_argument('--operation', choices=('layered', 'layered-same', 'taskbar-add', 'taskbar-delete'),
                    action='append')
parser.add_argument('--order', choices=('geometry-first', 'state-first'), action='append')
parser.add_argument('--initial-map-only', action='store_true',
                    help='Only test maximize and stacking while waiting for map acknowledgement')
parser.add_argument('--deferred-max-only', action='store_true',
                    help='Only test style, position, drawing and attribute commits after accepting deferred MAX')
args = parser.parse_args()
if args.initial_map_only and args.deferred_max_only:
    parser.error('Select only one focused scenario')
if args.deferred_max_only and args.frames == '0':
    parser.error('The deferred MAX transaction requires a shared frame')
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
runtime = args.runtime.resolve()
here = Path(__file__).resolve().parent
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'state-refresh.c'),
                    '-o', str(qa / 'fixture.exe'), '-luser32', '-lgdi32', '-lole32', '-luuid'],
                   stdout=log, stderr=log, check=True)
    subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'state-refresh-wm.c'),
                    '-o', str(qa / 'wm'), '-lX11'], stdout=log, stderr=log, check=True)
env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY'):
    env.pop(key, None)
env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
           XDG_RUNTIME_DIR=str(qa / 'runtime'), XMODIFIERS='@im=none', WINEDEBUG='-all,+x11drv',
           TMPDIR=str(qa / 'tmp'), WECOM_STATE_REFRESH_FIXTURE='1',
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
report = {'bits': args.bits, 'host_desktop_used': False, 'account_used': False, 'passed': False, 'cases': {},
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in (Path(__file__), here / 'state-refresh.c', here / 'state-refresh-wm.c')}}
read_fd, write_fd = os.pipe()
with (qa / 'xvfb.log').open('w') as log:
    xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '1600x1000x24',
        '-nolisten', 'tcp', '-noreset', '-ac'], pass_fds=(write_fd,), stdout=log, stderr=log)
os.close(write_fd)
wm = app = None
log_threads = []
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

    def host(command):
        send(wm, command)
        return receive(wm_replies, command)

    frames = ('1',) if args.deferred_max_only else ('0', '1') if args.frames == 'both' else (args.frames,)
    operations = args.operation or ('layered', 'layered-same', 'taskbar-add', 'taskbar-delete')
    for frame in frames:
        env['WINE_X11_OWNED_FRAME'] = frame
        orders = ('initial-map',) if args.initial_map_only else (
            'initial-map', *(args.order or ('geometry-first', 'state-first')))
        if args.deferred_max_only:
            orders = ('deferred-max-accept',)
        elif frame == '1' and not args.initial_map_only:
            orders = ('deferred-max-accept', *orders)
        for order in orders:
            case_operations = ('layered',) if order == 'initial-map' else (
                ('style-only', 'frame-refresh', 'layered-refresh', 'attributes-refresh')
                if order == 'deferred-max-accept' else operations)
            for operation in case_operations:
                name = f'frame-{frame}-{order}-{operation}'
                case = report['cases'][name] = {'passed': False, 'events': []}
                log_thread = None
                try:
                    if order == 'initial-map':
                        host('hold-map')
                    fixture_operation = 'accept-max' if order == 'deferred-max-accept' else operation
                    app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), fixture_operation],
                        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        text=True, bufsize=1)
                    case['stderr'] = {}
                    log_thread = capture_errors(app, qa / (name + '.log'), case['stderr'])
                    log_threads.append(log_thread)
                    replies = reader(app)

                    def wait(phase):
                        event = receive(replies, phase)
                        case['events'].append(event)
                        assert event['api_ok'], event
                        return event

                    def request(command):
                        send(app, command)
                        return wait(command)

                    def maximum_ready(application, native):
                        return (application['maximized'] and native['maximized'] and
                                application['rect'] == native['rect'] == [0, 0, 1600, 960])

                    def wait_maximum(application, native):
                        deadline = time.monotonic() + 5
                        while not maximum_ready(application, native) and time.monotonic() < deadline:
                            application = request('dispatch')
                            native = host('stats')
                        assert maximum_ready(application, native), (application, native)
                        return application, native

                    ready = wait('ready')
                    native = host('target ' + str(ready['native']))
                    left, top, right, bottom = native['rect']
                    restore_geometry = f'geometry {left} {top} {right - left} {bottom - top}'

                    if order == 'deferred-max-accept':
                        host('host-max')
                        request('dispatch')
                        deferred = request('dispatch')
                        before_accept = host('stats')
                        case['deferred_before_accept'] = (deferred['deferred_max_commands'] > 0 and
                            not deferred['maximized'] and deferred['rect'] == ready['rect'] and
                            before_accept['maximized'] and before_accept['rect'] == [0, 0, 1600, 960])
                        accepted = request('accept-max')
                        case['accepted_state_only'] = accepted['maximized'] and accepted['rect'] == ready['rect']
                        resumed = request('dispatch' if operation == 'style-only' else operation)
                        after_resume = host('stats')
                        resumed, after_resume = wait_maximum(resumed, after_resume)
                        quiet = request('dispatch')
                        quiet_native = host('stats')
                        repeated = request('dispatch')
                        repeated_native = host('stats')
                        case['native_identity_preserved'] = all(event['native'] == ready['native']
                            for event in (accepted, resumed, quiet, repeated))
                        case['host_geometry_preserved'] = (maximum_ready(quiet, quiet_native) and
                            maximum_ready(repeated, repeated_native) and
                            resumed['client'] == quiet['client'] == repeated['client'] == [0, 0, 1600, 960])
                        case['no_new_host_request'] = all(event[key] == before_accept[key]
                            for event in (after_resume, quiet_native, repeated_native)
                            for key in ('max_requests', 'state_requests', 'config_requests'))
                        case['accepted_callbacks_stable'] = all(
                            event['deferred_max_commands'] == deferred['deferred_max_commands'] and
                            event['restore_commands'] == deferred['restore_commands']
                            for event in (accepted, resumed, quiet, repeated))
                        restored = request('finish')
                        after_restore = host('stats')
                        deadline = time.monotonic() + 5
                        while (restored['maximized'] or after_restore['maximized'] or
                               restored['rect'] != ready['rect'] or after_restore['rect'] != native['rect']):
                            assert time.monotonic() < deadline, (restored, after_restore)
                            restored = request('dispatch')
                            after_restore = host('stats')
                        quiet_restore = request('dispatch')
                        quiet_restore_native = host('stats')
                        case['normal_restore'] = (quiet_restore['rect'] == ready['rect'] and
                            quiet_restore['client'] == ready['client'] and not quiet_restore['maximized'] and
                            not quiet_restore_native['maximized'] and quiet_restore_native['rect'] == native['rect'])
                        case['restore_callbacks_stable'] = all(quiet_restore[key] == restored[key]
                            for key in ('deferred_max_commands', 'restore_commands'))
                        send(app, 'quit')
                        case['exit_code'] = app.wait(timeout=5)
                        case['passed'] = case['exit_code'] == 0 and all(case[key] for key in
                            ('deferred_before_accept', 'accepted_state_only', 'host_geometry_preserved',
                             'native_identity_preserved', 'no_new_host_request',
                             'accepted_callbacks_stable', 'normal_restore',
                             'restore_callbacks_stable'))
                        continue

                    if order == 'initial-map':
                        case['counters_reset'] = all(native[key] == 0 for key in
                            ('max_requests', 'state_requests', 'config_requests'))
                        maximum = request('maximize')
                        before_ack = host('stats')
                        case['before_map_ack'] = {'application': maximum, 'native': before_ack}
                        case['max_waits_for_map_ack'] = (maximum['maximized'] and
                            not before_ack['maximized'] and before_ack['max_requests'] == 0)
                        host('map-ack')
                        maximum, after_maximum = wait_maximum(maximum, host('stats'))
                        case['single_max_request'] = after_maximum['max_requests'] == 1
                        quiet = request('dispatch')
                        quiet_native = host('stats')
                        repeated = request('dispatch')
                        repeated_native = host('stats')
                        case['maximum_stable'] = (maximum_ready(quiet, quiet_native) and
                            maximum_ready(repeated, repeated_native) and
                            quiet_native['max_requests'] == repeated_native['max_requests'] == 1)
                        case['no_unrequested_restore'] = all(event['restore_commands'] == 0 for event in
                            (maximum, quiet, repeated))
                        restored = request('finish')
                        after_restore = host('stats')
                        deadline = time.monotonic() + 5
                        while (restored['maximized'] or after_restore['maximized'] or
                               restored['rect'] != ready['rect'] or after_restore['rect'] != native['rect']):
                            assert time.monotonic() < deadline, (restored, after_restore)
                            restored = request('dispatch')
                            after_restore = host('stats')
                        case['normal_restore'] = True
                        if frame == '1':
                            # Put the peer below us on X11 while Wine waits for its WM_STATE.
                            host('hold-map')
                            peer = str(request('peer')['peer'])
                            host('lower ' + peer)
                            lowered = request('below-peer')
                            before = case['stack_before_ack'] = host('stack ' + peer)
                            assert lowered['below_peer'] and not before['below_peer'], before
                            host('map-ack')
                            deadline = time.monotonic() + 5
                            while True:
                                dispatched = request('dispatch')
                                after = case['stack_after_ack'] = host('stack ' + peer)
                                if after['below_peer']:
                                    break
                                assert time.monotonic() < deadline, ('Peer still below target after map-ack', after)
                            assert dispatched['below_peer'], dispatched
                        send(app, 'quit')
                        case['exit_code'] = app.wait(timeout=5)
                        case['passed'] = case['exit_code'] == 0 and all(case[key] for key in
                            ('counters_reset', 'max_waits_for_map_ack', 'single_max_request', 'maximum_stable',
                             'no_unrequested_restore', 'normal_restore'))
                        continue

                    def taskbar_state(deleted):
                        deadline = time.monotonic() + 5
                        while True:
                            status = host('stats')
                            flags = [bool(status[key]) for key in ('skip_taskbar', 'skip_pager', 'skip_switcher')]
                            if flags == [deleted] * 3:
                                return status
                            assert time.monotonic() < deadline, ('Taskbar state was not acknowledged', status)
                            request('dispatch')

                    if operation.startswith('taskbar-'):
                        request('prepare-taskbar')
                        case['taskbar_precondition'] = taskbar_state(operation == 'taskbar-add')
                    maximized = request('maximize')
                    max_native = host('stats')
                    maximized, max_native = wait_maximum(maximized, max_native)
                    assert (maximized['maximized'] and max_native['maximized'] and
                            maximized['rect'] == max_native['rect'] == [0, 0, 1600, 960]), (maximized, max_native)
                    host('reset')
                    request('arm')
                    if order == 'geometry-first':
                        case['host_restore_geometry'] = host(restore_geometry)
                        request('dispatch')
                    host('state')
                    send(app, 'dispatch')
                    wait('callback')
                    if order == 'state-first':
                        case['host_restore_geometry'] = host(restore_geometry)
                    # A client configure can precede MAX and overwrite the WM's saved normal size.
                    # Establish the intended host restore before testing the application's refresh.
                    case['before_refresh_native'] = host('stats')
                    case['restore_geometry_established'] = all(event['rect'] == native['rect'] for event in
                        (case['host_restore_geometry'], case['before_refresh_native']))
                    assert case['restore_geometry_established'], case['before_refresh_native']
                    send(app, 'continue')
                    stale = wait('before-refresh')
                    assert stale['maximized'], 'The fixture did not reach stale Win32 MAX state'
                    wait('refreshed')
                    wait('dispatch')
                    if operation.startswith('taskbar-'):
                        after_refresh = taskbar_state(operation == 'taskbar-delete')
                        case['taskbar_update_acknowledged'] = True
                    else:
                        after_refresh = host('stats')
                    case['after_refresh'] = after_refresh
                    case['refresh_preserved_restore'] = (after_refresh['max_requests'] == 0 and
                        not after_refresh['maximized'] and after_refresh['rect'] == native['rect'])
                    quiet = request('dispatch')
                    repeated = request('dispatch')
                    case['restore_callbacks_stable'] = quiet['callbacks'] == repeated['callbacks']
                    restored = request('finish')
                    after_restore = host('stats')
                    case['restore_completed'] = (not restored['maximized'] and not after_restore['maximized'] and
                        restored['rect'] == ready['rect'] and after_restore['rect'] == native['rect'])
                    moved = request('geometry')
                    after_move = host('stats')
                    case['explicit_geometry'] = moved['rect'] == after_move['rect'] == [780, 360, 1140, 620]
                    host('reset')
                    maximum = request('maximize')
                    after_maximum = host('stats')
                    maximum, after_maximum = wait_maximum(maximum, after_maximum)
                    case['explicit_maximize'] = (maximum['maximized'] and after_maximum['maximized'] and
                        after_maximum['max_requests'] > 0 and after_maximum['rect'] == [0, 0, 1600, 960])
                    send(app, 'quit')
                    case['exit_code'] = app.wait(timeout=5)
                    case['passed'] = all(case[key] for key in ('restore_geometry_established',
                        'refresh_preserved_restore', 'restore_callbacks_stable', 'restore_completed',
                        'explicit_geometry', 'explicit_maximize'))
                    case['passed'] &= case['exit_code'] == 0
                except Exception as error:
                    case['error'] = str(error) or type(error).__name__
                finally:
                    if order == 'initial-map':
                        try:
                            host('map-ack')
                        except Exception as error:
                            case['cleanup_error'] = str(error)
                            case['passed'] = False
                    if app and app.poll() is None:
                        app.terminate()
                        app.wait(timeout=5)
                    if log_thread:
                        log_thread.join(timeout=1)
                    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
finally:
    if app and app.poll() is None:
        app.terminate()
        app.wait(timeout=5)
    subprocess.run([str(runtime / 'bin/wineserver'), '-k'], env=env, timeout=10)
    subprocess.run([str(runtime / 'bin/wineserver'), '-w'], env=env, timeout=10)
    for thread in log_threads:
        thread.join(timeout=1)
    if wm and wm.poll() is None:
        wm.terminate()
        wm.wait(timeout=5)
    xserver.terminate()
    xserver.wait(timeout=5)
    os.close(read_fd)
report['passed'] = bool(report['cases']) and all(case['passed'] for case in report['cases'].values())
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(qa / 'result.json'), 'passed': report['passed'],
                  'cases': {name: {key: value for key, value in case.items() if key != 'events'}
                            for name, case in report['cases'].items()}}))
raise SystemExit(0 if report['passed'] else 1)
