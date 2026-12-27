#!/usr/bin/env python3
"""Check caption and resize-border updates while a frame move is in progress."""
import argparse
from contextlib import contextmanager, nullcontext
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import threading
import time
from unittest.mock import patch

from fixture_maps import window_runtime
from isolated import desktop, processes
from native_input import child_windows
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.set_defaults(mode='external-move')
pending = parser.add_mutually_exclusive_group()
pending.add_argument('--pending-move', dest='mode', action='store_const', const='pending-move',
                     help='Stop the private WM during an app move')
pending.add_argument('--pending-resize', dest='mode', action='store_const', const='pending-resize',
                     help='Move the frame before a resize acknowledgement')
pending.add_argument('--drag-style', dest='mode', action='store_const', const='drag-style',
                     help='Remove the resize border in WM_ENTERSIZEMOVE')
parser.add_argument('--create-after-move', action='store_true', help='Create the caption after the owner moves')
args = parser.parse_args()
if args.mode in ('pending-resize', 'drag-style') and args.create_after_move:
    parser.error('Resize and drag-style tests require an existing caption')
qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
assert (qa / '.wecom-frame-qa').is_file()
source = Path(__file__).with_name('frame-move-race.c')
exe = qa / 'frame-move-race.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                '-o', str(exe), '-luser32'], check=True)
files = {'driver': qa / 'wine/lib/wine/x86_64-unix/winex11.so',
         'core': qa / 'wine/lib/wine/x86_64-unix/win32u.so', 'server': qa / 'wine/bin/wineserver',
         'fixture': source, 'runner': Path(__file__), 'exe': exe}
report = {'host_desktop_used': False, 'account_data_used': False, 'events': [], 'passed': False,
          'mode': args.mode, 'create_after_move': args.create_after_move,
          'before': {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()}}


@contextmanager
def pause_wm():
    private_wm = [pid for pid, argv in processes(qa) if argv and Path(os.fsdecode(argv[0])).name == 'gnome-shell']
    assert len(private_wm) == 1, private_wm
    pid = private_wm[0]
    os.kill(pid, signal.SIGSTOP)
    try:
        yield
    finally:
        os.kill(pid, signal.SIGCONT)


def move_frame(frame):
    x = C.CDLL('libX11.so.6')
    x.XOpenDisplay.argtypes = [C.c_char_p]
    x.XOpenDisplay.restype = C.c_void_p
    x.XMoveWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int]
    x.XSync.argtypes = [C.c_void_p, C.c_int]
    x.XCloseDisplay.argtypes = [C.c_void_p]
    with patch.dict(os.environ, XAUTHORITY=env['XAUTHORITY']):
        display = x.XOpenDisplay(env['DISPLAY'].encode())
    assert display
    try:
        x.XMoveWindow(display, frame, 496, 296)
        x.XSync(display, False)
    finally:
        x.XCloseDisplay(display)


def geometry(xid):
    output = subprocess.check_output(['xwininfo', '-stats', '-tree', '-id', str(xid)], env=env, text=True, timeout=3)
    rect = [int(re.search(pattern, output)[1]) for pattern in
            (r'Absolute upper-left X:\s+(-?\d+)', r'Absolute upper-left Y:\s+(-?\d+)',
             r'Width:\s+(\d+)', r'Height:\s+(\d+)')]
    return {'rect': rect, 'parent': int(re.search(r'Parent window id: (0x[0-9a-f]+)', output)[1], 16),
            'mapped': 'Map State: IsViewable' in output}


def check_layout(stage, state, x, y, width, title_width, border=4):
    snapshot = report[stage] = {role: geometry(state[role]) for role in ('frame', 'body', 'title') if state[role]}
    assert snapshot['frame']['rect'] == [x - border, y - border, width + 2 * border, 400 + 2 * border], snapshot
    assert snapshot['body']['rect'] == [x, y, width, 400], snapshot
    assert snapshot['body']['parent'] == state['frame'], snapshot
    assert all(window['mapped'] for window in snapshot.values()), snapshot
    if state['title']:
        assert state['frame'] == state['title_frame'] == snapshot['title']['parent'], snapshot
        assert snapshot['title']['rect'] == [x, y, title_width, 32], snapshot


def frame_extents(frame):
    output = subprocess.check_output(['xprop', '-id', str(frame), '_GTK_FRAME_EXTENTS'], env=env, text=True, timeout=3)
    return [int(value) for value in output.partition('=')[2].split(',')]


def wait_frame(frame, expected):
    deadline = time.monotonic() + 3
    while True:
        window = geometry(frame)
        if window['mapped'] and window['rect'] == expected:
            return
        if time.monotonic() >= deadline:
            report['extents'] = frame_extents(frame)
            raise AssertionError((expected, window))
        time.sleep(.02)


with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all,+x11drv,+cursor' if args.mode == 'drag-style' else '-all,+x11drv',
               WINE_X11_OWNED_FRAME='1',
               WINE_X11_FRAME_ATTACHED_CLASSES='MoveRaceTitle', WINE_X11_FRAME_CAPTION_CLASSES='MoveRaceTitle',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    with (qa / 'fixture.log').open('w') as log:
        options = ['drag-style'] if args.mode == 'drag-style' else ['defer-title'] if args.create_after_move else []
        app = subprocess.Popen([str(qa / 'wine/bin/wine'), str(exe), *options], env=env, text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        lines = queue.Queue()

        def read():
            for line in app.stdout:
                lines.put(json.loads(line))
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()

        def command(text):
            app.stdin.write(text + '\n')
            app.stdin.flush()

        def wait(stage):
            try:
                event = lines.get(timeout=10)
            except queue.Empty:
                raise TimeoutError('Fixture did not report ' + stage) from None
            report['events'].append(event)
            assert event and event['event'] == stage, (stage, event)
            return event

        def owner_state():
            command('owner-state')
            return wait('owner-state')

        def drag_style(state):
            frame = state['frame']
            with recording(qa, env, 'drag', interactive=True) as capture:
                # Press without motion so no geometry change can incidentally repair a stale border.
                deadline = time.monotonic() + 3
                while lines.empty():
                    capture.pointer(450, 400)
                    assert time.monotonic() < deadline, 'private pointer did not reach caption'
                    time.sleep(.05)
                wait('hovered')
                capture.button(True)
                try:
                    wait('pressed')
                    entered = wait('entered')
                    assert entered['owner'] == state['owner'], entered
                    thickframe = 0x40000
                    assert state['style'] & thickframe and entered['style'] == state['style'] & ~thickframe, entered
                    check_layout('during_drag', entered, 200, 200, 500, 500)
                finally:
                    capture.button(False)
                wait('exited')
                after = owner_state()
                assert after['style'] == entered['style'] and after['owner'] == state['owner'], after
                assert after['frame'] == frame and after['title'] == state['title'], after
                assert after['title_rect'] == state['title_rect'], after
                wait_frame(frame, [200, 200, 500, 400])
                check_layout('settled', after, 200, 200, 500, 500, border=0)

        def move_race(state):
            frame = state['frame']
            width = 600 if args.mode == 'pending-resize' else 500
            pending_move = args.mode == 'pending-move'

            def update_title(paused, x, y):
                command('create' if args.create_after_move else 'resize' if args.mode == 'pending-resize' else 'move')
                moved = wait('ready' if args.create_after_move else 'moved')
                assert moved['frame'] == frame and moved['owner'] == paused['owner'], moved
                assert moved['title'] and (args.create_after_move or moved['title'] == state['title']), moved
                assert moved['title_rect'] == [500, 300, 500 + width, 332], moved
                # Only the owner can commit a new native caption width.
                check_layout('paused_snapshot', moved, x, y, width, 500)
                return moved

            # For a pending app move the caption arrives first. For a resize the WM moves the frame first.
            action = {'pending-resize': 'resize-owner', 'pending-move': 'move-owner', 'external-move': 'pause'}
            with pause_wm() if args.mode != 'external-move' else nullcontext():
                command(action[args.mode])
                paused = wait('paused')
                left, top = (500, 300) if pending_move else (200, 200)
                assert paused['owner'] == [left, top, left + width, top + 400], paused
                assert geometry(frame) == report['initial']['frame'], 'WM applied a request before the barrier'
                if pending_move:
                    moved = update_title(paused, 200, 200)
                else:
                    move_frame(frame)
            wait_frame(frame, [496, 296, width + 8, 408])
            if pending_move:
                check_layout('wm_applied', moved, 500, 300, width, 500)
            else:
                moved = update_title(paused, 500, 300)
            command('resume')
            resumed = wait('resumed')
            assert resumed['owner'] == paused['owner'], resumed
            deadline = time.monotonic() + 3
            while True:
                state = owner_state()
                if state['owner'] == [500, 300, 500 + width, 700]:
                    command('title-state')
                    state = wait('title-state')
                    if state['title_rect'] == moved['title_rect']:
                        break
                assert time.monotonic() < deadline, state
                time.sleep(.02)
            assert state['owner'] == [500, 300, 500 + width, 700], state
            assert state['frame'] == frame and state['title'] == moved['title'], state
            check_layout('settled', state, 500, 300, width, width)

        def resize_and_raise():
            report['stack'] = {}

            def check_stack(stage, width, raised):
                # The posted query follows any layout already queued on the owner thread.
                state = owner_state()
                stack = report['stack'][stage] = child_windows(env, state['frame'])
                check_layout(stage, state, 500, 300, 600, width)
                assert geometry(state['peer'])['rect'][2] == (100 if stage == 'before_raise' else 102)
                assert (stack.index(state['title']) > stack.index(state['peer'])) == raised, stack

            command('lower')
            wait('lowered')
            check_stack('before_raise', 600, raised=False)
            command('raise')
            resizing = wait('resizing')
            assert resizing['title_rect'] == [500, 300, 920, 332], resizing
            check_stack('during_raise', 600, raised=False)
            command('resume')
            moved = wait('moved')
            assert moved['title_rect'] == [500, 300, 960, 332], moved
            check_stack('after_raise', 460, raised=True)
            command('lower')
            wait('lowered')
            check_stack('stack_only', 460, raised=False)

        try:
            state = wait('owner-ready' if args.create_after_move else 'ready')
            frame = state['frame']
            wait_frame(frame, [196, 196, 508, 408])
            report['loaded_modules'] = window_runtime(frame, env, qa / 'wine', exe.name)
            assert state['owner'] == [200, 200, 700, 600], state
            assert bool(state['title']) == (not args.create_after_move), state
            check_layout('initial', state, 200, 200, 500, 500)
            if args.mode == 'drag-style':
                drag_style(state)
            else:
                move_race(state)
                if args.mode == 'pending-resize':
                    resize_and_raise()
            report['extents'] = frame_extents(frame)
            assert report['extents'] == [0 if args.mode == 'drag-style' else 4] * 4, report['extents']
            report['passed'] = True
        except Exception as error:
            report['error'] = str(error) or type(error).__name__
        finally:
            if app.poll() is None:
                try:
                    command('quit')
                    app.wait(timeout=5)
                except (BrokenPipeError, subprocess.TimeoutExpired):
                    if app.poll() is None:
                        app.kill()
                        app.wait(timeout=5)
            report['exit_code'] = app.returncode
            subprocess.run([env['WINESERVER'], '-k'], env=env, check=False, timeout=10)
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
report['after'] = {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()}
report['passed'] &= report['exit_code'] == 0 and report['before'] == report['after']
path = qa / 'result.json'
path.write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'report': str(path), 'passed': report['passed'], 'error': report.get('error')}))
raise SystemExit(0 if report['passed'] else 1)
