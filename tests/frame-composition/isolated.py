from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from gi.repository import Gio, GLib


def link_runtime_libraries(runtime, overlay):
    # A copied driver resolves its app-private ELF dependencies relative to its new location.
    for library in (runtime / 'lib').iterdir():
        if library.is_file():
            (overlay / 'lib' / library.name).symlink_to(library.resolve())


def processes(qa):
    marker = b'XDG_RUNTIME_DIR=' + os.fsencode(qa / 'runtime')
    result = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if marker in (entry / 'environ').read_bytes().split(b'\0'):
                result.append((int(entry.name), (entry / 'cmdline').read_bytes().split(b'\0')[:-1]))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return result


def record_compositor(qa, xwayland_pid):
    status = Path(f'/proc/{xwayland_pid}/status').read_text().splitlines()
    pid = int(next(line.split()[1] for line in status if line.startswith('PPid:')))
    maps = Path(f'/proc/{pid}/maps').read_text().splitlines()
    mapped = {(fields[5], fields[3], int(fields[4])) for line in maps if len(fields := line.split(None, 5)) == 6
              and Path(fields[5]).match('libmutter-[0-9]*.so.*')}
    assert len(mapped) == 1, f'Expected one Mutter library in the private compositor, found {mapped}'
    path, device, inode = mapped.pop()
    library = Path(path)
    loaded = Path(f'/proc/{pid}/root') / library.relative_to('/')
    info = loaded.stat()
    major, minor = (int(value, 16) for value in device.split(':'))
    assert (info.st_dev, info.st_ino) == (os.makedev(major, minor), inode), f'Mapped Mutter file was replaced: {path}'
    data = loaded.read_bytes()
    evidence = dict(executable=os.readlink(f'/proc/{pid}/exe'), library=str(library),
                    sha256=hashlib.sha256(data).hexdigest(), package_verified=False)
    if Path('/var/lib/dpkg/status').is_file():
        owner = subprocess.run(['dpkg-query', '-S', str(library)], capture_output=True, text=True)
        assert owner.returncode == 0, f'Private compositor loaded a non-package library: {library}'
        package = owner.stdout.split(': ', 1)[0]
        manifest = subprocess.check_output(['dpkg-query', '--control-show', package, 'md5sums'], text=True)
        expected = next(digest for digest, path in map(str.split, manifest.splitlines()) if '/' + path == str(library))
        evidence['package'] = subprocess.check_output(
            ['dpkg-query', '-W', '-f=${binary:Package} ${Version}', package], text=True)
        assert hashlib.md5(data).hexdigest() == expected, f'{library} differs from installed package {package}'
        evidence['package_verified'] = True
    (qa / 'compositor.json').write_text(json.dumps(evidence, indent=2) + '\n')


@contextmanager
def desktop(qa, size='1600x1000', bare=False, second_monitor=None, software=True, allow_eval=False,
            boot_wine=True, keyboard=False, fractional=False):
    qa = qa.resolve()
    if os.environ.get('WECOM_QA_SCALE') == '2':
        size = '3200x2000'
    assert qa == Path(os.environ['WECOM_QA_ROOT']).resolve()
    assert (qa / '.wecom-frame-qa').is_file(), 'Use a marked, disposable QA directory'
    assert str(qa / 'runtime') != os.environ.get('XDG_RUNTIME_DIR')
    socket_path = qa / 'runtime' / ('wecom-qa' if bare else 'pipewire-0-manager')
    if len(os.fsencode(socket_path)) >= 108:
        raise ValueError('Private Unix socket path exceeds 107 bytes; use a shorter QA directory: ' + str(qa))
    for directory in ('runtime', 'config', 'data', 'cache'):
        (qa / directory).mkdir(exist_ok=True)
    (qa / 'runtime').chmod(0o700)
    assert not processes(qa), 'another private test is running'
    assert size in ('1600x1000', '1920x1080', '3200x2000')
    assert second_monitor in (None, '2560x1440', '3840x2160')
    assert bare or not keyboard
    env = os.environ.copy()
    for name in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'LD_PRELOAD',
                 'LD_LIBRARY_PATH', 'WINEDLLPATH', 'WINELOADER', 'WINELOADERNOEXEC', 'WINEARCH',
                 'WINESERVERSOCKET'):
        env.pop(name, None)
    env.update(XDG_RUNTIME_DIR=str(qa / 'runtime'), XDG_CONFIG_HOME=str(qa / 'config'),
               XDG_DATA_HOME=str(qa / 'data'), XDG_CACHE_HOME=str(qa / 'cache'),
               GSETTINGS_BACKEND='keyfile', NO_AT_BRIDGE='1')
    if software:
        env.update(LIBGL_ALWAYS_SOFTWARE='1', LP_NUM_THREADS='2', MESA_SHADER_CACHE_DISABLE='true')
    subprocess.run(['gsettings', 'set', 'org.gnome.desktop.interface', 'enable-hot-corners', 'false'],
                   env=env, check=True)
    if fractional:
        subprocess.run(['gsettings', 'set', 'org.gnome.mutter', 'experimental-features',
                        "['scale-monitor-framebuffer']"], env=env, check=True)
    shell_log = (qa / 'gnome-shell.log').open('a')
    pipewire_log = (qa / 'pipewire.log').open('a')
    shell = subprocess.Popen(['dbus-run-session', '--', sys.executable, str(Path(__file__).resolve()),
                              str(qa), '--bare' if bare else '--shell', size,
                              *([second_monitor] if second_monitor else []), *(['--unsafe-mode'] if allow_eval else []),
                              *(['--keyboard'] if keyboard else [])],
                             env=env, stdout=shell_log, stderr=subprocess.STDOUT,
                             start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        activated = set()
        while time.monotonic() < deadline:
            assert shell.poll() is None, 'private shell stopped during startup'
            current = processes(qa)
            xservers = [(pid, argv) for pid, argv in current if argv and
                        Path(os.fsdecode(argv[0])).name == 'Xwayland']
            if xservers:
                assert len(xservers) == 1
                pid, argv = xservers[0]
                argv = [os.fsdecode(arg) for arg in argv]
                display = next(arg for arg in argv if arg.startswith(':'))
                authority = Path(argv[argv.index('-auth') + 1])
                # Display numbers are namespace-local; :0 can also be a private test server.
                assert authority.is_relative_to(qa / 'runtime')
                if authority.exists():
                    record_compositor(qa, pid)
                    env.update(DISPLAY=display, XAUTHORITY=str(authority), WAYLAND_DISPLAY='wecom-qa',
                               DBUS_SESSION_BUS_ADDRESS=(qa / 'bus-address').read_text().strip())
                    break
            shell_pids = {pid for pid, argv in current if argv and
                          (Path(os.fsdecode(argv[0])).name == 'gnome-shell' or
                           (b'--bare' in argv and os.fsencode(str(Path(__file__).resolve())) in argv))}
            for lock in Path('/tmp').glob('.X*-lock'):
                if lock in activated:
                    continue
                try:
                    owner = lock.read_text().strip()
                except FileNotFoundError:
                    continue
                # Another X server can create its lock just before writing the PID.
                if owner and int(owner) in shell_pids:
                    number = lock.name[2:-5]
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(1)
                        client.connect('/tmp/.X11-unix/X' + number)
                    activated.add(lock)
            time.sleep(0.1)
        else:
            raise TimeoutError('private Xwayland did not start')
        metadata = dict(display=display, authority=str(authority), xwayland_pid=pid,
                        xwayland_start=Path(f'/proc/{pid}/stat').read_text().split()[21],
                        runtime=env['XDG_RUNTIME_DIR'], bus=env['DBUS_SESSION_BUS_ADDRESS'])
        (qa / 'desktop.json').write_text(json.dumps(metadata, indent=2) + '\n')
        prefix = qa / 'prefix'
        if boot_wine and not (prefix / 'system.reg').exists():
            boot_env = env | {'WINEPREFIX': str(prefix), 'WINESERVER': str(qa / 'wine/bin/wineserver'),
                              'DBUS_SYSTEM_BUS_ADDRESS': 'unix:path=' + str(qa / 'no-system-bus'),
                              'WINEDEBUG': '-all', 'WINEDLLOVERRIDES': 'mscoree,mshtml,winemenubuilder='}
            with (qa / 'wineboot.log').open('w') as log:
                subprocess.run([str(qa / 'wine/bin/wine'), 'wineboot.exe', '-u'],
                               env=boot_env, stdout=log, stderr=log, check=True, timeout=60)
        if not bare:
            subprocess.Popen(['pipewire'], env=env, stdout=pipewire_log, stderr=subprocess.STDOUT,
                             start_new_session=True)
            connection = Gio.DBusConnection.new_for_address_sync(
                env['DBUS_SESSION_BUS_ADDRESS'],
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
            try:
                deadline = time.monotonic() + 20
                while True:
                    try:
                        values = connection.call_sync(
                            'org.gnome.Shell', '/org/gnome/Shell', 'org.freedesktop.DBus.Properties', 'GetAll',
                            GLib.Variant('(s)', ('org.gnome.Shell',)), None,
                            Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
                        if 'OverviewActive' in values:
                            break
                    except GLib.Error as error:
                        if Gio.DBusError.get_remote_error(error) not in (
                            'org.freedesktop.DBus.Error.UnknownMethod', 'org.freedesktop.DBus.Error.ServiceUnknown'):
                            raise
                    if time.monotonic() >= deadline:
                        raise TimeoutError('private Shell interface did not become ready')
                    time.sleep(0.1)
                connection.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.freedesktop.DBus.Properties',
                                     'Set', GLib.Variant('(ssv)', ('org.gnome.Shell', 'OverviewActive',
                                                                  GLib.Variant('b', False))),
                                     None, Gio.DBusCallFlags.NONE, 5000, None)
                if os.environ.get('WECOM_QA_SCALE') == '2':
                    service = 'org.gnome.Mutter.DisplayConfig'
                    path = '/org/gnome/Mutter/DisplayConfig'
                    config = connection.call_sync(service, path, service, 'GetCurrentState', None, None,
                                                  Gio.DBusCallFlags.NONE, 10000, None).unpack()
                    assert len(config[1]) == 1
                    spec, modes, properties = config[1][0]
                    mode = next(mode for mode in modes if mode[6].get('is-current'))
                    logical = [(0, 0, 2.0, 0, True, [(spec[0], mode[0], {})])]
                    connection.call_sync(service, path, service, 'ApplyMonitorsConfig',
                                         GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})', (config[0], 1, logical, {})),
                                         None, Gio.DBusCallFlags.NONE, 10000, None)
                    (qa / 'display-scale.json').write_text(json.dumps(logical) + '\n')
            finally:
                connection.close_sync(None)
            deadline = time.monotonic() + 5
            while not (qa / 'runtime/pipewire-0').exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert (qa / 'runtime/pipewire-0').exists()
        # The private compositor needs the host bus; Wine fixtures must not enumerate host Bluetooth devices.
        env['DBUS_SYSTEM_BUS_ADDRESS'] = 'unix:path=' + str(qa / 'no-system-bus')
        yield env
    finally:
        # Let Mutter close Xwayland; killing both at once can create a host crash dialog.
        for pid, argv in processes(qa):
            if not argv or Path(os.fsdecode(argv[0])).name != 'gnome-shell':
                continue
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            shell.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pass
        for pid, argv in processes(qa):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        shell.wait(timeout=8)
        deadline = time.monotonic() + 2
        while processes(qa) and time.monotonic() < deadline:
            time.sleep(0.05)
        for pid, argv in processes(qa):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        shell_log.close()
        pipewire_log.close()
        (qa / 'desktop.json').unlink(missing_ok=True)


if __name__ == '__main__':
    qa = Path(sys.argv[1])
    assert sys.argv[2] in ('--shell', '--bare')
    (qa / 'bus-address').write_text(os.environ['DBUS_SESSION_BUS_ADDRESS'] + '\n')
    monitors = ['--virtual-monitor=' + size for size in sys.argv[3:] if size not in ('--unsafe-mode', '--keyboard')]
    if sys.argv[2] == '--shell':
        os.execl('/usr/bin/gnome-shell', 'gnome-shell', '--headless', '--wayland', *monitors,
                  *(['--unsafe-mode'] if '--unsafe-mode' in sys.argv else []),
                  '--wayland-display=wecom-qa')
    import gi
    repository = gi.Repository.get_default()
    repository.prepend_search_path('/usr/lib/x86_64-linux-gnu/mutter-18')
    repository.prepend_library_path('/usr/lib/x86_64-linux-gnu/mutter-18')
    gi.require_version('Meta', '18')
    from gi.repository import Meta

    class UnitTestPlugin(Meta.Plugin):
        __gtype_name__ = 'WeComUnitTestPlugin'

        def do_map(self, actor):
            actor.show()
            self.map_completed(actor)

        def do_minimize(self, actor):
            actor.hide()
            self.minimize_completed(actor)

        def do_unminimize(self, actor):
            actor.show()
            self.unminimize_completed(actor)

        def do_destroy(self, actor):
            self.destroy_completed(actor)

    context = Meta.create_context('WeCom isolated Wine unit tests')
    context.set_plugin_gtype(UnitTestPlugin.__gtype__)
    assert context.configure(['wecom-unit-tests', '--headless', '--wayland',
                              *monitors, '--wayland-display=wecom-qa'])[0]
    assert context.setup()
    if '--keyboard' in sys.argv:
        gi.require_version('Clutter', '18')
        from gi.repository import Clutter
        # Keep the keyboard alive so Xwayland has keyboard capabilities before the first test key.
        virtual_keyboard = Clutter.get_default_backend().get_default_seat().create_virtual_device(
            Clutter.InputDeviceType.KEYBOARD_DEVICE)
        assert virtual_keyboard
    assert context.start()
    assert context.run_main_loop()
