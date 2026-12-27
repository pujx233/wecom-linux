#!/usr/bin/python3
"""Keep a private ibus-x11 frontend available to this Wine launch on GNOME Wayland."""
import fcntl
import itertools
import os
from pathlib import Path
import signal
import sys
import time

from prefix_processes import CLIENT_LOADERS, loader_name


def surviving_client(modifier):
    # explorer /desktop may return while WXWork and its subprocesses keep using its XIM name.
    namespace = b'XDG_RUNTIME_DIR=' + os.fsencode(os.environ['XDG_RUNTIME_DIR'])
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            if loader_name(proc) not in CLIENT_LOADERS:
                continue
            environment = (proc / 'environ').read_bytes().split(b'\0')
            if modifier in environment and namespace in environment:
                return True
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return False


def stop_server(server, GLib):
    loop = GLib.MainLoop()

    def exited(child, result):
        child.wait_finish(result)
        loop.quit()

    def force_exit():
        nonlocal timeout
        timeout = 0
        server.force_exit()
        loop.quit()
        return GLib.SOURCE_REMOVE

    timeout = GLib.timeout_add(2000, force_exit)
    server.wait_async(None, exited)
    server.send_signal(signal.SIGTERM)
    try:
        loop.run()
    finally:
        if timeout:
            GLib.source_remove(timeout)


def main(argv):
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        slots = open(Path(os.environ['XDG_RUNTIME_DIR']) / 'wecom-ibus-xim.lock', 'a')
    except Exception as error:
        print(f'WeCom private XIM unavailable: {error}', file=sys.stderr)
        os.execvp(argv[0], argv)
    try:
        from gi.repository import GLibUnix
        signal_add = GLibUnix.signal_add
    except ImportError:
        signal_add = GLib.unix_signal_add

    loop = GLib.MainLoop()
    # Reuse X atom names after exit. Concurrent launches reserve distinct names.
    with slots:
        for slot in itertools.count():
            try:
                fcntl.lockf(slots, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, slot)
                break
            except BlockingIOError:
                continue
        name = f'wecom-ibus-{slot}'
        modifier = b'WINE_X11_XIM_MODIFIERS=@im=' + name.encode()
        server = owner = None
        retry = 0
        delay = 1

        def start():
            nonlocal server, retry, delay
            retry = 0
            if owner and server is None:
                command = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
                command.setenv('GDK_BACKEND', 'x11', True)
                try:
                    server = command.spawnv(['/usr/libexec/ibus-x11', '--server-name', name])
                except GLib.Error as error:
                    print(f'WeCom ibus-x11: {error.message}', file=sys.stderr)
                    retry = GLib.timeout_add_seconds(delay, start)
                    delay = min(30, delay * 2)
                else:
                    server.wait_async(None, exited, owner, time.monotonic())
            return GLib.SOURCE_REMOVE

        def exited(child, result, generation, started):
            nonlocal server, retry, delay
            child.wait_finish(result)
            server = None
            if owner == generation:
                if time.monotonic() - started >= 30:
                    delay = 1
                retry = GLib.timeout_add_seconds(delay, start)
                delay = min(30, delay * 2)
            else:
                start()

        def appeared(connection, service, generation):
            nonlocal owner
            owner = generation
            start()

        def vanished(connection, service):
            nonlocal owner, retry, delay
            owner = None
            if retry:
                GLib.source_remove(retry)
                retry = 0
            delay = 1

        def client_exited(child, result):
            nonlocal watched
            child.wait_finish(result)
            if child == client and surviving_client(modifier):
                # Explorer handed the session to another Wine process. The
                # prefix server holds its lock until the last client exits.
                try:
                    watched = Gio.Subprocess.new([os.environ['WINESERVER'], '-w'], Gio.SubprocessFlags.NONE)
                except GLib.Error as error:
                    print(f'WeCom wineserver: {error.message}', file=sys.stderr)
                else:
                    watched.wait_async(None, client_exited)
                    return
            loop.quit()

        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDIN_INHERIT)
        launcher.setenv('WINE_X11_XIM_MODIFIERS', '@im=' + name, True)
        watched = client = launcher.spawnv(argv)
        watch = Gio.bus_watch_name_on_connection(bus, 'org.freedesktop.IBus', Gio.BusNameWatcherFlags.NONE,
                                                 appeared, vanished)
        client.wait_async(None, client_exited)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal_add(GLib.PRIORITY_DEFAULT, sig, lambda sig=sig: watched.send_signal(sig) or GLib.SOURCE_REMOVE)
        try:
            loop.run()
        finally:
            Gio.bus_unwatch_name(watch)
            owner = None
            if server:
                stop_server(server, GLib)
        return client.get_exit_status() if client.get_if_exited() else 128 + client.get_term_sig()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
