#!/usr/bin/env python3
"""Check FlashWindowEx attention targets with a private Xvfb, Openbox and empty Wine prefix."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from fixture_maps import window_runtime


def reader(process, transcript):
    replies = queue.Queue()

    def run():
        with transcript.open('w') as log:
            for line in process.stdout:
                log.write(line)
                log.flush()
                try:
                    replies.put(json.loads(line))
                except ValueError as error:
                    replies.put(error)
        replies.put(None)

    threading.Thread(target=run, daemon=True).start()
    return replies


def receive(replies, phase):
    result = replies.get(timeout=10)
    assert isinstance(result, dict) and result['phase'] == phase, (phase, result)
    return result


def request(process, replies, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()
    return receive(replies, command)


def stop(process):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def marked_processes(scratch):
    marker = os.fsencode('XDG_RUNTIME_DIR=' + str(scratch / 'runtime'))
    found = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if marker in (entry / 'environ').read_bytes().split(b'\0'):
                found.append(int(entry.name))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return found


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--bits', choices=('32', '64'), required=True)
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
here = Path(__file__).resolve().parent
compiler = ('i686' if args.bits == '32' else 'x86_64') + '-w64-mingw32-gcc'
sources = [Path(__file__), here / 'flash-attention.c', here / 'flash-attention-observer.c']
report = dict(bits=args.bits, runtime=str(runtime), host_desktop_used=False, account_data_used=False,
              cases={}, passed=False, runtime_sha256={}, test_sha256={})
for name in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][name] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
report['test_sha256'] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
report['flash_info'] = dict(start=['FLASHW_TRAY', 'FLASHW_ALL | FLASHW_TIMERNOFG'], uCount=1,
                            dwTimeout=60000, stop='FLASHW_STOP', caption_only='FLASHW_CAPTION')
processes, logs = [], []
env = None
wine_started = False
scratch = Path(tempfile.mkdtemp(prefix='wecom-flash-'))


def launch(command, name, env, pipe=False):
    log = (qa / (name + '.log')).open('w')
    logs.append(log)
    process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
                               stdout=subprocess.PIPE if pipe else log, stderr=log,
                               text=pipe, bufsize=1, start_new_session=True)
    processes.append(process)
    return process


try:
    for dependency in (compiler, 'cc', 'Xvfb', 'openbox', 'xprop'):
        assert shutil.which(dependency), 'Missing test dependency: ' + dependency
    with (qa / 'build.log').open('w') as log:
        subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'flash-attention.c'),
                        '-o', str(qa / 'fixture.exe'), '-luser32'], stdout=log, stderr=log, check=True)
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'flash-attention-observer.c'),
                        '-o', str(qa / 'observer'), '-lX11'], stdout=log, stderr=log, check=True)
    for name in ('runtime', 'config', 'data', 'cache', 'tmp'):
        (scratch / name).mkdir()
    (scratch / 'runtime').chmod(0o700)
    env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
    for key in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(key, None)
    env.update(WINEPREFIX=str(scratch / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
               XDG_RUNTIME_DIR=str(scratch / 'runtime'), XDG_CONFIG_HOME=str(scratch / 'config'),
               XDG_DATA_HOME=str(scratch / 'data'), XDG_CACHE_HOME=str(scratch / 'cache'),
               TMPDIR=str(scratch / 'tmp'), XMODIFIERS='@im=none', WINEDEBUG='-all',
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(scratch / 'no-system-bus'),
               WECOM_FLASH_ATTENTION_FIXTURE='1', WINE_X11_FIXED_TRANSIENT_ARGB='1',
               WINE_X11_FIXED_TRANSIENT_UTILITY='1', LIBGL_ALWAYS_SOFTWARE='1', LP_NUM_THREADS='2',
               WINE_X11_FRAME_ATTACHED_CLASSES='FlashAttentionAttachment',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    report['wine_version'] = subprocess.check_output([str(runtime / 'bin/wine'), '--version'], env=env,
                                                    text=True, timeout=5).strip()
    report['wm_version'] = subprocess.check_output(['openbox', '--version'], env=env, text=True, timeout=5).strip()
    read_fd, write_fd = os.pipe()
    with (qa / 'xvfb.log').open('w') as log:
        xserver = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '1600x1000x24',
                                   '-nolisten', 'tcp', '-noreset', '-ac'], env=env, pass_fds=(write_fd,),
                                  stdout=log, stderr=log, start_new_session=True)
    processes.append(xserver)
    os.close(write_fd)
    try:
        assert select.select([read_fd], [], [], 10)[0], 'Private Xvfb did not start'
        number = os.read(read_fd, 40).decode().strip()
        assert number.isdigit(), number
    finally:
        os.close(read_fd)
    env['DISPLAY'] = ':' + number
    report['display'] = env['DISPLAY']
    wm = launch(['openbox', '--sm-disable'], 'openbox', env)
    deadline = time.monotonic() + 10
    while True:
        status = subprocess.run(['xprop', '-root', '_NET_SUPPORTING_WM_CHECK'], env=env,
                                capture_output=True, text=True, timeout=2)
        if 'window id #' in status.stdout:
            report['wm_check'] = status.stdout.strip()
            break
        assert wm.poll() is None and time.monotonic() < deadline, 'Openbox did not start'
        time.sleep(.02)
    with (qa / 'wineboot.log').open('w') as log:
        wine_started = True
        subprocess.run([str(runtime / 'bin/wine'), 'wineboot.exe', '-u'], env=env,
                       stdout=log, stderr=log, timeout=55, check=True)
    observer = launch([str(qa / 'observer')], 'observer', env, pipe=True)
    native_replies = reader(observer, qa / 'observer.jsonl')
    receive(native_replies, 'ready')

    def native(command='state'):
        return request(observer, native_replies, command)

    def wait_native(case, label, predicate):
        deadline = time.monotonic() + 5
        while True:
            assert wm.poll() is None, 'Openbox stopped; see openbox.log'
            state = native()
            case['samples'][label] = state
            assert not state['x_errors'], state
            if predicate(state):
                return state
            assert time.monotonic() < deadline, (label, state)
            time.sleep(.01)

    def wait_focus(case, label, active, focus):
        return wait_native(case, label, lambda s: s['active'] == active and s['focus'] == focus and
                           s['barrier_seen'] == s['barrier_requested'])

    cases = (('shared-frame', '1', 'owner'), ('ordinary', '0', 'owner'),
             ('shared-attached', '1', 'attached'), ('queued-activation', '1', 'attached'))
    for label, owned, target in cases:
        case = report['cases'][label] = dict(owned_frame=owned, target=target, samples={}, api=[], passed=False)
        app = None
        try:
            app = launch([str(runtime / 'bin/wine'), str(qa / 'fixture.exe'), target], label,
                         dict(env, WINE_X11_OWNED_FRAME=owned), pipe=True)
            replies = reader(app, qa / (label + '.jsonl'))
            ready = case['ready'] = receive(replies, 'ready')
            case['runtime_maps'] = window_runtime(ready['frame'], env, runtime)
            native(f"target {ready['whole']} {ready['frame']}")
            wait_native(case, 'mapped', lambda state: state['anchor_managed'] and state['frame_managed'])
            anchor = native('focus')['anchor']
            focused = wait_focus(case, 'focused', anchor, anchor)
            assert ready['whole'] and ready['frame'] and not focused['frame_attention'], focused
            assert (ready['whole'] != ready['frame']) == (owned == '1'), ready
            assert bool(focused['whole_managed']) == (owned == '0'), focused
            if owned == '1':
                assert focused['whole_chain'][1] == ready['frame'], focused
            if target == 'attached':
                assert ready['frame'] == ready['owner_frame'] and ready['hwnd'] != ready['owner_hwnd'], ready

            def assert_background(state):
                assert state['active'] == state['anchor'] and state['focus'] == state['anchor'], state

            def barrier(label, command='barrier'):
                started = native(command)
                state = wait_native(case, label, lambda sample: sample['barrier_seen'] == started['barrier_requested'])
                assert_background(state)
                return state

            def control(role, operation, mask, expected):
                name = '-'.join(('native', role, operation, mask))
                state = barrier(name, f'request {role} {operation} {mask}')
                if expected is not None:
                    assert bool(state['frame_attention']) == expected, (name, state)
                return state

            # Openbox updates the anchor's visible name after processing preceding root ClientMessages.
            # This also bounds negative controls without treating a fixed sleep as a WM acknowledgement.
            control('frame', 'add', 'both', True)
            control('frame', 'remove', 'both', False)
            control('whole', 'add', 'both', owned == '0')
            control('frame', 'remove', 'both', False)
            notify = control('frame', 'add', 'notify', None)
            case['notify_only_frame_attention'] = bool(notify['frame_attention'])
            control('frame', 'remove', 'both', False)
            before = native()
            request(app, replies, 'caption')
            caption = barrier('caption-only')
            assert not caption['frame_urgent'] and not caption['frame_attention'], caption
            assert caption['messages'] == before['messages'], caption
            for cycle, start in enumerate(('flash', 'all')):
                for command, action in ((start, 1), ('stop', 0)):
                    name = f'api-{cycle}-{command}'
                    before = native()
                    assert_background(before)
                    application = request(app, replies, command)
                    assert application['foreground'] not in (ready['hwnd'], ready['owner_hwnd']), application
                    wait_native(case, name + '-message', lambda sample: any(
                        message['action'] == action for message in sample['messages'][len(before['messages']):]))
                    state = barrier(name + '-processed')
                    messages = state['messages'][len(before['messages']):]
                    case['api'].append(dict(cycle=cycle, command=command, application=application, messages=messages))
                    assert messages and all(message['target'] == ready['frame'] for message in messages), messages
                    assert any(message['action'] == action for message in messages), messages
                    assert bool(state['frame_attention']) == bool(action), (name, state)
                    assert bool(state['frame_urgent']) == bool(action), (name, state)
                    if owned == '1':
                        assert not state['whole_urgent'], state
            request(app, replies, 'all')
            assert barrier('urgent-before-focus')['frame_urgent']
            if label == 'queued-activation':
                # The app is waiting on stdin. Let Openbox publish the active frame before
                # SetForegroundWindow requests it again and the app pumps the older PropertyNotify.
                native(f"focus-owner {ready['owner_whole']}")
                queued = wait_focus(case, 'queued', ready['frame'], ready['owner_whole'])
                assert queued['frame_urgent'], queued
                foreground = request(app, replies, 'foreground')
                assert foreground['foreground'] == ready['owner_hwnd'], foreground
            else:
                native('activate')
            deadline = time.monotonic() + 5
            while True:
                request(app, replies, 'dispatch')
                state = case['samples']['reactivated'] = native()
                if state['active'] == ready['frame'] and not state['frame_urgent']:
                    break
                assert time.monotonic() < deadline, state
            # Openbox paints urgency on a 600 ms timer. Check a complete animation interval
            # after activation while the managed window is still alive.
            until = time.monotonic() + .7
            while time.monotonic() < until:
                request(app, replies, 'dispatch')
                state = case['samples']['focused-stable'] = native()
                assert state['active'] == ready['frame'] and not state['frame_urgent'], state
                assert not state['frame_attention'], state
        except Exception as error:
            case['error'] = repr(error)
        finally:
            if app is not None:
                if app.poll() is None:
                    app.stdin.write('quit\n')
                    app.stdin.flush()
                    try:
                        app.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        stop(app)
                case['exit_code'] = app.returncode
                case['passed'] = 'error' not in case and case['exit_code'] == 0
    report['passed'] = len(report['cases']) == len(cases) and all(case['passed'] for case in report['cases'].values())
except Exception as error:
    report['error'] = repr(error)
finally:
    if env is not None and wine_started:
        try:
            subprocess.run([env['WINESERVER'], '-k'], env=env, capture_output=True, timeout=10, check=True)
            subprocess.run([env['WINESERVER'], '-w'], env=env, capture_output=True, timeout=10, check=True)
        except (subprocess.SubprocessError, OSError) as error:
            report['cleanup_error'] = repr(error)
            report['passed'] = False
    for process in reversed(processes):
        stop(process)
    remaining = marked_processes(scratch)
    for pid in remaining:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    report['cleanup'] = dict(direct_processes_stopped=all(process.poll() is not None for process in processes),
                             remaining_marked_processes=marked_processes(scratch), scratch_removed=False)
    for log in logs:
        log.close()
    shutil.rmtree(scratch)
    report['cleanup']['scratch_removed'] = not scratch.exists()
    report['passed'] &= not report['cleanup']['remaining_marked_processes']
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(dict(passed=report['passed'], cases={name: case['passed'] for name, case in report['cases'].items()},
                      result=str(qa / 'result.json'))))
raise SystemExit(0 if report['passed'] else 1)
