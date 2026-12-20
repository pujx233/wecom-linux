#!/usr/bin/env python3
"""Exercise Shell32 balloon notifications through the native Notifications D-Bus API."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop, processes

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(args.runtime.resolve())
os.environ['WECOM_QA_ROOT'] = str(qa)
report = {'host_desktop_used': False, 'account_data_used': False, 'checks': [], 'loaded_drivers': [], 'complete': False}
expected_driver = hashlib.sha256((args.runtime / 'lib/wine/x86_64-unix/winex11.so').read_bytes()).hexdigest()
report['driver_sha256'] = expected_driver


def pump():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


def until(predicate, description, timeout=4):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump()
        if predicate():
            return
        time.sleep(0.01)
    raise TimeoutError(description)


def settle():
    end = time.monotonic() + 0.2
    while time.monotonic() < end:
        pump()
        time.sleep(0.01)


def check(name, passed, actual=None):
    report['checks'].append(dict(name=name, passed=bool(passed), actual=actual))


with desktop(qa, bare=True) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=', WINE_X11_TRAY_BACKEND='sni')

    def new_bus():
        connection = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        connection.set_exit_on_close(False)
        return connection

    def bus_name(bus, operation, name):
        signature, values = ('(su)', (name, 4)) if operation == 'RequestName' else ('(s)', (name,))
        return bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', operation,
            GLib.Variant(signature, values), None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]

    bus = new_bus()
    assert bus_name(bus, 'RequestName', 'org.kde.StatusNotifierWatcher') == 1
    watcher = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.kde.StatusNotifierWatcher">
      <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
    </interface></node>''').interfaces[0]
    items = []

    def register(connection, sender, path, iface, method, parameters, invocation):
        items.append(sender)
        invocation.return_value(None)

    registration = bus.register_object('/StatusNotifierWatcher', watcher, register, None, None)
    notification_interface = Gio.DBusNodeInfo.new_for_xml('''<node>
      <interface name="org.freedesktop.Notifications">
        <method name="Notify">
          <arg type="s" direction="in"/><arg type="u" direction="in"/>
          <arg type="s" direction="in"/><arg type="s" direction="in"/>
          <arg type="s" direction="in"/><arg type="as" direction="in"/>
          <arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
          <arg type="u" direction="out"/>
        </method>
        <method name="CloseNotification"><arg type="u" direction="in"/></method>
        <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
        <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
      </interface></node>''').interfaces[0]
    servers = []

    class Server:
        def __init__(self):
            self.bus = new_bus()
            self.notifications, self.closed, self.pending = [], [], []
            self.delay = False
            self.next_id = 100
            self.registration = self.bus.register_object('/org/freedesktop/Notifications',
                notification_interface, self.call, None, None)
            assert bus_name(self.bus, 'RequestName', 'org.freedesktop.Notifications') == 1
            servers.append(self)

        def call(self, connection, sender, path, iface, method, parameters, invocation):
            if method == 'CloseNotification':
                identifier = parameters.unpack()[0]
                self.closed.append(identifier)
                self.emit('NotificationClosed', '(uu)', (identifier, 3))
                invocation.return_value(None)
                return
            values = parameters.unpack()
            identifier = values[1]
            if not identifier:
                self.next_id += 1
                identifier = self.next_id
            record = dict(sender=sender, values=values, id=identifier)
            self.notifications.append(record)
            if self.delay:
                self.pending.append((invocation, identifier))
            else:
                invocation.return_value(GLib.Variant('(u)', (identifier,)))

        def emit(self, member, signature, values):
            self.bus.emit_signal(None, '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', member,
                                 GLib.Variant(signature, values))
            self.bus.flush_sync(None)

        def release(self):
            assert bus_name(self.bus, 'ReleaseName', 'org.freedesktop.Notifications') == 1

        def reply(self):
            invocation, identifier = self.pending.pop(0)
            invocation.return_value(GLib.Variant('(u)', (identifier,)))
            return identifier

    server = Server()
    try:
        for bits, compiler in (('32', 'i686-w64-mingw32-gcc'), ('64', 'x86_64-w64-mingw32-gcc')):
            executable = qa / ('notify-' + bits + '.exe')
            subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror',
                str(Path(__file__).with_name('tray.c')), '-o', str(executable), '-limm32', '-lshell32', '-lgdi32', '-luser32'],
                capture_output=True, text=True, check=True)
            with (qa / ('wine-' + bits + '.log')).open('w') as log:
                app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(executable)], env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
                replies, callbacks = queue.Queue(), []

                def read_lines():
                    for line in app.stdout:
                        replies.put(json.loads(line))

                reader = threading.Thread(target=read_lines, daemon=True)
                reader.start()

                def collect():
                    while not replies.empty():
                        value = replies.get_nowait()
                        if value['stage'] == 'callback':
                            callbacks.append(value)
                        else:
                            commands.append(value)

                def wait_for(predicate, description):
                    until(lambda: (collect(), predicate())[1], description)

                def command(stage):
                    start = len(commands)
                    app.stdin.write(stage + '\n')
                    app.stdin.flush()
                    wait_for(lambda: len(commands) > start, stage)
                    value = commands[-1]
                    assert value['stage'] == stage, value
                    check(f'{bits}/{stage}: API accepted', value['ok'])

                def event(number, since):
                    wait_for(lambda: any((v['lparam'] & 65535) == number for v in callbacks[since:]),
                             'balloon callback ' + str(number))

                def notify(stage):
                    count, start = len(server.notifications), len(callbacks)
                    command(stage)
                    wait_for(lambda: len(server.notifications) > count, 'native Notify')
                    event(0x402, start)  # NIN_BALLOONSHOW
                    return server.notifications[-1]

                commands = []
                try:
                    wait_for(lambda: bool(commands), 'ready')
                    assert commands[-1]['stage'] == 'ready'
                    count = len(items)
                    command('add')
                    wait_for(lambda: len(items) > count, 'SNI registration')
                    mapped = set()
                    for pid, argv in processes(qa):
                        try:
                            lines = Path(f'/proc/{pid}/maps').read_text().splitlines()
                        except (FileNotFoundError, ProcessLookupError):
                            continue
                        mapped.update(v[5] for line in lines if len(v := line.split(None, 5)) == 6 and
                                      v[5].endswith('/winex11.so'))
                    assert mapped
                    for path in mapped:
                        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected_driver, path
                    report['loaded_drivers'].append(dict(bits=bits, paths=sorted(mapped)))
                    first = notify('notify')
                    values = first['values']
                    check(f'{bits}/literal UTF-8 title and escaped body',
                          values[3:5] == ('通知 <title>', '中文 &lt;tag&gt; &amp; text'), values[3:5])
                    check(f'{bits}/native parameters', values[0:3] == ('Tray regression', 0, 'dialog-information') and
                          values[5] == ['default', ''] and values[7] == 10000 and
                          values[6] == {'transient': True, 'suppress-sound': False})
                    check(f'{bits}/legacy callback encoding', callbacks[-1]['wparam'] == 71 and
                          callbacks[-1]['lparam'] == 0x402, callbacks[-1])
                    replacement = notify('notify-warning')
                    check(f'{bits}/replacement keeps native id', replacement['values'][1] == first['id'] and
                          replacement['id'] == first['id'] and replacement['values'][2] == 'dialog-warning')
                    start = len(callbacks)
                    server.emit('ActionInvoked', '(us)', (first['id'], 'default'))
                    server.emit('NotificationClosed', '(uu)', (first['id'], 2))
                    event(0x405, start)  # NIN_BALLOONUSERCLICK
                    settle(); collect()
                    check(f'{bits}/click has no timeout callback',
                          [v['lparam'] & 65535 for v in callbacks[start:]] == [0x405], callbacks[start:])
                    expired = notify('notify-error')
                    check(f'{bits}/error stock icon', expired['values'][2] == 'dialog-error')
                    start = len(callbacks)
                    server.emit('NotificationClosed', '(uu)', (expired['id'], 1))
                    event(0x404, start)  # NIN_BALLOONTIMEOUT
                    custom = notify('notify-custom')
                    image = custom['values'][6].get('image-data')
                    check(f'{bits}/custom image uses straight RGBA', image[:6] == (32, 32, 128, True, 8, 4) and
                          bytes(image[6]) == bytes.fromhex('336699ff') * 1024)
                    check(f'{bits}/no sound hint', custom['values'][6]['suppress-sound'])
                    start = len(callbacks)
                    command('cancel')
                    wait_for(lambda: custom['id'] in server.closed, 'CloseNotification')
                    event(0x403, start)  # NIN_BALLOONHIDE
                    long = notify('notify-long')
                    check(f'{bits}/bounded shell timeout', long['values'][7] == 30000)
                    start = len(callbacks)
                    command('hide')
                    wait_for(lambda: long['id'] in server.closed, 'hidden tray balloon closed')
                    event(0x403, start)
                    count = len(server.notifications)
                    command('notify')
                    settle(); collect()
                    check(f'{bits}/hidden tray has no balloon', len(server.notifications) == count)
                    command('show')
                    command('version4')
                    tray = notify('notify-tray')
                    image = tray['values'][6].get('image-data')
                    check(f'{bits}/tray image when no balloon icon', image[:6] == (64, 64, 256, True, 8, 4) and
                          bytes(image[6]) == bytes.fromhex('336699ff') * 4096)
                    check(f'{bits}/v4 callback encoding', callbacks[-1]['lparam'] == (71 << 16 | 0x402), callbacks[-1])
                    command('delete')
                    wait_for(lambda: tray['id'] in server.closed, 'deleted tray balloon closed')
                    command('readd')
                    server.delay = True
                    count = len(server.notifications)
                    command('notify')
                    wait_for(lambda: len(server.pending) == 1, 'delayed Notify request')
                    command('delete')
                    command('readd')
                    start = len(callbacks)
                    late_id = server.reply()
                    wait_for(lambda: late_id in server.closed, 'late reply closed after deletion')
                    settle(); collect()
                    check(f'{bits}/deleted generation cannot call readded icon',
                          not callbacks[start:], callbacks[start:])
                    server.delay = False
                    live = notify('notify')
                    start = len(callbacks)
                    old = server
                    old.release()
                    server = Server()
                    event(0x403, start)
                    new = notify('notify')
                    check(f'{bits}/server restart does not reuse old native id', new['values'][1] == 0)
                    server.delay = True
                    command('notify-warning')
                    wait_for(lambda: len(server.pending) == 1, 'old server delayed replacement')
                    old = server
                    old.release()
                    server = Server()
                    settle(); collect()
                    start = len(callbacks)
                    old_id = old.reply()
                    wait_for(lambda: old_id in old.closed, 'reply from old notification owner closed')
                    settle(); collect()
                    check(f'{bits}/old server reply cannot show new balloon',
                          not any((v['lparam'] & 65535) == 0x402 for v in callbacks[start:]), callbacks[start:])
                    notify('notify')
                    command('delete')
                    initial = notify('add-notify')
                    check(f'{bits}/NIM_ADD with NIF_INFO', initial['values'][1] == 0)
                    command('delete')
                finally:
                    app.stdin.write('quit\n'); app.stdin.flush()
                    app.wait(timeout=10)
                    app.stdin.close(); reader.join(timeout=2); app.stdout.close()
        report['complete'] = True
    except BaseException as error:
        report['failure'] = repr(error)
        raise
    finally:
        bus.unregister_object(registration)
        for service in servers:
            service.bus.unregister_object(service.registration)
            service.bus.close_sync(None)
        bus.close_sync(None)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-k'], env=env, timeout=5, check=True)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-w'], env=env, timeout=10, check=True)
        report['passed'] = report['complete'] and all(value['passed'] for value in report['checks'])
        (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(dict(passed=report['passed'], checks=len(report['checks']),
                      failed=[value for value in report['checks'] if not value['passed']])))
raise SystemExit(0 if report['passed'] else 1)
