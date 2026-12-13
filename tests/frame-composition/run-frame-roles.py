"""Check declared decoration roles and independent topmost semantics on a private desktop."""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from PIL import Image
from isolated import desktop
from screencast import recording
from native_input import input_region, pointer_target

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--zero-size-only', action='store_true')
parser.add_argument('--bits', choices=('32', '64'), default='64')
parser.add_argument('--input-only', action='store_true')
args = parser.parse_args()
qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
assert not (qa / 'no-system-bus').exists()
name = 'frame-roles-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
compiler = 'i686-w64-mingw32-gcc' if args.bits == '32' else 'x86_64-w64-mingw32-gcc'
subprocess.run([compiler, '-O2', '-Wall', '-Wextra',
                str(Path(__file__).with_name('frame-roles.c')), '-o', str(qa / 'frame-roles.exe'),
                '-lgdi32', '-luser32'], check=True)
report = {'bits': args.bits, 'input_only': args.input_only, 'host_desktop_used': False,
          'account_data_used': False, 'cases': [], 'runtime': {}}
for module in ('winex11.so', 'win32u.so'):
    report['runtime'][module] = hashlib.sha256((qa / 'wine/lib/wine/x86_64-unix' / module).read_bytes()).hexdigest()
with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=' + str(qa / 'no-system-bus'),
               WINEDEBUG='-all,+x11drv', WINE_X11_OWNED_FRAME='1',
               WINE_X11_FRAME_ATTACHED_CLASSES='FrameRoleContent;FrameRoleDecoration',
               WINE_X11_FRAME_DECORATION_CLASSES='OtherDecoration;FrameRoleDecoration',
               WINE_WECOM_FIRST_PRESENT_ARGB='1', WINE_X11_FIXED_TRANSIENT_ARGB='1',
               WINE_X11_FIXED_TRANSIENT_UTILITY='1',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    with recording(qa, env, name, interactive=args.input_only) as capture, (qa / (name + '.log')).open('w') as log:
        command_line = [str(qa / 'wine/bin/wine'), str(qa / 'frame-roles.exe')]
        if args.input_only:
            command_line.append('input')
        def launch():
            process = subprocess.Popen(command_line, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=log, text=True)
            replies = queue.Queue()
            def read():
                for line in process.stdout:
                    replies.put(json.loads(line))
            threading.Thread(target=read, daemon=True).start()
            return process, replies
        app, lines = launch()
        def command(value):
            app.stdin.write(value + '\n'); app.stdin.flush()
        try:
            assert lines.get(timeout=15)['ready']
            time.sleep(.5)
            steps = [('content', ['content'], (0, 0, 255), True),
                     ('decoration', ['decoration'], (255, 255, 255), True),
                     ('initial-topmost', ['topmost', 'peer'], (0, 0, 255), False),
                     ('normal-content', ['plain'], (0, 0, 255), True),
                     ('promoted-topmost', ['promote', 'peer'], (0, 0, 255), False),
                     ('demoted-content', ['normal', 'peer'], (255, 0, 0), True)]
            if args.zero_size_only:
                steps = []
            if args.input_only:
                steps[4] = ('promoted-topmost', ['plain', 'promote', 'peer'], (0, 0, 255), False)
                steps[5] = ('demoted-content', ['plain', 'promote', 'peer', 'normal', 'peer'], (255, 0, 0), True)
            for step, (label, commands, expected, grouped) in enumerate(steps):
                if args.input_only and step:
                    command('quit')
                    app.wait(timeout=10)
                    app.stdin.close()
                    app, lines = launch()
                    assert lines.get(timeout=15)['ready']
                for value in commands:
                    command(value); time.sleep(.25)
                target = qa / (name + '-' + label + '.png')
                deadline = time.monotonic() + 3
                while True:
                    command('state'); state = lines.get(timeout=5)
                    capture(target)
                    pixel = Image.open(target).convert('RGB').getpixel((500, 400))
                    passed = pixel == expected and (state['frame'] == state['owner_frame']) == grouped
                    if passed or time.monotonic() > deadline: break
                    time.sleep(.1)
                case = dict(name=label, expected=expected, pixel=pixel, grouped=grouped, state=state, passed=passed,
                            process_pid=app.pid)
                if not grouped:
                    # Each independently managed surface must acknowledge its own synchronization requests.
                    counters = {}
                    for role in ('frame', 'owner_frame'):
                        prop = subprocess.check_output(['xprop', '-id', str(state[role]),
                                                        '_NET_WM_SYNC_REQUEST_COUNTER'], env=env, text=True)
                        counters[role] = [int(v) for v in re.findall(r'\d+', prop.partition('=')[2])]
                    case['sync_counters'] = counters
                    passed &= all(counters.values()) and set(counters['frame']).isdisjoint(counters['owner_frame'])
                    case['passed'] = passed
                if args.input_only:
                    command('activate-peer' if expected == (255, 0, 0) else 'activate')
                    active_frame = state['peer_frame'] if expected == (255, 0, 0) else state['owner_frame']
                    deadline = time.monotonic() + 3
                    while True:
                        active = subprocess.check_output(['xprop', '-root', '_NET_ACTIVE_WINDOW'], env=env, text=True)
                        if active.split()[-1] == hex(active_frame):
                            break
                        assert time.monotonic() < deadline, active
                        time.sleep(.02)
                    region = input_region(env, state['body'])
                    role_passed = (not region) if label == 'decoration' else bool(region)
                    role_passed &= state['exstyle'] == state['expected_exstyle'] and not state['exstyle'] & 0x20
                    key = ('owner_presses' if label == 'decoration' else
                           'peer_presses' if expected == (255, 0, 0) else 'content_presses')
                    command('state')
                    before_click = lines.get(timeout=5)
                    deadline = time.monotonic() + 2
                    move = {'expected': [500, 400], 'initial': pointer_target(env), 'attempts': 0}
                    while True:
                        capture.pointer(500, 400)
                        move['attempts'] += 1
                        move['observed'] = pointer_target(env)
                        if move['observed']['point'] == [500, 400]:
                            break
                        assert time.monotonic() < deadline, ('Input not established', move)
                        time.sleep(.01)
                    capture.button(True)
                    capture.button(False)
                    deadline = time.monotonic() + 2
                    while True:
                        command('state')
                        after_click = lines.get(timeout=5)
                        if after_click[key] == before_click[key] + 1 or time.monotonic() >= deadline:
                            break
                        time.sleep(.02)
                    role_passed &= after_click[key] == before_click[key] + 1
                    case.update(input_region=region, click_target=key, before_click=before_click,
                                after_click=after_click, pointer_move=move, passed=passed and role_passed)
                report['cases'].append(case)
            if not args.zero_size_only and not args.input_only:
                # Exact declarations, parent/owner identity and late attachment must remain independent of painting.
                lifecycle = [('undeclared-popup', ['undeclared'], 'independent'),
                             ('class-prefix-is-not-declared', ['prefix'], 'independent'),
                             ('true-child', ['child'], 'child'),
                             ('late-attachment', ['content'], 'owner'),
                             ('hidden-attachment', ['hide'], 'hidden'),
                             ('reshown-attachment', ['show'], 'owner'),
                             ('paint-only', ['paint'], 'owner'),
                             ('changed-owner', ['peer', 'reowner'], 'peer'),
                             ('owner-removed', ['unown'], 'unowned'),
                             ('destroyed-attachment', ['content', 'destroy'], 'destroyed'),
                             ('recreated-attachment', ['content'], 'owner')]
                owner_frame = state['owner_frame']
                for label, commands, role in lifecycle:
                    for value in commands:
                        command(value)
                        time.sleep(.25)
                    command('state')
                    state = lines.get(timeout=5)
                    passed = state['owner_frame'] == owner_frame
                    if role in ('owner', 'hidden'):
                        passed &= (state['frame'] == owner_frame and state['owner_relation'] == state['owner_hwnd']
                                   and state['parent_relation'] != state['owner_hwnd']
                                   and bool(state['visible']) == (role == 'owner'))
                    elif role == 'peer':
                        passed &= (state['frame'] == state['peer_frame']
                                   and state['owner_relation'] == state['peer_hwnd'])
                    elif role == 'child':
                        passed &= (state['style'] & 0x40000000 != 0 and not state['owner_relation']
                                   and state['parent_relation'] == state['owner_hwnd'])
                    elif role == 'destroyed':
                        passed &= not state['alive'] and not state['body']
                    else:
                        passed &= state['frame'] not in (0, owner_frame, state['peer_frame'])
                        passed &= state['owner_relation'] == (0 if role == 'unowned' else state['owner_hwnd'])
                    native_parent = None
                    if state['body'] and role != 'child':
                        tree = subprocess.check_output(['xwininfo', '-tree', '-id', str(state['body'])],
                                                       env=env, text=True)
                        native_parent = int(re.search(r'Parent window id:\s+(0x[0-9a-f]+)', tree)[1], 16)
                        if role in ('owner', 'hidden', 'peer'):
                            passed &= native_parent == state['frame']
                        else:
                            passed &= native_parent not in (owner_frame, state['peer_frame'])
                    report['cases'].append(dict(name=label, role=role, state=state,
                                               native_parent=native_parent, passed=bool(passed)))
                def native_window(xid):
                    query = subprocess.run(['xwininfo', '-tree', '-id', str(xid)], env=env,
                                           text=True, capture_output=True)
                    parent = re.search(r'Parent window id:\s+(0x[0-9a-f]+)', query.stdout)
                    return dict(xid=xid, alive=query.returncode == 0,
                                parent=int(parent[1], 16) if parent else None,
                                error=query.stderr.strip() if query.returncode else None)
                for kind, create in [('unmanaged', 'unmanaged'), ('attached', 'content')]:
                    command(create)
                    command('state')
                    before = lines.get(timeout=5)
                    native = native_window(before['body'])
                    if kind == 'unmanaged':
                        passed = (before['body'] != 0 and before['frame'] == before['body']
                                  and native['parent'] not in (before['owner_frame'], before['peer_frame']))
                    else:
                        passed = (before['body'] != 0 and before['frame'] == before['owner_frame']
                                  and native['parent'] == before['owner_frame'])
                    passed &= before['rect'] == [400, 300, 600, 500] and native['alive']
                    report['cases'].append(dict(name=kind + '-before-child', state=before,
                                               native=native, passed=bool(passed)))
                    command('childify')
                    command('state')
                    child = lines.get(timeout=5)
                    old_native = native_window(before['body'])
                    origin = child['owner_client_origin']
                    expected_child = [value + origin[index % 2] for index, value in enumerate(before['rect'])]
                    passed = (child['content_hwnd'] == before['content_hwnd'] and child['style'] & 0x40000000
                              and child['parent_relation'] == child['owner_hwnd'] and not child['body']
                              and not child['frame'] and not old_native['alive'] and child['rect'] == expected_child)
                    report['cases'].append(dict(name=kind + '-child-clears-native-properties', state=child,
                                               expected_rect=expected_child, old_native=old_native,
                                               passed=bool(passed)))
                    command('restore-top')
                    command('state')
                    state = lines.get(timeout=5)
                    body, frame = native_window(state['body']), native_window(state['frame'])
                    passed = (state['content_hwnd'] == before['content_hwnd'] and not state['style'] & 0x40000000
                              and state['owner_relation'] == state['owner_hwnd']
                              and state['parent_relation'] == state['desktop_hwnd']
                              and state['body'] != before['body'] and body['alive'] and frame['alive']
                              and state['rect'] == [400, 300, 600, 500])
                    if kind == 'unmanaged':
                        passed &= (state['frame'] == state['body']
                                   and body['parent'] not in (state['owner_frame'], state['peer_frame']))
                    else:
                        passed &= state['frame'] == owner_frame and body['parent'] == owner_frame
                    report['cases'].append(dict(name=kind + '-restored-top-properties', state=state,
                                               body=body, frame=frame, passed=bool(passed)))
                command('managed')
                command('state')
                before = lines.get(timeout=5)
                command('visual-rebuild')
                command('state')
                state = lines.get(timeout=5)
                body, frame = native_window(state['body']), native_window(state['frame'])
                old_native = native_window(before['body'])
                passed = (state['visual_ok'] and state['frame'] == before['frame']
                          and state['frame'] not in (0, state['body'], owner_frame) and frame['alive']
                          and state['body'] != before['body'] and body['alive'] and not old_native['alive']
                          and body['parent'] == state['frame'] and state['rect'] == before['rect'])
                report['cases'].append(dict(name='managed-visual-rebuild-keeps-frame', before=before, state=state,
                                           body=body, frame=frame, old_native=old_native, passed=bool(passed)))
            zero_steps = [] if args.input_only else [('zero-owned', 'zero', True, 0),
                                                ('zero-promoted', 'promote', False, 0),
                                                ('zero-demoted', 'normal', True, 0),
                                                ('zero-restored', 'resize', True, 200)]
            for label, value, grouped, size in zero_steps:
                command(value)
                time.sleep(.25)
                command('state')
                state = lines.get(timeout=5)
                native = {}
                for role in ('frame', 'body'):
                    geometry = subprocess.run(['xwininfo', '-id', str(state[role])], env=env,
                                              text=True, capture_output=True, check=True).stdout
                    native[role] = [int(re.search(r'Width:\s+(\d+)', geometry)[1]),
                                    int(re.search(r'Height:\s+(\d+)', geometry)[1])]
                width, height = native['frame']
                passed = (state['width'] == size and state['height'] == size and
                          (state['frame'] == state['owner_frame']) == grouped and
                          1 <= width <= 65535 and 1 <= height <= 65535 and
                          native['body'] == [max(1, size), max(1, size)])
                if not grouped:
                    passed = passed and (width, height) == (1, 1)
                case = dict(name=label, state=state, native_size=native, passed=passed)
                if size:
                    target = qa / (name + '-' + label + '.png')
                    capture(target)
                    case['pixel'] = Image.open(target).convert('RGB').getpixel((500, 400))
                    case['passed'] = passed and case['pixel'] == (0, 0, 255)
                report['cases'].append(case)
        except Exception as error:
            report['error'] = str(error) or type(error).__name__
            report['app_exit_code'] = app.poll()
        finally:
            if app.poll() is None:
                command('quit'); app.wait(timeout=10)
            try:
                app.stdin.close()
            except BrokenPipeError:
                pass
            subprocess.run([env['WINESERVER'], '-k'], env=env)
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
report['passed'] = bool(report['cases']) and 'error' not in report and all(case['passed'] for case in report['cases'])
path = qa / (name + '.json')
path.write_text(json.dumps(report, indent=2) + '\n')
print(path); print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
