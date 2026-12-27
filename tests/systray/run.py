#!/usr/bin/env python3
"""Check SNI and standalone Wine tray icons in both Windows architectures."""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

from gi.repository import Gio, GLib
from focus import await_focus

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop, processes
from native_input import pointer_target
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--x11', action='store_true', help='Check native DBusMenu pointer coordinates on private Xvfb')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(args.runtime.resolve())
os.environ['WECOM_QA_ROOT'] = str(qa)
report = {'host_desktop_used': False, 'account_data_used': False, 'checks': [], 'sha256': {}}
for relative in ('lib/wine/x86_64-unix/winex11.so', 'lib/wine/x86_64-unix/win32u.so',
                 'lib/wine/i386-windows/explorer.exe',
                 'lib/wine/x86_64-windows/explorer.exe', 'lib/wine/i386-windows/shell32.dll',
                 'lib/wine/x86_64-windows/shell32.dll'):
    report['sha256'][relative] = hashlib.sha256((args.runtime / relative).read_bytes()).hexdigest()


def check(name, passed, actual=None):
    report['checks'].append({'name': name, 'passed': bool(passed), 'actual': actual})


def pump():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


def item_property(item, name, connection=None):
    return (connection or bus).call_sync(*item, 'org.freedesktop.DBus.Properties', 'Get',
                         GLib.Variant('(ss)', ('org.kde.StatusNotifierItem', name)), None,
                         Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]


def check_menu_host(bits, item, host):
    def path(connection):
        values = connection.call_sync(*item, 'org.freedesktop.DBus.Properties', 'GetAll',
            GLib.Variant('(s)', ('org.kde.StatusNotifierItem',)), None, Gio.DBusCallFlags.NONE, 2000, None)
        return values.unpack()[0]['Menu'], item_property(item, 'Menu', connection)

    direct = ('/NO_DBUSMENU',) * 2
    normal = ('/Menu',) * 2
    check(f'{bits}/Plasma uses ContextMenu', path(host) == direct and path(bus) == normal)
    # A panel can restart while Explorer continues serving the same icon.
    bus_name(host, 'org.kde.plasmashell', acquire=False)
    check(f'{bits}/former host gets DBusMenu', path(host) == normal)
    bus_name(bus, 'org.kde.plasmashell', acquire=True)
    check(f'{bits}/new Plasma owner', path(bus) == direct and path(host) == normal)
    bus_name(bus, 'org.kde.plasmashell', acquire=False)
    check(f'{bits}/ordinary host retains DBusMenu', path(bus) == normal)


def bus_name(connection, name, *, acquire):
    method = 'RequestName' if acquire else 'ReleaseName'
    args = GLib.Variant('(su)', (name, 4)) if acquire else GLib.Variant('(s)', (name,))
    result, = connection.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                                   method, args, None, Gio.DBusCallFlags.NONE, 2000, None).unpack()
    assert result == 1, (name, method, result)


def await_item(before):
    # Desktop services can also register icons on the private bus.
    end = time.monotonic() + 3
    while time.monotonic() < end:
        pump()
        for item in items[before:]:
            before += 1
            try:
                if item_property(item, 'Title') == 'Tray regression':
                    return item
            except GLib.Error:
                continue
        time.sleep(0.01)
    raise TimeoutError('Wine did not register the tray fixture')


def menu_checks(bits, item, app, response):
    def call(path, interface, method, signature, *values):
        bus.call_sync(item[0], path, interface, method, GLib.Variant(signature, values), None,
                      Gio.DBusCallFlags.NONE, 2000, None)

    def callbacks(name, point, v4=False):
        messages = [0x204, 0x205] + ([0x7b] if v4 else [])
        actual = [response() for _ in messages]
        wp = (point[1] << 16 | point[0]) if v4 else 71
        lp = [(71 << 16 | message) if v4 else message for message in messages]
        check(f'{bits}/{name}', all(v['stage'] == 'callback' and (v['x'], v['y']) == point
                                    and v['wparam'] == wp for v in actual)
              and [v['lparam'] for v in actual] == lp, actual)

    app.stdin.write(b'poll\n')
    assert response()['stage'] == 'poll'
    call(item[1], 'org.kde.StatusNotifierItem', 'ContextMenu', '(ii)', 0, 0)
    callbacks('legacy origin', (0, 0))
    app.stdin.write(b'move\n')
    polled = response()
    expected = {'stage': 'polled', 'x': 400 + int(bits), 'y': 267}
    check(f'{bits}/movement during callback', polled == expected, polled)
    app.stdin.write(b'version4\n')
    assert response()['ok']
    call(item[1], 'org.kde.StatusNotifierItem', 'ContextMenu', '(ii)', 219, 17)
    callbacks('v4 context menu', (219, 17), True)

    def event(id_, name):
        call('/Menu', 'com.canonical.dbusmenu', 'Event', '(isvu)', id_, name, GLib.Variant('i', 0), 0)

    def check_menu_input(menu, minimized):
        # Xfwm4 consults WM_HINTS.input again when a submenu disappears.
        hints = subprocess.check_output(['xprop', '-id', str(menu['xid']), '-notype', '-f', 'WM_HINTS', '32c',
                                         ' $0 $1', 'WM_HINTS'], env=env, text=True, timeout=3)
        _, flags, accepts = hints.split()
        check(f'{bits}/menu keyboard input (owner minimized={minimized})',
              menu['minimized'] == minimized and menu['foreground'] and menu['focused']
              and int(flags) & 1 and int(accepts) == minimized, dict(menu, hints=hints))

    def check_minimized_menu():
        menu, focus = await_focus(env, app, response, b'menu\n')
        check(f'{bits}/menu receives native focus', menu['xid'] and menu['xid'] == focus, dict(menu, focus=focus))
        check_menu_input(menu, True)
        subprocess.run(['xdotool', 'key', 'Escape'], env=env, check=True)
        state = response()
        # The menu and owner share a Win32 queue. Check the actual key target.
        check(f'{bits}/Escape reaches the foreground owner',
              state['stage'] == 'escaped' and state['owner'] and state['focused'], state)
        check(f'{bits}/Escape closes the menu', state.get('closed') and state['minimized'], state)

    if args.x11:
        def move(x, y):
            subprocess.run(['xdotool', 'mousemove', str(x), str(y)], env=env, check=True)

        interface = 'com.canonical.dbusmenu'
        for method, origin in [('AboutToShowGroup', (176, 24)), ('AboutToShow', (912, 31)), ('opened', (56, 924))]:
            move(*origin)
            if method == 'opened':
                event(0, 'opened')
            else:
                call('/Menu', interface, method, '(ai)' if method.endswith('Group') else '(i)',
                     [0] if method.endswith('Group') else 0)
            move(724, 522)
            if method == 'opened':
                event(0, 'closed')
            call('/Menu', interface, 'EventGroup', '(a(isvu))', [(2, 'clicked', GLib.Variant('i', 0), 0)])
            callbacks('native ' + method, origin, True)
        move(512, 82)
        event(0, 'opened')
        event(0, 'closed')
        move(811, 48)
        event(0, 'opened')
        move(915, 70)
        event(2, 'clicked')
        event(0, 'closed')
        callbacks('native cancel and reopen', (811, 48), True)

        # Unlike the Wayland case below, foreground the owner only after
        # ShowWindow so the callback order cannot leave an obsolete input hint.
        app.stdin.write(b'minimize-alone\n')
        assert response()['minimized']
        move(220, 17)
        call('/Menu', interface, 'AboutToShowGroup', '(ai)', [0])
        move(268, 83)
        event(2, 'clicked')
        callbacks('native minimized menu', (220, 17), True)
        check_minimized_menu()
        return

    def grouped_click():
        # XFCE sends no opened/closed pair. The private XWayland display has
        # no native panel position, so this must not reuse a cancelled menu.
        interface = 'com.canonical.dbusmenu'
        call('/Menu', interface, 'AboutToShowGroup', '(ai)', [0])
        call('/Menu', interface, 'EventGroup', '(a(isvu))', [(2, 'clicked', GLib.Variant('i', 0), 0)])
        return [response() for _ in range(3)]

    # The Wayland host gives no coordinates here. A direct ContextMenu must
    # neither leak into the next menu nor leave the pointer locked.
    fallback = grouped_click()
    check(f'{bits}/grouped fallback', all((v['x'], v['y']) != (219, 17) for v in fallback), fallback)
    event(0, 'opened')
    event(0, 'closed')
    check(f'{bits}/cancel and reopen', grouped_click() == fallback)
    for order in ('close first', 'click first'):
        event(0, 'opened')
        call('/Menu', 'com.canonical.dbusmenu', 'AboutToShow', '(i)', 0)
        if order == 'close first':
            event(0, 'closed')
            event(2, 'clicked')
        else:
            event(2, 'clicked')
            event(0, 'closed')
        actual = [response() for _ in range(3)]
        check(f'{bits}/{order}', actual == fallback, actual)

    app.stdin.write(b'minimize\n')
    initial = response()
    assert initial['minimized'], initial
    peer, focus = await_focus(env, app, response, b'state\n')
    assert peer['peer_foreground'] and focus in (peer['xid'], peer['whole']), (peer, focus)
    call(item[1], 'org.kde.StatusNotifierItem', 'ContextMenu', '(ii)', 317, 18)
    callbacks('minimized menu', (317, 18), True)
    app.stdin.write(b'state\n')
    state = response()
    check(f'{bits}/owner stays minimized', state['minimized'] and state['peer_foreground'], state)

    # WeCom foregrounds its owner inside WM_RBUTTONDOWN, then shows a
    # WS_EX_NOACTIVATE popup. X must deliver keys without restoring the owner.
    app.stdin.write(b'arm\n')
    assert response()['stage'] == 'arm'
    call(item[1], 'org.kde.StatusNotifierItem', 'ContextMenu', '(ii)', 317, 18)
    callbacks('menu with foreground owner', (317, 18), True)
    check_minimized_menu()

    # Entering a chat associates a Chinese input context even without preedit.
    app.stdin.write(b'edit\n')
    edit = response()
    check(f'{bits}/Escape during Chinese preedit', edit['layout'] == 0x804 and edit['composing'], edit)
    check(f'{bits}/Escape after cancelling preedit', edit['idle'], edit)
    editor, _ = await_focus(env, app, response, b'editor\n')
    assert editor['focused'], editor
    app.stdin.write(b'arm\n')
    assert response()['stage'] == 'arm'
    call(item[1], 'org.kde.StatusNotifierItem', 'ContextMenu', '(ii)', 317, 18)
    callbacks('menu with input context', (317, 18), True)
    app.stdin.write(b'menu\n')
    check_menu_input(response(), False)
    check_editor_escape(bits, response, 'idle IME preserves Escape for the menu')


def check_editor_escape(bits, response, name):
    subprocess.run(['xdotool', 'key', 'Escape'], env=env, check=True)
    state = response()
    check(f'{bits}/{name}',
          state['stage'] == 'escaped' and state['owner'] and state['focused'] and state['closed']
          and not state['minimized'], state)


def standalone_menu(bits, app, response):
    # Keep the same idle Chinese editor, but let Explorer host the icon after the panel exits.
    bus_name(bus, 'org.kde.StatusNotifierWatcher', acquire=False)
    app.stdin.write(b'add\n')
    assert response()['ok']
    editor, _ = await_focus(env, app, response, b'editor\n')
    assert editor['focused'], editor
    app.stdin.write(b'standalone\n')
    icon = response()
    assert icon['visible'], icon
    with recording(qa, env, 'tray-' + bits, interactive=True) as capture:
        end = time.monotonic() + 2
        # A new RemoteDesktop session needs a motion event even if Xwayland
        # still reports the icon center from a previous session.
        for x in (icon['x'] + 1, icon['x']):
            while pointer_target(env)['point'] != [x, icon['y']]:
                assert time.monotonic() < end, (icon, pointer_target(env))
                capture.pointer(x, icon['y'])
                time.sleep(.03)
        capture.button(True, 273)
        time.sleep(.08)
        capture.button(False, 273)
    down, up = response(), response()
    assert [down.get('lparam'), up.get('lparam')] == [0x204, 0x205], (down, up)
    await_focus(env, app, response, b'editor\n')
    check_editor_escape(bits, response, 'standalone tray preserves Escape with idle IME')
    bus_name(bus, 'org.kde.StatusNotifierWatcher', acquire=True)


def embedded_clicks(bits, app, response, daemon):
    def command(name):
        app.stdin.write((name + '\n').encode())
        event = response()
        assert event['stage'] == name and event['ok'], event

    def callbacks(name, expected):
        messages = [(icon, button + offset, x, 18) for icon, button, x in expected for offset in (0, 1)]
        actual = [response() for _ in messages]
        check(f'{bits}/{name}', [(ev['wparam'], ev['lparam'], ev['x'], ev['y']) for ev in actual] == messages, actual)

    command('add')
    command('add-peer')
    with subprocess.Popen([qa / 'panel'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as host:
        def send(key):
            host.stdin.write(key)
            assert host.stdout.read(1) == key, key

        send(b'b')
        callbacks('independent icons and ordered clicks without reply',
                  [(72, 0x201, 208), (71, 0x204, 108), (71, 0x207, 108), (71, 0x204, 108)])
        # The panel has acknowledged the layout request. The click and tip update
        # must finish even while the private bus cannot answer Explorer's first Notify.
        send(b'd')
        daemon.send_signal(signal.SIGSTOP)
        try:
            assert os.WIFSTOPPED(os.waitpid(daemon.pid, os.WUNTRACED)[1])
            command('notify')
            callbacks('pending click during notification', [(71, 0x204, 108)])
            command('tip')
        finally:
            daemon.send_signal(signal.SIGCONT)
        send(b'm')
        callbacks('new socket position', [(71, 0x204, 308)])
        send(b'd')
        command('delete')
        command('add')
        # This second deadline is later than the deleted icon's. A stale callback
        # to the same HWND and icon ID would be observed before this one.
        send(b'r')
        callbacks('deletion discards pending click', [(72, 0x204, 208)])
        command('delete-peer')
        command('delete')
    assert host.returncode == 0


@contextmanager
def tray_desktop():
    if not args.x11:
        with desktop(qa) as env:
            yield env, None
        return

    env = {k: v for k, v in os.environ.items() if not k.startswith(('WINE', 'WAYLAND', 'XDG_'))}
    for key, name in [('HOME', 'home'), ('XDG_RUNTIME_DIR', 'runtime'), ('XDG_CONFIG_HOME', 'config'),
                      ('XDG_CACHE_HOME', 'cache'), ('XDG_DATA_HOME', 'data')]:
        (qa / name).mkdir(mode=0o700)
        env[key] = str(qa / name)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', Path(__file__).with_name('panel.c'),
                    '-lX11', '-o', qa / 'panel'], check=True)
    env.update(XDG_SESSION_TYPE='x11', XMODIFIERS='@im=none', XAUTHORITY=str(qa / 'home/.Xauthority'),
               WINEPREFIX=str(qa / 'prefix'),
               WINE_X11_GNOME_TRAY_DPI='96',
               WINESERVER=str(qa / 'wine/bin/wineserver'), WINEDEBUG='-all',
               WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=')
    with ExitStack() as stack:
        def start(command):
            child = stack.enter_context(subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=env))
            stack.callback(child.terminate)
            value = child.stdout.readline().strip()
            assert value, command
            return child, value

        daemon, env['DBUS_SESSION_BUS_ADDRESS'] = start(['dbus-daemon', '--session', '--nofork', '--print-address=1'])
        _, number = start(['Xvfb', '-displayfd', '1', '-nolisten', 'tcp', '-noreset', '-screen', '0', '1600x1000x24'])
        env['DISPLAY'] = ':' + number
        subprocess.run([qa / 'wine/bin/wine', 'wineboot.exe', '-u'], env=env, check=True, timeout=60)
        yield env, daemon


# The Shell overview can leave newly created, non-activating popups unmapped.
with tray_desktop() as (env, daemon):
    env.update(LANG='zh_CN.UTF-8', LC_ALL='zh_CN.UTF-8', WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=',
               WINE_X11_OWNED_FRAME='1', WINE_X11_FIXED_TRANSIENT_ARGB='1', WINE_X11_FIXED_TRANSIENT_UTILITY='1',
               WINE_X11_CAPTURE_MENU_CLASSES='Qt5158QWindowPopupSaveBits')
    env.pop('WINE_X11_TRAY_BACKEND', None)
    bus = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    panel = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    bus_name(bus, 'org.kde.StatusNotifierWatcher', acquire=True)
    interface = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.kde.StatusNotifierWatcher">
      <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
    </interface></node>''').interfaces[0]
    items = []

    def register(connection, sender, path, iface, method, parameters, invocation):
        value = parameters.unpack()[0]
        items.append((sender, value) if value.startswith('/') else (value, '/StatusNotifierItem'))
        invocation.return_value(None)

    registration = bus.register_object('/StatusNotifierWatcher', interface, register, None, None)
    try:
        for bits, compiler in (('32', 'i686-w64-mingw32-gcc'), ('64', 'x86_64-w64-mingw32-gcc')):
            bus_name(panel, 'org.kde.plasmashell', acquire=True)
            executable = qa / ('tray-' + bits + '.exe')
            subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror',
                str(Path(__file__).with_name('tray.c')), '-o', str(executable), '-limm32', '-luser32', '-lgdi32', '-lshell32'],
                check=True, capture_output=True, text=True)
            with (qa / ('wine-' + bits + '.log')).open('w') as log:
                app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(executable)], env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, bufsize=0)
                reader = selectors.DefaultSelector()
                reader.register(app.stdout, selectors.EVENT_READ)

                def response():
                    end = time.monotonic() + 10
                    while time.monotonic() < end:
                        pump()
                        if reader.select(0.02):
                            line = app.stdout.readline()
                            assert line, 'Tray fixture exited unexpectedly'
                            event = json.loads(line)
                            if event.get('lparam') != 0x200:  # WM_MOUSEMOVE
                                return event
                    raise TimeoutError('Tray fixture did not respond')

                assert response()['stage'] == 'ready'
                try:
                    solid = bytes.fromhex('ff336699')
                    normal = (64, 64, solid * 4096)
                    blank = (1, 1, bytes(4))
                    stages = [('add', normal), ('clear', blank), ('normal', normal), ('tip', normal),
                              ('black', (1, 1, bytes.fromhex('ff000000'))), ('transparent', blank),
                              ('small', (32, 32, solid * 1024))]
                    stages += [('clear', blank), ('normal', normal)] * 6
                    stages += [('delete', None), ('readd', blank), ('normal', normal), ('delete', None)]
                    for index, (stage, expected) in enumerate(stages):
                        before = len(items)
                        app.stdin.write((stage + '\n').encode())
                        value = response()
                        check(f'{bits}/{index}/{stage}: Shell_NotifyIcon succeeds', value['ok'])
                        if stage == 'add':
                            mapped = set()
                            for pid, argv in processes(qa):
                                try:
                                    lines = Path(f'/proc/{pid}/maps').read_text().splitlines()
                                except (FileNotFoundError, ProcessLookupError):
                                    continue
                                mapped.update(fields[5] for line in lines
                                    if len(fields := line.split(None, 5)) == 6 and fields[5].endswith('/winex11.so'))
                            assert mapped, 'No Wine X11 driver loaded in the private desktop'
                            for path in sorted(mapped):
                                actual_driver = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                assert actual_driver == report['sha256']['lib/wine/x86_64-unix/winex11.so'], path
                                report.setdefault('loaded_drivers', []).append(
                                    {'bits': bits, 'path': path, 'sha256': actual_driver})
                        if stage == 'delete':
                            continue
                        if stage in ('add', 'readd'):
                            item = await_item(before)
                        if stage == 'add':
                            check_menu_host(bits, item, panel)
                            menu_checks(bits, item, app, response)
                        if stage == 'tip':
                            title = item_property(item, 'ToolTip')[2]
                            check(f'{bits}/{index}/tip: SNI tooltip title', title == 'Tray updated', title)
                        end = time.monotonic() + 2
                        actual = None
                        while time.monotonic() < end:
                            pump()
                            try:
                                pixmaps = item_property(item, 'IconPixmap')
                                if len(pixmaps) == 1:
                                    width, height, pixels = pixmaps[0]
                                    actual = (width, height, bytes(pixels))
                                if actual == expected: break
                            except GLib.Error:
                                pass
                            time.sleep(0.02)
                        summary = None if actual is None else [actual[0], actual[1],
                            actual[2].hex() if len(actual[2]) <= 4 else hashlib.sha256(actual[2]).hexdigest()]
                        check(f'{bits}/{index}/{stage}: exact SNI pixels', actual == expected, summary)
                    if args.x11:
                        embedded_clicks(bits, app, response, daemon)
                    else:
                        standalone_menu(bits, app, response)
                finally:
                    app.stdin.write(b'quit\n')
                    app.wait(timeout=10)
                    reader.close()
                    app.stdin.close()
                    app.stdout.close()
    finally:
        bus.unregister_object(registration)
        panel.close_sync(None)
        bus.close_sync(None)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-k'], env=env, timeout=5, check=True)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-w'], env=env, timeout=10, check=True)
report['passed'] = bool(report['checks']) and all(c['passed'] for c in report['checks'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                  'failed': [c for c in report['checks'] if not c['passed']]}))
raise SystemExit(0 if report['passed'] else 1)
