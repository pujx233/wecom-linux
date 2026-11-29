#!/usr/bin/env python3
"""Check real Shell32 to Explorer to SNI icon updates in both Windows architectures."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time

from gi.repository import Gio, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop, processes

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(args.runtime.resolve())
os.environ['WECOM_QA_ROOT'] = str(qa)
report = {'host_desktop_used': False, 'account_data_used': False, 'checks': [], 'sha256': {}}
for relative in ('lib/wine/x86_64-unix/winex11.so', 'lib/wine/i386-windows/explorer.exe',
                 'lib/wine/x86_64-windows/explorer.exe', 'lib/wine/i386-windows/shell32.dll',
                 'lib/wine/x86_64-windows/shell32.dll'):
    report['sha256'][relative] = hashlib.sha256((args.runtime / relative).read_bytes()).hexdigest()


def check(name, passed, actual=None):
    report['checks'].append({'name': name, 'passed': bool(passed), 'actual': actual})


def pump():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)


with desktop(qa, bare=True) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=',
               WINE_X11_TRAY_BACKEND='sni')
    bus = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    owned = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
        'RequestName', GLib.Variant('(su)', ('org.kde.StatusNotifierWatcher', 4)), None,
        Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    assert owned == 1, 'The private bus already has a tray watcher'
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
            executable = qa / ('tray-' + bits + '.exe')
            subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror',
                str(Path(__file__).with_name('tray.c')), '-o', str(executable), '-luser32', '-lgdi32', '-lshell32'],
                check=True, capture_output=True, text=True)
            with (qa / ('wine-' + bits + '.log')).open('w') as log:
                app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(executable)], env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
                reader = selectors.DefaultSelector()
                reader.register(app.stdout, selectors.EVENT_READ)

                def response():
                    end = time.monotonic() + 10
                    while time.monotonic() < end:
                        pump()
                        if reader.select(0.02):
                            line = app.stdout.readline()
                            assert line, 'Tray fixture exited unexpectedly'
                            return json.loads(line)
                    raise TimeoutError('Tray fixture did not respond')

                assert response()['stage'] == 'ready'
                try:
                    stages = ['add', 'clear', 'normal', 'black', 'transparent', 'tip', 'small']
                    stages += ['clear', 'normal'] * 6 + ['delete', 'readd', 'normal', 'delete']
                    expected = None
                    for index, stage in enumerate(stages):
                        before = len(items)
                        app.stdin.write(stage + '\n')
                        app.stdin.flush()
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
                            end = time.monotonic() + 3
                            while len(items) == before and time.monotonic() < end:
                                pump()
                                time.sleep(0.01)
                            assert len(items) > before, 'Wine did not register an SNI item'
                        if stage in ('add', 'normal'): expected = (64, 64, bytes.fromhex('ff336699') * 4096)
                        elif stage == 'small': expected = (32, 32, bytes.fromhex('ff336699') * 1024)
                        elif stage == 'black': expected = (1, 1, bytes.fromhex('ff000000'))
                        elif stage in ('clear', 'readd', 'transparent'): expected = (1, 1, bytes(4))
                        end = time.monotonic() + 2
                        actual = None
                        while time.monotonic() < end:
                            pump()
                            try:
                                pixmaps = bus.call_sync(*items[-1], 'org.freedesktop.DBus.Properties', 'Get',
                                    GLib.Variant('(ss)', ('org.kde.StatusNotifierItem', 'IconPixmap')), None,
                                    Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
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
                finally:
                    app.stdin.write('quit\n')
                    app.stdin.flush()
                    app.wait(timeout=10)
                    reader.close()
                    app.stdin.close()
                    app.stdout.close()
    finally:
        bus.unregister_object(registration)
        bus.close_sync(None)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-k'], env=env, timeout=5, check=True)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-w'], env=env, timeout=10, check=True)
report['passed'] = bool(report['checks']) and all(c['passed'] for c in report['checks'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                  'failed': [c for c in report['checks'] if not c['passed']]}))
raise SystemExit(0 if report['passed'] else 1)
