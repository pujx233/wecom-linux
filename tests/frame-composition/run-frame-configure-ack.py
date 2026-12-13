#!/usr/bin/env python3
"""Keep allocated frame geometry stable when a WM sends different synthetic acknowledgements."""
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


def window_size(state):
    return [state['rect'][2] - state['rect'][0], state['rect'][3] - state['rect'][1]]


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), required=True)
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
here = Path(__file__).resolve().parent
sources = [Path(__file__), here / 'frame-configure-ack.c', here / 'frame-configure-ack-wm.c']
report = dict(bits=args.bits, runtime=str(runtime), samples=[], passed=False, runtime_sha256={},
              test_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources})
for name in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][name] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
compiler = ('i686' if args.bits == '32' else 'x86_64') + '-w64-mingw32-gcc'
scratch = Path(tempfile.mkdtemp(prefix='wecom-configure-ack-'))
processes, logs = [], []
env = None
app = wm = None
wine_started = False
try:
    for dependency in (compiler, 'cc', 'Xvfb'):
        assert shutil.which(dependency), 'Missing test dependency: ' + dependency
    with (qa / 'build.log').open('w') as log:
        subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(sources[1]),
                        '-o', str(qa / 'fixture.exe'), '-luser32'], stdout=log, stderr=log, check=True)
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(sources[2]),
                        '-o', str(qa / 'wm'), '-lX11'], stdout=log, stderr=log, check=True)
    for name in ('runtime', 'tmp', 'config', 'data', 'cache'):
        (scratch / name).mkdir()
    (scratch / 'runtime').chmod(0o700)
    env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'WECOM_', 'LD_'))}
    for key in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(key, None)
    env.update(WINEPREFIX=str(scratch / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
               XDG_RUNTIME_DIR=str(scratch / 'runtime'), XDG_CONFIG_HOME=str(scratch / 'config'),
               XDG_DATA_HOME=str(scratch / 'data'), XDG_CACHE_HOME=str(scratch / 'cache'),
               TMPDIR=str(scratch / 'tmp'), XMODIFIERS='@im=none', WINEDEBUG='-all',
               WINE_X11_OWNED_FRAME='1', WECOM_FRAME_CONFIGURE_ACK_FIXTURE='1',
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(scratch / 'no-system-bus'),
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    read_fd, write_fd = os.pipe()
    with (qa / 'xvfb.log').open('w') as log:
        server = subprocess.Popen(['Xvfb', '-displayfd', str(write_fd), '-screen', '0', '800x600x24',
                                   '-nolisten', 'tcp', '-noreset', '-ac'], env=env, pass_fds=(write_fd,),
                                  stdout=log, stderr=log)
    processes.append(server)
    os.close(write_fd)
    try:
        assert select.select([read_fd], [], [], 10)[0], 'Private Xvfb did not start'
        number = os.read(read_fd, 40).decode().strip()
        assert number.isdigit(), number
    finally:
        os.close(read_fd)
    env['DISPLAY'] = report['display'] = ':' + number
    with (qa / 'wineboot.log').open('w') as log:
        wine_started = True
        subprocess.run([str(runtime / 'bin/wine'), 'wineboot.exe', '-u'], env=env,
                       stdout=log, stderr=log, check=True, timeout=55)
    for name, command in [('wm', [str(qa / 'wm')]),
                          ('app', [str(runtime / 'bin/wine'), str(qa / 'fixture.exe')])]:
        log = (qa / (name + '.log')).open('w')
        logs.append(log)
        process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=log, text=True, bufsize=1)
        processes.append(process)
        if name == 'wm':
            wm = process
            wm_replies = reader(wm, qa / 'wm.jsonl')
            receive(wm_replies, 'ready')
        else:
            app = process
            app_replies = reader(app, qa / 'app.jsonl')
    ready = report['ready'] = receive(app_replies, 'ready')
    assert ready['frame'] and ready['body'] and ready['frame'] != ready['body'], ready
    assert window_size(ready) == ready['client'] == [1, 1] and not ready['dpi_changes'], ready
    request(wm, wm_replies, f"target {ready['frame']} {ready['body']}")
    previous = None
    deadline = time.monotonic() + 5
    while True:
        state = request(wm, wm_replies, 'stats')
        assert state['frame_size'] == state['body_size'] == [1, 1], state
        if state['mapped'] and previous and previous['requests'] == state['requests']:
            break
        assert time.monotonic() < deadline, state
        previous = state
        time.sleep(.05)
    report['before'] = state
    start = time.monotonic()
    request(wm, wm_replies, 'arm')
    for interval in range(2):
        time.sleep(1.1)
        state = request(wm, wm_replies, 'stats')
        state['elapsed'] = time.monotonic() - start
        report['samples'].append(state)
        assert state['frame_size'] == state['body_size'] == [1, 1] and state['mapped'], state
    first, second = report['samples']
    report['request_deltas'] = [first['requests'] - report['before']['requests'],
                                second['requests'] - first['requests']]
    assert sum(report['request_deltas']) <= 2 and report['request_deltas'][1] == 0, report['request_deltas']
    assert second['fake_acks'] >= 1, second
    report['after_synthetic'] = request(app, app_replies, 'state')
    assert window_size(report['after_synthetic']) == report['after_synthetic']['client'] == [1, 1]
    assert report['after_synthetic']['dpi'] == ready['dpi'] and not report['after_synthetic']['dpi_changes']
    request(wm, wm_replies, 'disarm')
    request(wm, wm_replies, 'release')
    request(app, app_replies, 'resize')
    deadline = time.monotonic() + 5
    while True:
        native = report['resized_native'] = request(wm, wm_replies, 'stats')
        win32 = report['resized_win32'] = request(app, app_replies, 'state')
        if native['frame_size'] == native['body_size'] == win32['client'] == window_size(win32) == [19, 13]:
            break
        assert time.monotonic() < deadline, (native, win32)
        time.sleep(.01)
    assert native['mapped'] and win32['dpi'] == ready['dpi'] and not win32['dpi_changes'], (native, win32)
    app.stdin.write('quit\n')
    app.stdin.flush()
    assert app.wait(timeout=5) == 0
    report['passed'] = True
except Exception as error:
    report['error'] = repr(error)
finally:
    if wm is not None and wm.poll() is None:
        try:
            request(wm, wm_replies, 'disarm')
        except (OSError, AssertionError, queue.Empty):
            pass
    if env is not None and wine_started:
        try:
            subprocess.run([env['WINESERVER'], '-k'], env=env, capture_output=True, timeout=10, check=True)
            subprocess.run([env['WINESERVER'], '-w'], env=env, capture_output=True, timeout=10, check=True)
        except (subprocess.SubprocessError, OSError) as error:
            report['cleanup_error'] = repr(error)
            report['passed'] = False
    for process in reversed(processes):
        stop(process)
    for pid in marked_processes(scratch):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    report['cleanup'] = dict(processes_stopped=all(process.poll() is not None for process in processes),
                             remaining_processes=marked_processes(scratch))
    for log in logs:
        log.close()
    shutil.rmtree(scratch)
    report['cleanup']['scratch_removed'] = not scratch.exists()
    report['passed'] &= not report['cleanup']['remaining_processes']
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(dict(passed=report['passed'], request_deltas=report.get('request_deltas'),
                      error=report.get('error'), result=str(qa / 'result.json'))))
raise SystemExit(0 if report['passed'] else 1)
