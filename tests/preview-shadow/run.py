#!/usr/bin/env python3
"""Check passive decoration roles and actual input delivery without a window helper."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop
from native_input import input_region, child_windows, pointer_target
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
runtime, qa = args.runtime.resolve(), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(runtime, target_is_directory=True)
os.environ['WECOM_QA_ROOT'] = str(qa)
fixture = qa / 'policy.exe'
subprocess.run(['i686-w64-mingw32-gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                str(Path(__file__).with_name('policy.c')), '-o', str(fixture), '-luser32', '-lgdi32'], check=True)
report = {'host_desktop_used': False, 'account_used': False, 'cases': [], 'passed': False, 'pointer_moves': [],
          'runtime_sha256': {name: hashlib.sha256((runtime / 'lib/wine/x86_64-unix' / name).read_bytes()).hexdigest()
                             for name in ('win32u.so', 'winex11.so')}}
with desktop(qa, allow_eval=True) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'), WINEDEBUG='-all',
               WINE_X11_OWNED_FRAME='1',
               WINE_X11_FRAME_ATTACHED_CLASSES='PerryShadowWnd;InteractiveOverlay;PerryShadowWndExtra',
               WINE_X11_FRAME_DECORATION_CLASSES='PerryShadowWnd',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    bus = Gio.DBusConnection.new_for_address_sync(
        env['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    with (qa / 'fixture.log').open('w') as log, recording(qa, env, 'preview-input', interactive=True) as capture:
        app = subprocess.Popen([str(runtime / 'bin/wine'), str(fixture)], env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
        messages = queue.Queue()
        def read():
            for line in app.stdout:
                messages.put(json.loads(line))
        threading.Thread(target=read, daemon=True).start()

        def receive():
            return {entry['name']: entry for entry in messages.get(timeout=10)['windows']}

        def snapshot(command='s'):
            app.stdin.write(command + '\n')
            app.stdin.flush()
            return receive()

        def native_rect(window):
            text = subprocess.check_output(['xwininfo', '-id', str(window)], env=env, text=True)
            return [int(value) for value in re.findall(
                r'^  (?:Absolute upper-left [XY]|Width|Height):\s*(-?\d+)', text, re.M)]

        def mapped(window):
            text = subprocess.check_output(['xwininfo', '-id', str(window)], env=env, text=True)
            return re.search(r'^  Map State:\s*IsViewable$', text, re.M) is not None

        def compositor_state(window):
            script = """(() => {
                const actor = global.get_window_actors().find(
                    a => parseInt(a.meta_window.get_description(), 16) === %d);
                return actor ? {mapped: actor.mapped, mapping: Main.wm._mapping.has(actor),
                                scale: [actor.scale_x, actor.scale_y]} : null;
            })()""" % window
            ok, state = bus.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell', 'Eval',
                                      GLib.Variant('(s)', (script,)), None,
                                      Gio.DBusCallFlags.NONE, 3000, None).unpack()
            assert ok, state
            return json.loads(state)

        def click(point, target):
            before = snapshot()
            deadline = time.monotonic() + 2
            move = {'expected': point, 'initial': pointer_target(env), 'attempts': 0}
            report['pointer_moves'].append(move)
            ready_target = None
            while True:
                capture.pointer(*point)
                move['attempts'] += 1
                entry = before[target]
                move['mapped'] = {name: mapped(entry[name]) for name in ('frame', 'body')}
                move['observed'] = pointer_target(env)
                move['expected_target'] = entry['frame']
                ready = (all(move['mapped'].values()) and move['observed']['point'] == point and
                         move['observed']['native_target'] == entry['frame'])
                if ready:
                    state = move['compositor'] = compositor_state(entry['frame'])
                    move['mapping_seen'] = move.get('mapping_seen', False) or bool(state and state['mapping'])
                    ready = state and state['mapped'] and not state['mapping'] and state['scale'] == [1, 1]
                if ready and ready_target == (entry['frame'], entry['body']):
                    break
                ready_target = (entry['frame'], entry['body']) if ready else None
                assert time.monotonic() < deadline, ('Input not established', move)
                time.sleep(.01)
                before = snapshot()
            capture.button(True)
            capture.button(False)
            deadline = time.monotonic() + 2
            while True:
                after = snapshot()
                if after[target]['presses'] > before[target]['presses'] or time.monotonic() >= deadline:
                    return before, after
                time.sleep(.02)

        def activate(name):
            state = snapshot('b' if name == 'preview' else 'n' if name == 'unowned' else 'a')
            if name == 'unowned':
                return
            expected = state['preview' if name == 'preview' else 'main']['frame']
            deadline = time.monotonic() + 3
            while True:
                active = subprocess.check_output(['xprop', '-root', '_NET_ACTIVE_WINDOW'], env=env, text=True)
                if active.split()[-1] == hex(expected):
                    return
                assert time.monotonic() < deadline, ('Fixture activation not acknowledged', active)
                snapshot()
                time.sleep(.02)

        def role_case(name, command, owner, passive):
            state = snapshot(command)
            deadline = time.monotonic() + 3
            while True:
                shadow = state['main-shadow']
                attached = (shadow['frame'] == state[owner]['frame'] if owner else
                            shadow['frame'] not in (state['main']['frame'], state['preview']['frame']))
                region = input_region(env, shadow['body'])
                settled = attached and (not region if passive else bool(region))
                if not passive:
                    rect = shadow['rect']
                    settled &= native_rect(shadow['body'])[:2] == rect[:2] and mapped(shadow['body'])
                if settled or time.monotonic() >= deadline:
                    break
                state = snapshot()
            report['cases'].append({'name': name, 'shadow': shadow, 'input_region': region,
                                    'passed': settled and mapped(shadow['body']) != passive and
                                              bool(shadow['margin_hit']) == (not passive) and
                                              shadow['exstyle'] == shadow['expected_exstyle'] and
                                              not shadow['exstyle'] & 0x20})
            return state

        try:
            receive()
            state = snapshot()
            for name, owner, passive in [('main-shadow', 'main', True), ('preview-shadow', 'preview', True),
                                         ('content', 'main', False), ('class-prefix', 'main', False),
                                         ('unowned', None, False)]:
                entry = state[name]
                region = input_region(env, entry['body'])
                attached = (entry['frame'] == state[owner]['frame'] if owner else
                            entry['frame'] not in (state['main']['frame'], state['preview']['frame']))
                report['cases'].append({'name': name + '-input-role', 'state': entry, 'input_region': region,
                                        'passed': attached and (not region if passive else bool(region)) and
                                                  mapped(entry['body']) != passive and
                                                  bool(entry['margin_hit']) == (not passive) and
                                                  entry['exstyle'] == entry['expected_exstyle'] and
                                                  not entry['exstyle'] & 0x20})
            for name, body, offset, target in [('main-shadow-click', 'main', (-20, 170), 'backdrop'),
                                                ('preview-shadow-click', 'preview', (-20, 110), 'backdrop'),
                                                ('client-click', 'main', (220, 170), 'main'),
                                                ('content-click', 'content', (60, 30), 'content'),
                                                ('class-prefix-click', 'class-prefix', (60, 30), 'class-prefix'),
                                                ('unowned-click', 'unowned', (60, 60), 'unowned')]:
                x, y, _, _ = native_rect(state[body]['body'])
                point = [x + offset[0], y + offset[1]]
                activate(body)
                click(point, target)  # Allow the first click to activate the private target.
                before, after = click(point, target)
                passed = after[target]['presses'] == before[target]['presses'] + 1
                passed &= all(after[key]['presses'] == before[key]['presses'] for key in before if key != target)
                report['cases'].append({'name': name, 'point': point, 'target': target,
                                        'before': before, 'after': after, 'passed': passed})
            for name, command in [('hide-decoration', 'h'), ('show-decoration', 'v'), ('paint-decoration', 'p')]:
                role_case(name, command, 'main', True)
            role_case('change-owner', 'o', 'preview', True)
            state = role_case('remove-owner', 'u', None, False)
            x, y, width, height = native_rect(state['main-shadow']['body'])
            point = [x + 20, y + height // 2]
            before, after = click(point, 'main-shadow')
            case = report['cases'][-1]
            case.update(click_target='main-shadow', before=before, after=after, pointer=pointer_target(env))
            case['passed'] &= after['main-shadow']['presses'] == before['main-shadow']['presses'] + 1
            case['passed'] &= all(after[key]['presses'] == before[key]['presses'] for key in before
                                  if key != 'main-shadow')
            state = role_case('restore-owner', 'r', 'main', True)
            activate('main')
            x, y, width, height = native_rect(state['main']['body'])
            before, after = click([x - 20, y + height // 2], 'backdrop')
            case = report['cases'][-1]
            case.update(click_target='backdrop', before=before, after=after, pointer=pointer_target(env))
            case['passed'] &= after['backdrop']['presses'] == before['backdrop']['presses'] + 1
            for name, command, target, passive in [('repeat-show-decoration', 'd', 'main-shadow', True),
                                                     ('repeat-show-content', 'c', 'content', False)]:
                state = snapshot(command)
                stack = child_windows(env, state['main']['frame'])
                index = stack.index(state[target]['body'])
                body_index = stack.index(state['main']['body'])
                entry = state[target]
                passed = (entry['repeat_shows'] == 2 and entry['repeat_positions'] >= 2 and
                          entry['rank'] < state['class-prefix']['rank'] and
                          (not mapped(entry['body']) if passive else mapped(entry['body']) and index > body_index) and
                          entry['exstyle'] == entry['expected_exstyle'])
                report['cases'].append({'name': name, 'state': state, 'native_stack': stack, 'passed': passed})
        except Exception as error:
            report['error'] = repr(error)
        finally:
            if app.poll() is None:
                app.stdin.write('q\n'); app.stdin.flush()
                app.wait(timeout=10)
            subprocess.run([env['WINESERVER'], '-k'], env=env, check=True)
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
            bus.close_sync(None)
report['passed'] = len(report['cases']) == 19 and 'error' not in report and all(c['passed'] for c in report['cases'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
