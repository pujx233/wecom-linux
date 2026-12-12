#!/usr/bin/env python3
"""Preserve an attached layer request across a nested system-aware desktop-DPI refresh."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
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
    result = replies.get(timeout=12)
    assert isinstance(result, dict) and result['phase'] == phase, (phase, result)
    return result


def send(process, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()


def request(process, replies, command):
    send(process, command)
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


def raw_geometry(rect):
    return dict(position=[value // 2 for value in rect[:2]],
                size=[(rect[2] - rect[0]) // 2, (rect[3] - rect[1]) // 2])


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), required=True)
parser.add_argument('--trace', action='store_true')
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
here = Path(__file__).resolve().parent
sources = [Path(__file__), here / 'attached-dpi-anchor.c']
report = dict(bits=args.bits, runtime=str(runtime), stages={}, passed=False, runtime_sha256={},
              test_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources})
for name in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][name] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
compiler = ('i686' if args.bits == '32' else 'x86_64') + '-w64-mingw32-gcc'
scratch = Path(tempfile.mkdtemp(prefix='wecom-attached-dpi-'))
processes, logs = [], []
env = None
app = None
wine_started = callback_waiting = False


def launch(command, name, pipe=False):
    log = (qa / (name + '.log')).open('w')
    logs.append(log)
    process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
                               stdout=subprocess.PIPE if pipe else log, stderr=log,
                               text=pipe, bufsize=1, start_new_session=True)
    processes.append(process)
    return process


def geometry(xid):
    text = subprocess.check_output(['xwininfo', '-id', str(xid), '-all'], env=env, text=True, timeout=3)
    values = [int(re.search(pattern, text)[1]) for pattern in
              (r'Absolute upper-left X:\s+(-?\d+)', r'Absolute upper-left Y:\s+(-?\d+)',
               r'Relative upper-left X:\s+(-?\d+)', r'Relative upper-left Y:\s+(-?\d+)',
               r'Width:\s+(\d+)', r'Height:\s+(\d+)')]
    return dict(position=values[:2], relative=values[2:4], size=values[4:],
                parent=int(re.search(r'Parent window id: (0x[0-9a-f]+)', text)[1], 16),
                mapped='Map State: IsViewable' in text)


def native(row):
    result = {name: geometry(row[name]) for name in ('frame', 'body', 'shadow')}
    text = subprocess.check_output(['xprop', '-id', str(row['frame']), '_GTK_FRAME_EXTENTS'],
                                   env=env, text=True, timeout=3)
    result['gtk_extents'] = [int(value) for value in re.findall(r'\d+', text.split('=', 1)[1])] if '=' in text else []
    return result


def record(phase, win32):
    value = dict(win32=win32, native=native(win32))
    report['stages'][phase] = value
    return value


def fixture_driver(row):
    text = subprocess.check_output(['xprop', '-id', str(row['frame']), '_NET_WM_PID'],
                                   env=env, text=True, timeout=3)
    pid = int(re.search(r'=\s*(\d+)', text)[1])
    marker = os.fsencode('WINEPREFIX=' + env['WINEPREFIX'])
    processes = []
    report['fixture_driver'] = dict(wm_pid=pid, prefix=env['WINEPREFIX'], processes=processes)
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if marker not in (entry / 'environ').read_bytes().split(b'\0'):
                continue
            command = (entry / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace').strip()
            if int(entry.name) != pid and 'fixture.exe' not in command.lower():
                continue
            lines = (entry / 'maps').read_text().splitlines()
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        mappings = [line for line in lines if 'winex11' in line]
        files = {}
        for line in mappings:
            path = line.split(None, 5)[5].removesuffix(' (deleted)')
            if Path(path).is_file():
                files[path] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        processes.append(dict(pid=int(entry.name), command=command, driver_maps=mappings, driver_sha256=files))
    gui = next((process for process in processes if process['pid'] == pid), None)
    assert gui is not None and 'fixture.exe' in gui['command'].lower(), report['fixture_driver']
    assert report['runtime_sha256']['winex11.so'] in gui['driver_sha256'].values(), report['fixture_driver']


try:
    for dependency in (compiler, 'Xvfb', 'openbox', 'xprop', 'xwininfo'):
        assert shutil.which(dependency), 'Missing test dependency: ' + dependency
    with (qa / 'build.log').open('w') as log:
        subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(sources[1]),
                        '-o', str(qa / 'fixture.exe'), '-lshcore', '-lgdi32', '-luser32'],
                       stdout=log, stderr=log, check=True)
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
               WINE_X11_OWNED_FRAME='1', WECOM_ATTACHED_DPI_ANCHOR_FIXTURE='1',
               WINE_X11_FRAME_ATTACHED_CLASSES='AttachedDpiAnchorShadow',
               WINE_X11_FRAME_DECORATION_CLASSES='AttachedDpiAnchorShadow',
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
    wm = launch(['openbox', '--sm-disable'], 'openbox')
    deadline = time.monotonic() + 10
    while True:
        text = subprocess.check_output(['xprop', '-root', '_NET_SUPPORTING_WM_CHECK'], env=env, text=True)
        if 'window id #' in text:
            break
        assert wm.poll() is None and time.monotonic() < deadline, 'Openbox did not start'
        time.sleep(.02)
    subprocess.run(['xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
                    'Xft.dpi:\t192\n'], env=env, check=True, timeout=5)
    with (qa / 'wineboot.log').open('w') as log:
        wine_started = True
        for command in ([str(runtime / 'bin/wine'), 'wineboot.exe', '-u'],
                        [str(runtime / 'bin/wine'), 'reg', 'add', r'HKCU\Control Panel\Desktop',
                         '/v', 'LogPixels', '/t', 'REG_DWORD', '/d', '192', '/f'],
                        [str(runtime / 'bin/wine'), 'reg', 'add', r'HKCU\Software\Wine\X11 Driver',
                         '/v', 'TrackDesktopDpi', '/t', 'REG_DWORD', '/d', '1', '/f'],
                        [env['WINESERVER'], '-k'], [env['WINESERVER'], '-w']):
            subprocess.run(command, env=env, stdout=log, stderr=log, check=True, timeout=55)
    app_env = env.copy()
    env['WINEDEBUG'] = '-all,+x11drv,+win' if args.trace else '-all'
    app = launch([str(runtime / 'bin/wine'), str(qa / 'fixture.exe')], 'app', pipe=True)
    env = app_env
    replies = reader(app, qa / 'app.jsonl')
    ready = receive(replies, 'ready')
    assert ready['frame'] and ready['body'] and ready['shadow'], ready
    assert ready['frame'] == ready['shadow_frame'] and ready['frame'] != ready['body'], ready
    maps = Path(f'/proc/{app.pid}/maps').read_text().splitlines()
    report['runtime_maps'] = sorted({line.split(None, 5)[5] for line in maps if
                                    '/lib/wine/' in line and ('winex11' in line or 'win32u' in line)})
    expected = runtime / 'lib/wine/x86_64-unix/win32u.so'
    assert any(Path(path).samefile(expected) for path in report['runtime_maps']), report['runtime_maps']
    deadline = time.monotonic() + 5
    while True:
        initial = record('initial', request(app, replies, 'state'))
        row, n = initial['win32'], initial['native']
        if (row['monitor_dpi'] == row['window_dpi'] == row['shadow_dpi'] == 192 and row['system_aware'] and
            n['body']['position'] == [200, 200] and n['body']['size'] == [320, 240] and
            n['shadow']['position'] == [164, 164] and n['shadow']['size'] == [392, 312] and
            all(n[name]['mapped'] for name in ('frame', 'body', 'shadow'))):
            break
        assert time.monotonic() < deadline, initial
        time.sleep(.02)
    subprocess.run(['xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
                    'Xft.dpi:\t96\n'], env=env, check=True, timeout=5)
    send(app, 'refresh-owner')
    pending = record('pending', receive(replies, 'pending'))
    callback_waiting = True
    p = pending['win32']
    assert p['callback_depth'] == 1 and not p['owner_returned'] and p['monitor_dpi'] == 96, p
    assert p['window_dpi'] == p['shadow_dpi'] == 192 and p['system_aware'], p
    assert p['shadow_rect'] == p['target'] and p['target'] != initial['win32']['shadow_rect'], p
    target = report['pending_target_raw'] = raw_geometry(p['target'])
    old = initial['native']['shadow']
    assert pending['native']['shadow'] == old, pending
    assert old['position'] != target['position'], (old, target)
    report['pending_new_win32_old_native_confirmed'] = True
    fixture_driver(p)
    send(app, 'child-dpi')
    nested = record('child-dpi', receive(replies, 'child-dpi'))
    child = nested['win32']
    assert child['callback_depth'] == 1 and not child['owner_returned'] and child['child_refreshed'], child
    assert nested['native']['shadow'] == old, nested
    report['target_reverted'] = child['shadow_rect'] != p['target']
    assert child['shadow_rect'] == p['target'], (p['target'], child)
    send(app, 'commit')
    callback_waiting = False
    committed = record('committed', receive(replies, 'committed'))
    deadline = time.monotonic() + 5
    while True:
        settled = record('settled', request(app, replies, 'state'))
        row, n = settled['win32'], settled['native']
        body = raw_geometry(row['owner_rect'])
        if (n['shadow']['position'] == n['frame']['position'] == target['position'] and
            n['shadow']['size'] == n['frame']['size'] == target['size'] and
            n['body']['position'] == body['position'] and n['body']['size'] == body['size'] and
            n['body']['relative'] == [18, 18] and n['shadow']['relative'] == [0, 0] and
            n['gtk_extents'] == [18, 18, 18, 18]):
            break
        assert time.monotonic() < deadline, settled
        time.sleep(.02)
    assert row['owner_returned'] and not row['callback_depth'] and row['shadow_rect'] == p['target'], row
    assert n['body']['size'] == [160, 120] and n['shadow']['size'] == [196, 156], n
    assert n['body']['parent'] == n['shadow']['parent'] == row['frame'], n
    assert all(n[name]['mapped'] for name in ('frame', 'body', 'shadow')), n
    send(app, 'quit')
    assert app.wait(timeout=5) == 0
    report['passed'] = True
except Exception as error:
    report['error'] = repr(error)
finally:
    if app is not None and app.poll() is None:
        try:
            if callback_waiting:
                send(app, 'commit')
                receive(replies, 'committed')
            send(app, 'quit')
            app.wait(timeout=5)
        except (OSError, AssertionError, queue.Empty, subprocess.TimeoutExpired):
            stop(app)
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
print(json.dumps(dict(passed=report['passed'], pending_confirmed=report.get('pending_new_win32_old_native_confirmed'),
                      target_reverted=report.get('target_reverted'), error=report.get('error'),
                      result=str(qa / 'result.json'))))
raise SystemExit(0 if report['passed'] else 1)
