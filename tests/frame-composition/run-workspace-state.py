"""Check workspace visibility, real minimization and focus on a stock private GNOME desktop."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from gi.repository import Gio, GLib
from isolated import desktop, processes

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), default='64')
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(args.runtime.resolve())
(qa / 'config').mkdir()
settings_env = os.environ | {'XDG_CONFIG_HOME': str(qa / 'config'), 'GSETTINGS_BACKEND': 'keyfile'}
for schema, key, value in [('org.gnome.mutter', 'dynamic-workspaces', 'false'),
                           ('org.gnome.desktop.wm.preferences', 'num-workspaces', '3')]:
    subprocess.run(['gsettings', 'set', schema, key, value], env=settings_env, check=True)
os.environ['WECOM_QA_ROOT'] = str(qa)
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
exe = qa / 'workspace.exe'
subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror',
                str(Path(__file__).with_name('maximize-startup.c')), '-o', str(exe), '-luser32', '-lgdi32'],
               check=True)
report = {'host_desktop_used': False, 'account_used': False, 'bits': args.bits, 'checks': [], 'states': []}
report['modules'] = {name: hashlib.sha256((args.runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                     for name in ('winex11.so', 'win32u.so')}

x = C.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XDefaultRootWindow.argtypes = [C.c_void_p]
x.XDefaultRootWindow.restype = C.c_ulong
x.XCreateSimpleWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint,
                                  C.c_uint, C.c_ulong, C.c_ulong]
x.XCreateSimpleWindow.restype = C.c_ulong
x.XStoreName.argtypes = [C.c_void_p, C.c_ulong, C.c_char_p]
x.XMapWindow.argtypes = [C.c_void_p, C.c_ulong]
x.XDestroyWindow.argtypes = [C.c_void_p, C.c_ulong]
x.XIconifyWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int]
x.XFlush.argtypes = [C.c_void_p]
x.XCloseDisplay.argtypes = [C.c_void_p]


def check(name, passed, actual=None):
    report['checks'].append(dict(name=name, passed=bool(passed), actual=actual))


with desktop(qa, allow_eval=True) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINE_X11_OWNED_FRAME='1', WINEDEBUG='+timestamp,+x11drv,+event', XMODIFIERS='@im=none',
               WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=')
    os.environ['XAUTHORITY'] = env['XAUTHORITY']
    display = x.XOpenDisplay(env['DISPLAY'].encode())
    assert display
    root = x.XDefaultRootWindow(display)
    control = x.XCreateSimpleWindow(display, root, 300, 200, 700, 450, 0, 0, 0x304050)
    x.XStoreName(display, control, b'Native workspace control')
    x.XMapWindow(display, control)
    x.XFlush(display)
    bus = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    events = []
    lines = queue.Queue()
    with (qa / 'wine.log').open('w') as log:
        app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(exe)], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)

        def read():
            for line in app.stdout:
                lines.put(json.loads(line))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()

        def response(event):
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try: value = lines.get(timeout=.1)
                except queue.Empty: continue
                events.append(value)
                if value['event'] == event: return value
            raise TimeoutError(event)

        def command(value):
            app.stdin.write(value + '\n')
            app.stdin.flush()

        def activate(window):
            subprocess.run(['wmctrl', '-i', '-a', hex(window)], env=env, check=True)
            time.sleep(.3)

        def workspace(number):
            subprocess.run(['wmctrl', '-s', str(number)], env=env, check=True)
            time.sleep(.5)

        def sample(phase):
            time.sleep(.25)
            command('state')
            value = response('state')
            props = subprocess.check_output(['xprop', '-id', hex(value['frame']),
                                              'WM_STATE', '_NET_WM_STATE'], env=env, text=True)
            native = subprocess.check_output(['xprop', '-root', '_NET_ACTIVE_WINDOW'],
                                             env=env, text=True)
            ok, current = bus.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell', 'Eval',
                GLib.Variant('(s)', ('global.workspace_manager.get_active_workspace_index()',)), None,
                Gio.DBusCallFlags.NONE, 3000, None).unpack()
            assert ok, current
            value.update(phase=phase, hidden='_NET_WM_STATE_HIDDEN' in props,
                         iconic='window state: Iconic' in props,
                         desktop=int(current), active=int(native.split()[-1], 16), native_state=props)
            report['states'].append(value)
            return value

        def minimize_count():
            return sum(v.get('command') in (0xf020, 0xf120) for v in events)

        try:
            ready = response('ready')
            frame = ready['frame']
            mapped = set()
            for pid, argv in processes(qa):
                try: maps = Path(f'/proc/{pid}/maps').read_text().splitlines()
                except (FileNotFoundError, PermissionError, ProcessLookupError): continue
                mapped.update(fields[5] for line in maps if len(fields := line.split(None, 5)) == 6 and
                              fields[5].endswith(('/winex11.so', '/win32u.so')))
            assert {Path(path).name for path in mapped} == report['modules'].keys(), mapped
            for path in mapped:
                assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == report['modules'][Path(path).name]
            report['loaded_modules'] = sorted(mapped)
            for foreground in (True, False):
                for cycle in range(4):
                    workspace(0)
                    command('restore')
                    activate(frame if foreground else control)
                    start = sample(f'{foreground}/{cycle}/before')
                    before = minimize_count()
                    workspace(2)
                    away = sample(f'{foreground}/{cycle}/away')
                    check('workspace hiding is not minimization', not away['minimized'] and not away['hidden'], away)
                    workspace(0)
                    back = sample(f'{foreground}/{cycle}/back')
                    check('workspace return preserves normal geometry',
                          not back['minimized'] and not back['hidden'] and back['rect'] == start['rect'], back)
                    check('workspace return preserves focus',
                          back['active'] == (frame if foreground else control), back)
                    check('workspace changes do not issue minimize or restore', minimize_count() == before)

            activate(frame)
            command('iconify')
            minimized = sample('app-minimize')
            check('application minimization sets HIDDEN', minimized['minimized'] and minimized['hidden'], minimized)
            workspace(2)
            away = sample('minimized-away')
            workspace(0)
            back = sample('minimized-back')
            check('a truly minimized window stays minimized across workspaces',
                  away['minimized'] and away['hidden'] and back['minimized'] and back['hidden'], back)
            command('restore')
            normal = sample('restore-real-minimize')
            check('explicit restore keeps normal geometry',
                  not normal['minimized'] and normal['rect'] == ready['normal'], normal)
            # Restoring focus can change Z order before the client receives SC_RESTORE.
            # A refresh carrying the previous WS_MINIMIZE must not send a second iconify.
            for cycle in range(3):
                x.XIconifyWindow(display, frame, 0)
                x.XFlush(display)
                minimized = sample(f'host-minimize-{cycle}')
                check('host minimization reaches Win32', minimized['minimized'] and minimized['hidden'], minimized)
                activate(frame)
                normal = sample(f'host-restore-{cycle}')
                check('first activation restores the frame and Win32 window',
                      not normal['minimized'] and not normal['hidden'] and not normal['iconic'] and
                      normal['active'] == frame and normal['rect'] == ready['normal'], normal)

            workspace(2)
            command('iconify')
            minimized = sample('app-minimize-away')
            check('application can minimize on another workspace',
                  minimized['minimized'] and minimized['hidden'] and minimized['desktop'] == 2, minimized)
            command('activate-no')
            restored = sample('no-activate-restore-away')
            check('nonactivating restore stays on its workspace',
                  not restored['minimized'] and not restored['hidden'] and restored['desktop'] == 2, restored)
            command('iconify')
            sample('before-host-unminimize-away')
            script = ('global.get_window_actors().find(a => parseInt(a.meta_window.get_description(), 16) === %d)'
                      '.meta_window.unminimize();') % frame
            ok, result = bus.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell', 'Eval',
                GLib.Variant('(s)', (script,)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
            assert ok, result
            restored = sample('host-unminimize-away')
            check('host unminimize on another workspace does not steal focus',
                  not restored['minimized'] and not restored['hidden'] and restored['desktop'] == 2, restored)
        finally:
            command('quit')
            app.wait(timeout=10)
            reader.join(timeout=2)
            app.stdin.close()
            app.stdout.close()
            x.XDestroyWindow(display, control)
            x.XCloseDisplay(display)
            bus.close_sync(None)
            subprocess.run([str(qa / 'wine/bin/wineserver'), '-k'], env=env, check=True, timeout=5)
            subprocess.run([str(qa / 'wine/bin/wineserver'), '-w'], env=env, check=True, timeout=10)

report['passed'] = bool(report['checks']) and all(c['passed'] for c in report['checks'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                  'failed': [c['name'] for c in report['checks'] if not c['passed']]}))
raise SystemExit(0 if report['passed'] else 1)
