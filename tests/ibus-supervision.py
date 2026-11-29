#!/usr/bin/env python3
"""Verify that the XIM helper outlives a replaced Wine executable and stops boundedly."""
import argparse
import json
import os
from pathlib import Path
import runpy
import select
import signal
import subprocess
import sys
import tempfile
import time

from gi.repository import Gio, GLib


def test_replaced_loader(surviving_client):
    with tempfile.TemporaryDirectory(prefix='wecom-xim-test-') as directory:
        loader = Path(directory) / 'wine'
        subprocess.run(['cc', '-x', 'c', '-', '-o', loader],
                       input='#include <unistd.h>\nint main(void) { pause(); }\n', text=True, check=True)
        modifier = {'WINE_X11_XIM_MODIFIERS': '@im=wecom-test'}
        os.environ['XDG_RUNTIME_DIR'] = directory
        child = subprocess.Popen([loader], env=os.environ | modifier)
        try:
            loader.unlink()
            assert os.readlink(f'/proc/{child.pid}/exe').endswith('/wine (deleted)')
            pidfd = surviving_client(b'WINE_X11_XIM_MODIFIERS=@im=wecom-test')
            assert pidfd is not None
            try:
                info = Path(f'/proc/self/fdinfo/{pidfd}').read_text()
                assert f'Pid:\t{child.pid}\n' in info, info
            finally:
                os.close(pidfd)
        finally:
            child.terminate()
            child.wait(timeout=5)


def test_shutdown(stop_server, ignore_term):
    command = ('import signal,time\n'
               f'signal.signal(signal.SIGTERM, signal.{"SIG_IGN" if ignore_term else "SIG_DFL"})\n'
               'print("ready", flush=True)\n'
               'time.sleep(15)\n')
    child = Gio.Subprocess.new([sys.executable, '-c', command], Gio.SubprocessFlags.STDOUT_PIPE)
    assert child.get_stdout_pipe().read_bytes(6, None).get_data() == b'ready\n'
    pidfd = os.pidfd_open(int(child.get_identifier()))
    poller = select.poll()
    poller.register(pidfd, select.POLLIN)
    try:
        started = time.monotonic()
        stop_server(child, GLib)
        assert poller.poll(1000), 'XIM child did not exit'
        assert time.monotonic() - started < 6, 'XIM shutdown exceeded its bound'
        child.wait(None)
        assert child.get_term_sig() == (signal.SIGKILL if ignore_term else signal.SIGTERM)
    finally:
        child.force_exit()
        os.close(pidfd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--script', type=Path, required=True)
    args = parser.parse_args()
    helper = runpy.run_path(str(args.script))
    test_replaced_loader(helper['surviving_client'])
    for ignore_term in (False, True):
        test_shutdown(helper['stop_server'], ignore_term)
    print(json.dumps({'passed': True, 'deleted_loader': True, 'shutdown_sigterm_and_sigkill': True}))
