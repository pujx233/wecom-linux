#!/usr/bin/env python3
"""Check WM size acknowledgements during painting and completion after the final redraw."""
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


def receive(replies, phase):
    try:
        event = replies.get(timeout=15)
    except queue.Empty as error:
        raise AssertionError('Timed out waiting for ' + phase) from error
    assert isinstance(event, dict) and event.get('phase', event.get('command')) == phase, (phase, event)
    return event


def send(process, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), default='32')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / 'runtime').mkdir(mode=0o700)
(qa / 'tmp').mkdir()
runtime = args.runtime.resolve()
here = Path(__file__).resolve().parent
sources = (Path(__file__).resolve(), here / 'paint-resume.c', here / 'paint-resume-wm.c')
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'paint-resume.c'),
                    '-o', str(qa / 'fixture.exe'), '-luser32', '-lgdi32'], stdout=log, stderr=log, check=True)
    subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'paint-resume-wm.c'),
                    '-o', str(qa / 'wm'), '-lX11', '-lXext'], stdout=log, stderr=log, check=True)
env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY'):
    env.pop(key, None)
env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
           XDG_RUNTIME_DIR=str(qa / 'runtime'), XMODIFIERS='@im=none', WINEDEBUG='-all,+x11drv',
           TMPDIR=str(qa / 'tmp'), WECOM_PAINT_RESUME_FIXTURE='1', WINE_X11_OWNED_FRAME='1',
           WINE_X11_FRAME_ATTACHED_CLASSES='PaintResumeFixture',
           WINE_X11_FRAME_DECORATION_CLASSES='PaintResumeFixture',
           WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
report = {'bits': args.bits, 'host_desktop_used': False, 'account_used': False, 'passed': False,
          'checks': {}, 'events': [], 'snapshots': {},
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')},
          'test_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}}
maximum_rect = [0, 0, 1600, 960]
request_keys = ('max_requests', 'state_requests', 'config_requests')
callback_keys = ('callbacks', 'max_commands', 'restore_commands')
read_fd, write_fd = os.pipe()
with (qa / 'xvfb.log').open('w') as log:
    xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '1600x1000x24',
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
    with (qa / 'wine.log').open('w') as log:
        app = subprocess.Popen([str(runtime / 'bin/wine'), str(qa / 'fixture.exe')], env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
    replies = reader(app)

    def host(command):
        send(wm, command)
        event = receive(wm_replies, command)
        report['events'].append({'host': event})
        return event

    def request(command):
        send(app, command)
        event = receive(replies, command)
        report['events'].append({'application': event})
        return event

    def check(name, condition):
        report['checks'][name] = bool(condition)
        return condition

    def require(name, condition):
        assert check(name, condition), name

    def snapshot(name, application, native):
        report['snapshots'][name] = {'application': application, 'native': native}

    def wait_for(condition, application, native):
        deadline = time.monotonic() + 5
        while not condition(application, native) and time.monotonic() < deadline:
            application = request('dispatch')
            native = host('stats')
        return application, native

    def maximum_ready(application, native):
        return (application['maximized'] and native['maximized'] and
                application['rect'] == native['rect'] == maximum_rect and application['client'] == maximum_rect)

    ready = receive(replies, 'ready')
    report['events'].append({'application': ready})
    normal = host('target ' + str(ready['native']))
    snapshot('ready', ready, normal)
    # QueryCounter validates the extended counter. Until the first resize its value can be zero.
    require('shared_frame_ready', ready['native'] == ready['decoration_native'] and
            ready['rect'] == normal['rect'] == [200, 180, 520, 420] and
            ready['client'] == [0, 0, 320, 240] and
            not normal['frame_counter'] & 1 and not ready['maximized'] and not normal['maximized'])

    def maximize_before_paint(application, native, pending_map):
        maximum = request('maximize')
        if pending_map:
            require('map_after_maximize', not native['mapped'] and host('release-map')['mapped'])
        unpainted = request('dispatch')
        before_paint = host('stats')
        prefix = '' if pending_map else 'mapped_'
        snapshot(prefix + 'maximum_waiting_for_paint', unpainted, before_paint)
        require(prefix + 'maximum_waits_for_paint', maximum['rect'] == unpainted['rect'] == maximum_rect and
                unpainted['maximized'] and before_paint['rect'] == native['rect'] and
                before_paint['frame_counter'] & 1 and unpainted['paints'] == application['paints'] and
                [before_paint[key] for key in request_keys] in ([0, 0, 0], [1, 1, 0]))
        require(prefix + 'opacity_before_paint', before_paint['mapped'] and
                before_paint['opacity'] == (0 if pending_map else 0xffffffff))
        return unpainted

    unpainted = maximize_before_paint(ready, normal, pending_map=True)
    painted = request('paint')
    accepted, property_ack = wait_for(
        lambda application, native: native['maximized'] and native['max_geometry_pending'] and
                                    native['opacity'] == 0xffffffff and not native['frame_counter'] & 1,
        request('dispatch'), host('stats'))
    snapshot('property_before_geometry', accepted, property_ack)
    require('visible_after_paint', property_ack['opacity'] == 0xffffffff)
    # The property alone is not a request to resize back to the last normal allocation.
    require('property_ack_preserves_maximum', accepted['rect'] == accepted['client'] == maximum_rect and
            accepted['maximized'] and accepted['paints'] == painted['paints'] and
            all(accepted[key] == unpainted[key] for key in callback_keys) and
            property_ack['rect'] == normal['rect'] and property_ack['maximized'] and
            property_ack['max_geometry_pending'] and not property_ack['frame_counter'] & 1 and
            [property_ack[key] for key in request_keys] == [1, 1, 0])

    # Give the application a real second paint, independent of the stale host geometry.
    host('intermediate-geometry')
    pending, intermediate = wait_for(
        lambda application, native: application['rect'] == native['rect'] == [0, 0, 1592, 952],
        request('dispatch'), host('stats'))
    snapshot('intermediate_geometry', pending, intermediate)
    require('application_layout_pending', pending['rect'] == pending['client'] == [0, 0, 1592, 952] and
            pending['maximized'] and pending['paints'] == accepted['paints'])
    host('max-geometry')
    latest, geometry_ack = wait_for(lambda application, native: native['geometry_ping_ack'] and
                                    maximum_ready(application, native), request('dispatch'), host('stats'))
    snapshot('geometry_before_paint', latest, geometry_ack)
    # The WM and Win32 may agree on size before drawing finishes. Only frame
    # presentation waits for paint. Accept the new bounds without an extra resize.
    require('host_geometry_received_while_paint_pending', maximum_ready(latest, geometry_ack) and
            not geometry_ack['max_geometry_pending'] and geometry_ack['geometry_ping_ack'] and
            geometry_ack['frame_counter'] & 1 and latest['paints'] == pending['paints'] and
            latest['callbacks'] == pending['callbacks'] + 1 and
            latest['max_commands'] == pending['max_commands'] and
            latest['restore_commands'] == pending['restore_commands'])

    request('paint')
    settled, settled_native = wait_for(lambda application, native: not native['frame_counter'] & 1,
                                      request('dispatch'), host('stats'))
    snapshot('maximum_paint_complete', settled, settled_native)
    check('frame_sync_completed', not settled_native['frame_counter'] & 1 and
          settled_native['frame_counter'] > geometry_ack['frame_counter'])
    check('maximum_geometry_consistent', maximum_ready(settled, settled_native))
    quiet = []
    for _ in range(3):
        application, native = request('dispatch'), host('stats')
        quiet.append((application, native))
    check('maximum_stable', all(maximum_ready(application, native) for application, native in quiet))
    check('no_extra_native_request', all(native[key] == geometry_ack[key]
          for native in (settled_native, *(native for application, native in quiet))
          for key in request_keys))
    check('maximum_callbacks_stable', all(application[key] == settled[key]
          for application, native in quiet for key in callback_keys))
    check('native_identity_preserved', all(event['application']['native'] == ready['native'] and
          event['application']['decoration_native'] == ready['native']
          for event in report['events'] if 'application' in event))

    def restored(application, native):
        return (not application['maximized'] and not native['maximized'] and
                application['rect'] == ready['rect'] and application['client'] == ready['client'] and
                native['rect'] == normal['rect'] and not native['frame_counter'] & 1)

    request('finish')
    restored_app, restored_native = request('paint-dispatch'), host('stats')
    restored_app, restored_native = wait_for(restored, restored_app, restored_native)
    snapshot('normal_restore', restored_app, restored_native)
    check('normal_restore', restored(restored_app, restored_native))
    quiet_restore = [(request('dispatch'), host('stats')) for _ in range(3)]
    check('restore_stable', all(restored(application, native) and
          all(application[key] == restored_app[key] for key in callback_keys) and
          all(native[key] == restored_native[key] for key in request_keys)
          for application, native in quiet_restore))
    # The same resize after the first presentation must leave the old image visible.
    maximize_before_paint(restored_app, host('target ' + str(ready['native'])), pending_map=False)
    request('paint-dispatch')
    send(app, 'quit')
    report['exit_code'] = app.wait(timeout=5)
    report['passed'] = report['exit_code'] == 0 and all(report['checks'].values())
except Exception as error:
    report['error'] = str(error) or type(error).__name__
finally:
    for process in (app, wm):
        if process and process.poll() is None:
            send(process, 'quit')
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    subprocess.run([env['WINESERVER'], '-k'], env=env, check=True)
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
    xserver.terminate()
    xserver.wait(timeout=5)
    os.close(read_fd)
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(qa / 'result.json')
print(json.dumps({'bits': args.bits, 'passed': report['passed'], 'checks': report['checks'],
                  **({'error': report['error']} if 'error' in report else {})}))
raise SystemExit(0 if report['passed'] else 1)
