#!/usr/bin/env python3
"""Verify that the XIM helper outlives a replaced Wine executable and stops boundedly."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from gi.repository import Gio, GLib


def test_handoff(script):
    # The launcher can exit while another Wine process still owns this XIM name.
    with tempfile.TemporaryDirectory(prefix='wecom-xim-test-') as directory:
        loader = Path(directory) / 'wine'
        shutil.copy('/bin/sh', loader)
        server = loader.with_name('wineserver')
        server.write_text('#!/bin/sh\ntest "$1" = -w || exit 1\necho waiting\n'
                          'exec flock "$XDG_RUNTIME_DIR/session" true\n')
        server.chmod(0o755)
        env = dict(os.environ, XDG_RUNTIME_DIR=directory, WINESERVER=str(server))
        command = ['dbus-run-session', '--', sys.executable, script, 'sh', '-c',
                   'echo "$WINE_X11_XIM_MODIFIERS"; read done; exit 17']
        slot = re.compile(r'@im=wecom-ibus-[0-9]+')
        with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as helper:
            assert select.select([helper.stdout], [], [], 5)[0]
            modifier = helper.stdout.readline().strip()
            assert slot.fullmatch(modifier), modifier
            # While -w is blocked, a second launch must get a separate XIM slot.
            with (loader.parent / 'session').open('w') as session:
                fcntl.flock(session, fcntl.LOCK_EX)
                with subprocess.Popen([loader, '-c', 'read done'], stdin=subprocess.PIPE,
                                      env=dict(env, WINE_X11_XIM_MODIFIERS=modifier)) as child:
                    loader.unlink()
                    assert os.readlink(f'/proc/{child.pid}/exe').endswith('/wine (deleted)')
                    helper.stdin.write('done\n')
                    helper.stdin.flush()
                    assert select.select([helper.stdout], [], [], 5)[0]
                    assert helper.stdout.readline() == 'waiting\n'
                second = subprocess.run(command, env=env, input='done\n', capture_output=True, text=True, timeout=5)
                other = second.stdout.strip()
                assert second.returncode == 17 and slot.fullmatch(other) and other != modifier, second
            assert helper.wait(timeout=5) == 17


def test_shutdown(stop_server, ignore_term):
    command = ('import signal,time\n'
               f'signal.signal(signal.SIGTERM, signal.{"SIG_IGN" if ignore_term else "SIG_DFL"})\n'
               'print("ready", flush=True)\n'
               'time.sleep(15)\n')
    child = Gio.Subprocess.new([sys.executable, '-c', command], Gio.SubprocessFlags.STDOUT_PIPE)
    assert child.get_stdout_pipe().read_bytes(6, None).get_data() == b'ready\n'
    poller = select.poll()
    poller.register(child.get_stdout_pipe().get_fd(), select.POLLHUP)
    try:
        started = time.monotonic()
        stop_server(child, GLib)
        assert poller.poll(1000), 'XIM child did not exit'
        assert time.monotonic() - started < 6, 'XIM shutdown exceeded its bound'
        child.wait(None)
        assert child.get_term_sig() == (signal.SIGKILL if ignore_term else signal.SIGTERM)
    finally:
        child.force_exit()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--script', type=Path, required=True)
    args = parser.parse_args()
    test_handoff(args.script)
    sys.path.insert(0, str(args.script.resolve().parent))
    helper = runpy.run_path(str(args.script))
    for ignore_term in (False, True):
        test_shutdown(helper['stop_server'], ignore_term)
    print(json.dumps({'passed': True, 'deleted_loader': True, 'shutdown_sigterm_and_sigkill': True}))
