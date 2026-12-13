#!/usr/bin/env python3
"""Keep native geometry stable across a no-op refresh before desktop DPI delivery."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time

from gi.repository import Gio, GLib

from isolated import desktop
from native_input import connection, x


class ConfigureEvent(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                ('display', C.c_void_p), ('event', C.c_ulong), ('window', C.c_ulong),
                ('x', C.c_int), ('y', C.c_int), ('width', C.c_int), ('height', C.c_int),
                ('border_width', C.c_int), ('above', C.c_ulong), ('override_redirect', C.c_int)]


class AnyEvent(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                ('display', C.c_void_p), ('window', C.c_ulong)]


class Event(C.Union):
    _fields_ = [('type', C.c_int), ('any', AnyEvent), ('configure', ConfigureEvent), ('pad', C.c_long * 24)]


x.XSelectInput.argtypes = [C.c_void_p, C.c_ulong, C.c_long]
x.XSync.argtypes = [C.c_void_p, C.c_int]
x.XPending.argtypes = [C.c_void_p]
x.XNextEvent.argtypes = [C.c_void_p, C.POINTER(Event)]
x.XMoveWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int]


def replies(process):
    result = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                result.put(json.loads(line))
            result.put(EOFError('Fixture output closed'))
        except Exception as error:
            result.put(error)

    threading.Thread(target=read, daemon=True).start()
    return result


def receive(inbox):
    value = inbox.get(timeout=12)
    if isinstance(value, Exception):
        raise value
    return value


def send(process, inbox, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()
    value = receive(inbox)
    assert value['phase'] == command and value['result'], (command, value)
    return value


def capture_errors(process, path):
    def read():
        received = 0
        limit = 2 * 1024 * 1024
        with path.open('wb') as stream:
            while block := process.stderr.buffer.read(16384):
                stream.write(block[:max(0, limit - received)])
                received += len(block)
            if received > limit:
                stream.write(f'\n[Retained {limit} of {received} bytes]\n'.encode())

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    return thread


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), default='32')
parser.add_argument('--order', choices=('resource-first', 'layout-first'), action='append',
                    help='Default: resource-first; layout-first is an optional construction probe')
args = parser.parse_args()
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True)
(qa / '.wecom-frame-qa').touch()
os.environ['WECOM_QA_ROOT'] = str(qa)
here = Path(__file__).resolve().parent
fixture = qa / 'state-refresh-dpi.exe'
compiler = ('i686' if args.bits == '32' else 'x86_64') + '-w64-mingw32-gcc'
with (qa / 'build.log').open('w') as log:
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(here / 'state-refresh-dpi.c'),
                    '-o', str(fixture), '-lshcore', '-luser32', '-lgdi32'],
                   stdout=log, stderr=log, check=True)

report = dict(bits=args.bits, passed=False, cases=[], host_desktop_used=False, account_used=False,
              runtime_sha256={}, test_sha256={})
report['dpi_observation'] = 'Public GetDpiForMonitor(MDT_EFFECTIVE_DPI) in a temporary PMv2 caller context'
features = ['scale-monitor-framebuffer', 'xwayland-native-scaling']
(qa / 'config').mkdir()
settings_env = os.environ | {'GSETTINGS_BACKEND': 'keyfile', 'XDG_CONFIG_HOME': str(qa / 'config')}
subprocess.run(['gsettings', 'set', 'org.gnome.mutter', 'experimental-features', str(features)],
               env=settings_env, check=True)
report['display_configuration'] = dict(primary=dict(mode=[3840, 2160], origin=[0, 0]),
                                       secondary=dict(mode=[3200, 2000], origin=[3840, 160]),
                                       experimental_features=features, settings_scope='private keyfile')
for name in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][name] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
for path in (Path(__file__), here / 'state-refresh-dpi.c'):
    report['test_sha256'][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()

service = 'org.gnome.Mutter.DisplayConfig'
location = '/org/gnome/Mutter/DisplayConfig'
wine, server = runtime / 'bin/wine', runtime / 'bin/wineserver'
with desktop(qa, '3200x2000', second_monitor='3840x2160', boot_wine=False) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(server),
               WINE_X11_OWNED_FRAME='1', WINEDEBUG='-all,+timestamp,+x11drv,+win',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    bus = Gio.DBusConnection.new_for_address_sync(
        env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)

    def call(method, params=None):
        return bus.call_sync(service, location, service, method, params, None,
                             Gio.DBusCallFlags.NONE, 5000, None)

    def layout(factor, case=None):
        serial, outputs, _, _ = call('GetCurrentState').unpack()
        monitors = sorted((spec[0], next(mode for mode in modes if mode[6].get('is-current')))
                          for spec, modes, _ in outputs)
        assert len(monitors) == 2, monitors
        left = next(item for item in monitors if tuple(item[1][1:3]) == (3840, 2160))
        right = next(item for item in monitors if tuple(item[1][1:3]) == (3200, 2000))
        config = [(0, 0, factor, 0, True, [(left[0], left[1][0], {})]),
                  (round(3840 / factor), round(160 / factor), factor, 0, False,
                   [(right[0], right[1][0], {})])]
        call('ApplyMonitorsConfig', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})', (serial, 1, config, {})))
        if case is not None:
            case['requests'].append(dict(kind='layout', scale=factor, ns=time.monotonic_ns(), config=config))

    def resource(dpi, case=None):
        subprocess.run(['xprop', '-root', '-f', 'RESOURCE_MANAGER', '8s', '-set', 'RESOURCE_MANAGER',
                        f'Xft.dpi:\t{dpi}\n'], env=env, check=True)
        value = subprocess.check_output(['xprop', '-root', 'RESOURCE_MANAGER'], env=env, text=True)
        if case is not None:
            case['requests'].append(dict(kind='resource', dpi=dpi, ns=time.monotonic_ns(), property=value))

    def stop_server():
        with (qa / 'server-cleanup.log').open('a') as log:
            stopped = subprocess.run([str(server), '-k'], env=env, stdout=log, stderr=log)
            assert stopped.returncode in (0, 1), stopped
            subprocess.run([str(server), '-w'], env=env, stdout=log, stderr=log, check=True, timeout=12)

    def window_info(xid):
        text = subprocess.check_output(['xwininfo', '-id', str(xid)], env=env, text=True, timeout=5)
        geometry = [int(value) for value in re.findall(
            r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)', text, re.M)]
        assert len(geometry) == 4, text
        props = subprocess.check_output(['xprop', '-id', str(xid), 'WM_STATE', '_GTK_FRAME_EXTENTS'],
                                        env=env, text=True, timeout=5)
        state = re.search(r'window state:\s*(\w+)', props)
        extents = re.search(r'_GTK_FRAME_EXTENTS\(CARDINAL\) = ([0-9, ]+)', props)
        return dict(xid=xid, rect=geometry, map_state=re.search(r'Map State:\s*(\w+)', text)[1],
                    wm_state=state[1] if state else None,
                    extents=[int(value) for value in extents[1].split(',')] if extents else [0] * 4)

    def native(row):
        if not row['frame'] or not row['body']:
            return None
        return {role: window_info(row[role]) for role in ('frame', 'body')}

    def same_native(first, second):
        if first is None or second is None:
            return False
        return all(first[role][key] == second[role][key] for role in ('frame', 'body')
                   for key in ('xid', 'rect', 'map_state', 'wm_state'))

    def snapshot(process, inbox, case, phase='snapshot'):
        row = send(process, inbox, phase)
        row.update(native=native(row), ns=time.monotonic_ns())
        case['snapshots'].append(row)
        return row

    def wait_for(process, inbox, case, predicate, description):
        deadline = time.monotonic() + 10
        while True:
            row = snapshot(process, inbox, case)
            if predicate(row):
                return row
            if time.monotonic() >= deadline:
                raise AssertionError((description, row))
            time.sleep(.05)

    def coherent(row, dpi):
        if not row['native'] or row['effective_monitor_dpi'] != [dpi, dpi] or not row['system_aware']:
            return False
        frame, body = (row['native'][role] for role in ('frame', 'body'))
        left, right, top, bottom = frame['extents']
        width, height = 2160 * dpi // 192, 1502 * dpi // 192
        return (row['client'] == [2160, 1502] and row['window_dpi'] == 192 and
                frame['map_state'] == body['map_state'] == 'IsViewable' and frame['wm_state'] == 'Normal' and
                body['rect'][2:] == [width, height] and
                frame['rect'][2:] == [width + left + right, height + top + bottom] and
                body['rect'][:2] == [frame['rect'][0] + left, frame['rect'][1] + top])

    def stable_native(process, inbox, case):
        deadline = time.monotonic() + 5
        previous = None
        while True:
            row = snapshot(process, inbox, case)
            if same_native(row['native'], previous):
                return row
            previous = row['native']
            assert time.monotonic() < deadline, row
            time.sleep(.05)

    def on_secondary(row):
        if row['native'] is None:
            return False
        left, top, right, bottom = row['monitor']
        x_pos, y_pos, width, height = row['native']['body']['rect']
        return (left > 0 and left <= x_pos and top <= y_pos and
                x_pos + width <= right and y_pos + height <= bottom)

    def native_position_in_sync(row):
        if not row['native']:
            return False
        dpi, window_dpi = row['effective_monitor_dpi'][0], row['window_dpi']
        return ([value * dpi // window_dpi for value in row['rect'][:2]] ==
                row['native']['body']['rect'][:2])

    def events(display):
        result = []
        while x.XPending(display):
            event = Event()
            x.XNextEvent(display, C.byref(event))
            item = dict(type=event.type, window=event.any.window, serial=event.any.serial,
                        synthetic=bool(event.any.send_event), ns=time.monotonic_ns())
            if event.type == 22:
                item.update(window=event.configure.window,
                            rect=[event.configure.x, event.configure.y,
                                  event.configure.width, event.configure.height])
            result.append(item)
        return result

    layout(2.0)
    resource(192)
    with (qa / 'registry.log').open('w') as log:
        for key, name, value in [(r'HKCU\Control Panel\Desktop', 'LogPixels', '192'),
                                 (r'HKCU\Software\Wine\X11 Driver', 'TrackDesktopDpi', '1')]:
            subprocess.run([str(wine), 'reg', 'add', key, '/v', name, '/t', 'REG_DWORD', '/d', value, '/f'],
                           env=env | {'WINEDEBUG': '-all'}, stdout=log, stderr=log, check=True, timeout=60)
    stop_server()
    try:
        for order in args.order or ('resource-first',):
            case = dict(order=order, passed=False, construction_valid=False, requests=[], snapshots=[], actions=[])
            report['cases'].append(case)
            app = None
            errors = None
            try:
                layout(2.0, case)
                resource(192, case)
                app = subprocess.Popen([str(wine), str(fixture)], env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
                errors = capture_errors(app, qa / (order + '.wine.log'))
                inbox = replies(app)
                case['initial'] = receive(inbox)
                wait_for(app, inbox, case, lambda row: coherent(row, 192), 'initial200 geometry')
                layout(1.0, case)
                resource(96, case)
                wait_for(app, inbox, case, lambda row: row['effective_monitor_dpi'] == [96, 96],
                         'effective96 before explicit fixture placement')
                snapshot(app, inbox, case, 'move')
                secondary = wait_for(app, inbox, case, lambda row: coherent(row, 96) and on_secondary(row),
                                     'secondary100 placement')
                assert secondary['native']['body']['rect'][3] == 751, secondary
                if order == 'layout-first':
                    layout(2.0, case)
                    settled = wait_for(app, inbox, case,
                                       lambda row: coherent(row, 96) and native_position_in_sync(row),
                                       'layout settled before desktop DPI publication')
                    case['layout_settled_while_pumping'] = settled
                    # Reposition through the WM without resubmitting the odd native size.
                    target = secondary['native']['frame']['rect'][:2]
                    with connection(env) as display:
                        x.XMoveWindow(display, settled['frame'], *target)
                        x.XSync(display, False)
                    case['native_move_request'] = dict(frame=settled['frame'], target=target, mask=3,
                                                       ns=time.monotonic_ns())
                    case['layout_secondary_repositioned'] = wait_for(
                        app, inbox, case, lambda row: coherent(row, 96) and on_secondary(row) and
                        native_position_in_sync(row), 'secondary placement after the layout transition')
                held = snapshot(app, inbox, case, 'hold')
                assert held['held'], held
                before = stable_native(app, inbox, case)
                assert before['held'] and before['pump_rounds'] == held['pump_rounds'], before
                assert before['effective_monitor_dpi'] == [96, 96] and on_secondary(before), before
                assert before['native']['body']['rect'][3] == 751, before
                case['before_resource'] = before
                resource(192, case)
                try:
                    pending = wait_for(app, inbox, case,
                                       lambda row: row['effective_monitor_dpi'] == [192, 192],
                                       'new effective DPI visible while window thread does not pump')
                    assert pending['held'] and pending['pump_rounds'] == held['pump_rounds'], pending
                    assert pending['native']['body']['rect'][3] == 751 and on_secondary(pending), pending
                except Exception as error:
                    case['status'] = 'not_constructed'
                    raise AssertionError('Resource publication did not establish a pending-DPI gate') from error
                case['after_resource'] = pending
                pending = stable_native(app, inbox, case)
                assert pending['held'] and pending['pump_rounds'] == held['pump_rounds'], pending
                assert pending['effective_monitor_dpi'] == [192, 192] and on_secondary(pending), pending
                assert pending['native']['body']['rect'][3] == 751, pending
                assert pending['native']['frame']['wm_state'] == 'Normal', pending
                assert all(value['map_state'] == 'IsViewable' for value in pending['native'].values()), pending
                case['construction_valid'] = True
                case['pending'] = pending
                baseline = pending['native']
                with connection(env) as display:
                    for xid in {pending['frame'], pending['body']}:
                        x.XSelectInput(display, xid, (1 << 17) | (1 << 22))
                    x.XSync(display, False)
                    events(display)
                    for action in ('refresh', 'region'):
                        record = dict(action=action, passed=False, events=[], samples=[])
                        case['actions'].append(record)
                        record['before'] = snapshot(app, inbox, case)
                        record['valid_before'] = same_native(record['before']['native'], baseline)
                        record['reply'] = snapshot(app, inbox, case, action)
                        record['samples'].append(record['reply']['native'])
                        deadline = time.monotonic() + .3
                        while time.monotonic() < deadline:
                            record['events'].extend(events(display))
                            record['samples'].append(native(pending))
                            time.sleep(.02)
                        record['events'].extend(events(display))
                        record['passed'] = (record['valid_before'] and record['reply']['held'] and
                                            record['reply']['pump_rounds'] == held['pump_rounds'] and
                                            all(same_native(value, baseline) for value in record['samples']) and
                                            not any(value['type'] in (17, 18) for value in record['events']))
                if order == 'resource-first':
                    layout(2.0, case)
                case['after_host_before_resume'] = snapshot(app, inbox, case)
                assert case['after_host_before_resume']['held'], case['after_host_before_resume']
                assert case['after_host_before_resume']['pump_rounds'] == held['pump_rounds']
                snapshot(app, inbox, case, 'resume')
                final = wait_for(app, inbox, case, lambda row: coherent(row, 192), 'final200 coherent geometry')
                vx, vy, vw, vh = final['virtual']
                left, top, right, bottom = final['rect']
                assert vx <= left < right <= vx + vw and vy <= top < bottom <= vy + vh, final
                case['final'] = final
                case['passed'] = all(value['passed'] for value in case['actions'])
                case['status'] = 'passed' if case['passed'] else 'failed'
            except Exception as error:
                case.setdefault('status', 'failed')
                case['error'] = repr(error)
                case['error_cause'] = repr(error.__cause__) if error.__cause__ else None
            finally:
                if app is not None and app.poll() is None:
                    try:
                        send(app, inbox, 'quit')
                        app.wait(timeout=8)
                    except Exception:
                        app.terminate()
                        app.wait(timeout=5)
                stop_server()
                if errors is not None:
                    errors.join(timeout=3)
                (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    finally:
        stop_server()
        bus.close_sync(None)
        shutil.rmtree(qa / 'prefix', ignore_errors=True)
report['passed'] = bool(report['cases']) and all(case['passed'] for case in report['cases'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(dict(bits=args.bits, passed=report['passed'],
                      cases=[{key: case[key] for key in ('order', 'status', 'construction_valid', 'passed')}
                             for case in report['cases']])), flush=True)
raise SystemExit(0 if report['passed'] else 1)
