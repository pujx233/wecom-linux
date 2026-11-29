"""Check captionless maximize startup, repeated layouts and native restoration."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import time
import threading
from gi.repository import Gio, GLib

HERE = Path(__file__).resolve().parent
from isolated import desktop, processes

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--mode', action='append', choices=('normal', 'create-max', 'style-max', 'placement-max',
                    'show-max', 'placement-max-layout', 'show-max-layout', 'normal-callback',
                    'show-max-callback', 'workarea-max'))
args = parser.parse_args()
qa = args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(args.runtime.resolve())
os.environ['WECOM_QA_ROOT'] = str(qa)
executable = qa / 'state.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
    str(HERE / 'maximize-startup.c'), '-o', str(executable), '-luser32', '-lgdi32'], check=True)
modules = {name: hashlib.sha256((args.runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
           for name in ('winex11.so', 'win32u.so')}
report = {'host_desktop_used': False, 'account_used': False, 'cases': [], 'checks': [],
          'module_sha256': modules}
x = C.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XDefaultRootWindow.argtypes = [C.c_void_p]
x.XDefaultRootWindow.restype = C.c_ulong
x.XInternAtom.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
x.XInternAtom.restype = C.c_ulong
x.XCreateSimpleWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint,
                                  C.c_uint, C.c_ulong, C.c_ulong]
x.XCreateSimpleWindow.restype = C.c_ulong
x.XChangeProperty.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_ulong, C.c_int, C.c_int,
                              C.c_void_p, C.c_int]
for name in ['XMapWindow', 'XUnmapWindow', 'XDestroyWindow']:
    getattr(x, name).argtypes = [C.c_void_p, C.c_ulong]
x.XFlush.argtypes = [C.c_void_p]
x.XCloseDisplay.argtypes = [C.c_void_p]

with desktop(qa, bare=False, allow_eval=True) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
        WINEDEBUG='+timestamp,+x11drv', WINE_X11_OWNED_FRAME='1',
        WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=', XMODIFIERS='@im=none')
    os.environ['XAUTHORITY'] = env['XAUTHORITY']
    connection = Gio.DBusConnection.new_for_address_sync(env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    modes = args.mode or ('workarea-max', 'normal', 'create-max', 'style-max', 'placement-max', 'show-max',
                         'placement-max-layout', 'show-max-layout', 'normal-callback', 'show-max-callback')
    modes = [mode for mode in modes if mode == 'workarea-max'] + [
        mode for mode in modes if mode != 'workarea-max']
    panel_hidden = False
    display = x.XOpenDisplay(env['DISPLAY'].encode())
    assert display
    root = x.XDefaultRootWindow(display)
    dock = x.XCreateSimpleWindow(display, root, 0, 904, 1600, 96, 0, 0, 0)
    kind = C.c_ulong(x.XInternAtom(display, b'_NET_WM_WINDOW_TYPE_DOCK', False))
    x.XChangeProperty(display, dock, x.XInternAtom(display, b'_NET_WM_WINDOW_TYPE', False),
                      4, 32, 0, C.byref(kind), 1)
    struts = (C.c_ulong * 12)(0, 0, 0, 96, 0, 0, 0, 0, 0, 0, 0, 1599)
    x.XChangeProperty(display, dock, x.XInternAtom(display, b'_NET_WM_STRUT_PARTIAL', False),
                      6, 32, 0, struts, 12)
    try:
        for initial_panel in (False, True):
            for mode in modes:
                if mode == 'workarea-max' and initial_panel:
                    continue
                if mode != 'workarea-max' and not panel_hidden:
                    hidden = connection.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell', 'Eval',
                        GLib.Variant('(s)', ('Main.layoutManager.untrackChrome(Main.layoutManager.panelBox);'
                                            'Main.layoutManager.panelBox.hide();',)), None,
                        Gio.DBusCallFlags.NONE, 3000, None).unpack()
                    assert hidden[0], hidden
                    panel_hidden = True
                struts[3] = 96 if initial_panel else 0
                x.XChangeProperty(display, dock, x.XInternAtom(display, b'_NET_WM_STRUT_PARTIAL', False),
                                  6, 32, 0, struts, 12)
                x.XMapWindow(display, dock)
                x.XFlush(display)
                time.sleep(0.4)
                case = {'initial_panel': initial_panel, 'mode': mode, 'states': [], 'events': []}
                report['cases'].append(case)
                with (qa / f'{initial_panel}-{mode}.log').open('w') as log:
                    app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(executable), mode],
                        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
                    lines = queue.Queue()

                    def read_lines(stream, target):
                        for line in stream:
                            target.put(json.loads(line))

                    reader = threading.Thread(target=read_lines, args=(app.stdout, lines), daemon=True)
                    reader.start()

                    def response(event):
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            try: value = lines.get(timeout=0.1)
                            except queue.Empty: continue
                            case['events'].append(value)
                            if value['event'] == event: return value
                        raise TimeoutError(event)

                    def command(value):
                        app.stdin.write(value + '\n')
                        app.stdin.flush()

                    def sample(phase):
                        time.sleep(0.45)
                        command('state')
                        value = response('state')
                        props = subprocess.check_output(['xprop', '-id', hex(value['frame']),
                            'WM_STATE', '_NET_WM_STATE'], env=env, text=True)
                        value.update(phase=phase, native_states=props)
                        geometry = subprocess.check_output(['xwininfo', '-id', hex(value['frame'])],
                                                           env=env, text=True)
                        left, top, width, height = (int(re.search(pattern + r'\s+(-?\d+)', geometry)[1])
                            for pattern in (r'Absolute upper-left X:', r'Absolute upper-left Y:',
                                            r'Width:', r'Height:'))
                        value['native_frame_rect'] = [left, top, left + width, top + height]
                        value['native_workarea'] = subprocess.check_output(['xprop', '-root', '_NET_WORKAREA',
                            '_GTK_WORKAREAS_D0'], env=env, text=True)
                        case['states'].append(value)
                        return value

                    try:
                        response('ready')
                        mapped = set()
                        for pid, argv in processes(qa):
                            try:
                                lines_in_maps = Path(f'/proc/{pid}/maps').read_text().splitlines()
                            except (FileNotFoundError, PermissionError, ProcessLookupError):
                                continue
                            mapped.update(fields[5] for line in lines_in_maps
                                if len(fields := line.split(None, 5)) == 6 and
                                fields[5].endswith(('/winex11.so', '/win32u.so')))
                        assert {Path(path).name for path in mapped} == modules.keys(), mapped
                        for path in mapped:
                            assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == modules[Path(path).name], path
                        case['loaded_modules'] = sorted(mapped)
                        first = sample('initial')
                        if mode.startswith('normal'):
                            subprocess.run(['wmctrl', '-i', '-r', hex(first['frame']), '-b', 'add,fullscreen'],
                                           env=env, check=True)
                            sample('host-fullscreen')
                            command('geometry-again'); sample('host-fullscreen-layout')
                            subprocess.run(['wmctrl', '-i', '-r', hex(first['frame']), '-b', 'remove,fullscreen'],
                                           env=env, check=True)
                            sample('host-leave-fullscreen')
                        if '_NET_WM_STATE_FULLSCREEN' in first['native_states']:
                            subprocess.run(['wmctrl', '-i', '-r', hex(first['frame']), '-b',
                                'remove,maximized_vert,maximized_horz'], env=env, check=True)
                            sample('cold-host-unmaximize')
                        if mode.startswith('normal'):
                            subprocess.run(['wmctrl', '-i', '-r', hex(first['frame']), '-b',
                                'add,maximized_vert,maximized_horz'], env=env, check=True)
                            sample('maximized')
                        command('geometry-again'); sample('same-geometry')
                        # Recreate the panel reservation as it returns after unlocking.
                        struts[3] = 0 if initial_panel else 96
                        x.XChangeProperty(display, dock, x.XInternAtom(display, b'_NET_WM_STRUT_PARTIAL', False),
                                          6, 32, 0, struts, 12)
                        x.XFlush(display)
                        sample('panel-toggle')
                        command('geometry-again'); current = sample('panel-layout')
                        if mode != 'workarea-max':
                            subprocess.run(['wmctrl', '-i', '-r', hex(current['frame']), '-b',
                                'remove,maximized_vert,maximized_horz'], env=env, check=True)
                            sample('host-unmaximize')
                            command('restore'); sample('app-restore')
                            command('maximize'); sample('app-maximize-before-hide')
                            command('hide'); sample('app-hide')
                            command('maximize'); sample('show-max-again')
                            command('iconify'); sample('app-minimize')
                            command('activate-no'); sample('normal-restored-noactivate')
                            command('restore'); sample('restore-after-hide')
                    finally:
                        command('quit')
                        app.wait(timeout=10)
                        app.stdin.close(); reader.join(timeout=2); app.stdout.close()
                for state in case['states']:
                    phase = state['phase']
                    expected_fullscreen = phase in ('host-fullscreen', 'host-fullscreen-layout')
                    check = dict(mode=mode, initial_panel=initial_panel, phase=phase,
                                 fullscreen_state=('_NET_WM_STATE_FULLSCREEN' in state['native_states']) ==
                                                  expected_fullscreen)
                    if phase == 'initial':
                        check['startup_state'] = bool(state['maximized']) == (not mode.startswith('normal'))
                        if mode == 'workarea-max':
                            check['identical_normal_rect'] = state['rect'] == state['normal']
                    if phase in ('maximized', 'same-geometry', 'panel-toggle', 'panel-layout',
                                 'app-maximize-before-hide', 'show-max-again'):
                        check['maximized_state'] = bool(state['maximized']) and all(
                            flag in state['native_states'] for flag in ('MAXIMIZED_HORZ', 'MAXIMIZED_VERT'))
                    if phase in ('host-unmaximize', 'app-restore', 'cold-host-unmaximize',
                                 'normal-restored-noactivate', 'restore-after-hide'):
                        check['restored_state'] = not state['maximized']
                        check['restored_rect'] = state['rect'] == state['normal']
                    if phase == 'app-hide':
                        check['hidden_state'] = not (state['style'] & 0x10000000)
                    if phase == 'app-minimize':
                        check['minimized_state'] = bool(state['minimized'])
                    if phase == 'panel-layout':
                        top = state['normal'][1] if mode == 'workarea-max' else 0
                        check['panel_rect'] = state['rect'] == [0, top, 1600, 1000 if initial_panel else 904]
                    if not state['minimized'] and (state['style'] & 0x10000000):
                        check['native_rect'] = state['native_frame_rect'] == state['rect']
                    check['passed'] = all(v for k, v in check.items() if k in (
                        'fullscreen_state', 'startup_state', 'maximized_state',
                        'restored_state', 'restored_rect', 'panel_rect', 'hidden_state', 'minimized_state',
                        'native_rect', 'identical_normal_rect'))
                    report['checks'].append(check)
                report['passed'] = all(check['passed'] for check in report['checks'])
                (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
                print(json.dumps({'mode': mode, 'initial_panel': initial_panel,
                    'states': [{'phase': v['phase'], 'maximized': v['maximized'],
                                'fullscreen': '_NET_WM_STATE_FULLSCREEN' in v['native_states'],
                                'rect': v['rect'], 'work': v['work']} for v in case['states']]}), flush=True)
    finally:
        x.XDestroyWindow(display, dock)
        x.XCloseDisplay(display)
        connection.close_sync(None)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-k'], env=env, check=True, timeout=5)
        subprocess.run([str(qa / 'wine/bin/wineserver'), '-w'], env=env, check=True, timeout=10)

print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                  'failed': [check for check in report['checks'] if not check['passed']]}))
raise SystemExit(0 if report['passed'] else 1)
