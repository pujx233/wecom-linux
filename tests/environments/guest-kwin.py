#!/usr/bin/env python3
"""Run an isolated KWin 6 virtual two-output session inside the disposable VM."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

assert Path('/etc/wecom-repro-profile').read_text().strip() == 'plasma6', 'Use the Plasma VM'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('action', choices=['start', 'exec', 'stop', '_serve'])
parser.add_argument('--root', type=Path, default=Path.home() / 'qa/kwin-mixed')
parser.add_argument('command', nargs=argparse.REMAINDER)
args = parser.parse_args()
qa = args.root.resolve()


def session():
    return json.loads((qa / 'session.json').read_text())


def owned_pid():
    try:
        pid = int((qa / 'session.pid').read_text())
        marker = b'XDG_RUNTIME_DIR=' + os.fsencode(qa / 'runtime')
        if marker in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
            return pid
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


if args.action == 'start':
    qa.mkdir(parents=True, exist_ok=True)
    assert owned_pid() is None, 'Stop the existing owned session first'
    (qa / 'session.json').unlink(missing_ok=True)
    (qa / '.wecom-frame-qa').touch()
    for name in ('runtime', 'config', 'data', 'cache'):
        (qa / name).mkdir(exist_ok=True)
    (qa / 'runtime').chmod(0o700)
    env = os.environ.copy()
    for name in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(name, None)
    env.update(XDG_RUNTIME_DIR=str(qa / 'runtime'), XDG_CONFIG_HOME=str(qa / 'config'),
               XDG_DATA_HOME=str(qa / 'data'), XDG_CACHE_HOME=str(qa / 'cache'),
               XDG_SESSION_TYPE='wayland', XDG_CURRENT_DESKTOP='KDE', WAYLAND_DISPLAY='wecom-qa',
               LP_NUM_THREADS='2', KWIN_SCREENSHOT_NO_PERMISSION_CHECKS='1',
               QT_QPA_PLATFORM='offscreen')
    ready = qa / 'ready.py'
    ready.write_text('#!/usr/bin/python3\nimport json, os, signal\n'
                     'from pathlib import Path\n'
                     'env = dict(os.environ, QT_QPA_PLATFORM="wayland")\n'
                     'env.pop("LIBGL_ALWAYS_SOFTWARE", None)\n'
                     f'Path({str(qa / "session.json")!r}).write_text(json.dumps(env, indent=2) + "\\n")\n'
                     'signal.pause()\n')
    ready.chmod(0o700)
    with (qa / 'kwin.log').open('ab') as log:
        child = subprocess.Popen(['dbus-run-session', '--', sys.executable, __file__, '--root', str(qa), '_serve'],
                                 env=env, stdout=log, stderr=log, start_new_session=True)
    (qa / 'session.pid').write_text(str(child.pid) + '\n')
    deadline = time.monotonic() + 30
    while not (qa / 'session.json').exists():
        if child.poll() is not None:
            raise RuntimeError('KWin exited: see ' + str(qa / 'kwin.log'))
        if time.monotonic() >= deadline:
            os.killpg(child.pid, signal.SIGTERM)
            raise TimeoutError('KWin did not publish its session environment')
        time.sleep(.1)
    env = session()
    output = subprocess.check_output(['kscreen-doctor', '-j'], env=env, text=True)
    outputs = json.loads(output)['outputs']
    assert len(outputs) == 2, output
    first, second = [str(item['id']) for item in outputs]
    subprocess.run(['kscreen-doctor', f'output.{first}.scale.1.3', f'output.{first}.position.0,0',
                    f'output.{second}.scale.2', f'output.{second}.position.1969,0'], env=env, check=True)
    output = subprocess.check_output(['kscreen-doctor', '-j'], env=env, text=True)
    (qa / 'outputs.json').write_text(output)
    actual = sorted(item['scale'] for item in json.loads(output)['outputs'])
    assert actual == [1.3, 2], actual
    print(qa)
elif args.action == '_serve':
    os.execvp('kwin_wayland', [
        'kwin_wayland', '--virtual', '--output-count', '2', '--width', '2560', '--height', '1440',
        '--xwayland', '--socket', 'wecom-qa', '--no-lockscreen', '--no-global-shortcuts', '--no-kactivities',
        '--exit-with-session', str(qa / 'ready.py'),
    ])
elif args.action == 'exec':
    os.execvpe(args.command[0], args.command, session())
elif args.action == 'stop':
    pid = owned_pid()
    if pid is not None:
        os.killpg(pid, signal.SIGTERM)
    (qa / 'session.json').unlink(missing_ok=True)
