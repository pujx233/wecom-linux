#!/usr/bin/env python3
"""Check native child clipping, caption alpha and position under repeated layered updates."""
import argparse
from contextlib import contextmanager, nullcontext
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from isolated import desktop

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--fixture', type=Path, help='Precompiled shape-clip.c for a container without MinGW')
parser.add_argument('--existing-niri', action='store_true', help='Use a marked private niri session already running')
parser.add_argument('--caption', action='store_true')
parser.add_argument('--mixed-dpi', action='store_true', help='Upload from a 96 DPI thread to a 120 DPI caption')
args = parser.parse_args()
if args.mixed_dpi and (not args.caption or args.existing_niri):
    parser.error('--mixed-dpi requires a private caption test')
runtime, qa = args.runtime.resolve(strict=True), args.output.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(runtime)
os.environ['WECOM_QA_ROOT'] = str(qa)
source = Path(__file__).with_name('shape-clip.c')
fixture = args.fixture.resolve(strict=True) if args.fixture else qa / 'shape-clip.exe'
if not args.fixture:
    compiler = 'i686-w64-mingw32-gcc' if args.mixed_dpi else 'x86_64-w64-mingw32-gcc'
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(source),
                    '-o', str(fixture), '-luser32', '-lgdi32'], check=True)
report = {'host_desktop_used': False, 'account_data_used': False, 'phases': [],
          'driver_sha256': hashlib.sha256((runtime / 'lib/wine/x86_64-unix/winex11.so').read_bytes()).hexdigest(),
          'fixture_sha256': hashlib.sha256(fixture.read_bytes()).hexdigest(), 'existing_niri': args.existing_niri}
x = C.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XCloseDisplay.argtypes = [C.c_void_p]
x.XSelectInput.argtypes = [C.c_void_p, C.c_ulong, C.c_long]
x.XCheckTypedWindowEvent.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_void_p]
x.XSync.argtypes = [C.c_void_p, C.c_int]
x.XGetImage.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_ulong, C.c_int]
x.XGetImage.restype = C.c_void_p
x.XGetPixel.argtypes = [C.c_void_p, C.c_int, C.c_int]
x.XGetPixel.restype = C.c_ulong
x.XDestroyImage.argtypes = [C.c_void_p]
x.XTranslateCoordinates.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_int, C.c_int,
                                    C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_ulong)]


@contextmanager
def watch_damage(display, window):
    """Compare raw X11 drawing operations for uploads with identical shape and size."""
    damage = C.CDLL('libXdamage.so.1')
    damage.XDamageQueryExtension.argtypes = [C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_int)]
    damage.XDamageCreate.argtypes = [C.c_void_p, C.c_ulong, C.c_int]
    damage.XDamageCreate.restype = C.c_ulong
    damage.XDamageDestroy.argtypes = [C.c_void_p, C.c_ulong]
    base, error = C.c_int(), C.c_int()
    assert damage.XDamageQueryExtension(display, C.byref(base), C.byref(error))
    handle = damage.XDamageCreate(display, window, 0)  # XDamageReportRawRectangles

    def count():
        event = (C.c_long * 24)()
        x.XSync(display, False)
        total = 0
        while x.XCheckTypedWindowEvent(display, window, base.value, event):
            total += 1
        return total

    count()  # Discard the initial report for the existing drawable.
    try:
        yield count
    finally:
        damage.XDamageDestroy(display, handle)


if args.existing_niri:
    private = Path(os.environ['XDG_RUNTIME_DIR']).resolve()
    assert (private.parent / '.wecom-frame-qa').is_file() and qa.is_relative_to(private.parent)
    assert Path(os.environ['NIRI_SOCKET']).parent.resolve() == private
    subprocess.run(['niri', 'msg', '--json', 'focused-output'], check=True, stdout=subprocess.DEVNULL)
    context = nullcontext(os.environ | {'XAUTHORITY': os.environ.get('XAUTHORITY', '')})
else:
    context = desktop(qa)

with context as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
               WINEDEBUG='-all', WINE_X11_OWNED_FRAME='1',
               WINE_X11_FRAME_ATTACHED_CLASSES='PerryShadowWnd;TitleBarWindow',
               WINE_X11_FRAME_DECORATION_CLASSES='PerryShadowWnd',
               WINE_X11_FRAME_CAPTION_CLASSES='TitleBarWindow' if args.caption else '',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    if args.mixed_dpi:
        subprocess.run([str(runtime / 'bin/wine'), 'reg', 'add', r'HKCU\Control Panel\Desktop', '/v', 'LogPixels',
                        '/t', 'REG_DWORD', '/d', '120', '/f'], env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([env['WINESERVER'], '-k'], env=env, check=True, timeout=15)
        subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=15)
    saved = os.environ.get('XAUTHORITY')
    os.environ['XAUTHORITY'] = env['XAUTHORITY']
    display = x.XOpenDisplay(env['DISPLAY'].encode())
    if saved is None:
        os.environ.pop('XAUTHORITY')
    else:
        os.environ['XAUTHORITY'] = saved
    assert display

    def pixel(drawable, left, top):
        image = x.XGetImage(display, drawable, left, top, 1, 1, C.c_ulong(-1).value, 2)
        assert image
        value = x.XGetPixel(image, 0, 0)
        x.XDestroyImage(image)
        return value

    def origin(window, frame):
        left, top, child = C.c_int(), C.c_int(), C.c_ulong()
        assert x.XTranslateCoordinates(display, window, frame, 0, 0, C.byref(left), C.byref(top), C.byref(child))
        return [left.value, top.value]

    with (qa / 'wine.log').open('w') as log:
        command = [str(runtime / 'bin/wine'), str(fixture), 'caption' if args.caption else 'shape']
        app = subprocess.Popen(command, env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
        messages = queue.Queue()

        def read():
            for line in app.stdout:
                messages.put(json.loads(line))
            messages.put({'exit': app.wait()})

        threading.Thread(target=read, daemon=True).start()

        def advance(phase, layout=False):
            app.stdin.write(phase + '\n')
            app.stdin.flush()
            state = messages.get(timeout=10)
            assert state.get('phase') == phase and state['overlay'] == ready['overlay'], state
            assert state['size'] == [320, 32], state
            if not layout:
                assert state['frame'] == frame and state['offset'] == [0, 0], state
                assert not x.XCheckTypedWindowEvent(display, frame, 22, event), 'unexpected ConfigureNotify'
            return state

        def check_mixed_dpi():
            assert ready['dpi'] == 120 and ready['size'] == [320, 32] and ready['offset'] == [0, 0], ready
            app.stdin.write('mixed-dpi\n')
            app.stdin.flush()
            state = messages.get(timeout=10)
            assert state['phase'] == 'mixed-dpi', state
            left, top = origin(ready['body'], frame)
            corner = pixel(frame, left + 318, top + 30)
            edge = pixel(frame, left + 319, top + 30)
            passed = (not state['error'] and state['offset'] == [0, 0] and state['size'] == [320, 32] and
                      state['hit'] and corner == 0xffff0000 and edge == 0xff00ff00)
            report['phases'].append(dict(state, corner=corner, edge=edge, passed=passed))

        def check_owner_click(state):
            from screencast import recording
            x.XDefaultRootWindow.argtypes = [C.c_void_p]
            x.XDefaultRootWindow.restype = C.c_ulong
            left, top = origin(state['body'], x.XDefaultRootWindow(display))
            with recording(qa, env, 'owner-click', interactive=True) as capture:
                x.XQueryPointer.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7
                root, child = C.c_ulong(), C.c_ulong()
                rx, ry, dx, dy, mask = [C.c_int() for _ in range(5)]
                deadline = time.monotonic() + 3
                while True:
                    capture.pointer(left + 10, top + 12)
                    time.sleep(.03)
                    assert x.XQueryPointer(display, state['overlay'], C.byref(root), C.byref(child),
                                           C.byref(rx), C.byref(ry), C.byref(dx), C.byref(dy), C.byref(mask))
                    if (dx.value, dy.value) == (10, 12):
                        break
                    assert time.monotonic() < deadline, (dx.value, dy.value)
                capture.button(True)
                time.sleep(.08)
                capture.button(False)
                click = advance('click', layout=True)
            report['phases'].append(dict(phase='owner-click', click=click['click'],
                                         passed=bool(click['clicked'] and click['click'] == [10, 12])))

        def button_edges():
            # Sample both sides of each edge in the original 320-pixel layout.
            return [pixel(frame, 4 + start + dx, 12) for start in (292, 302, 312) for dx in (-1, 0, 3, 4)]

        def check_repaints():
            phases = [('blue', 0xff0000ff), ('green', 0xff00ff00), ('blue-again', 0xff0000ff)]
            if args.caption:
                phases.append(('body-only', 0xff00ff00))
            for phase, color in phases:
                state = advance(phase)
                # The body starts at (4, 4). Beyond the overlay shape the current body must show through.
                sample = {'phase': phase, 'border': pixel(frame, 2, 12), 'outside': pixel(frame, 110, 12),
                          'opaque': pixel(frame, 8, 12), 'body': pixel(frame, 80, 80)}
                sample['passed'] = (sample['border'] == 0 and sample['outside'] == sample['body'] == color and
                                    sample['opaque'] == 0xffff0000)
                if args.caption:
                    info = subprocess.check_output(['xwininfo', '-id', str(state['shadow']), '-stats'],
                                                   env=env, text=True)
                    sample.update(hidden='Map State: IsUnMapped' in info, background=pixel(frame, 42, 12),
                                  blended=pixel(frame, 72, 12), left_edge=[pixel(frame, x, 12) for x in (83, 84)],
                                  buttons=button_edges())
                    expected = 0xff807f00 if color == 0xff00ff00 else 0xff80007f
                    sample['passed'] &= (sample['hidden'] and sample['background'] == (color | 0x010101) and
                                         sample['blended'] == expected and sample['left_edge'] == [expected, color] and
                                         sample['buttons'] == [color, 0xffff0000, 0xffff0000, color] * 3)
                report['phases'].append(sample)

        def check_caption():
            # Keep the title mapped and change only the body region in both directions.
            for phase, expected in [('rounded', [0, 0]), ('rectangular', [0xffff0000, 0xff01ff01])]:
                advance(phase, layout=True)
                corners = [pixel(frame, x, 4) for x in (4, 323)]
                inside = [pixel(frame, x, 12) for x in (12, 42, 110)]
                passed = corners == expected and inside == [0xffff0000, 0xff01ff01, 0xff00ff00]
                report['phases'].append(dict(phase=phase, corners=corners, inside=inside, passed=passed))

            # The last source column (321) is outside the layout but maps to its last column (319).
            advance('dirty-edge')
            edge = [pixel(frame, x, 12) for x in (8, 319, 322, 323)]
            below = pixel(frame, 323, 13)
            passed = edge == [0xffff0000, 0xffff0000, 0xff00ff00, 0xff0000ff] and below == 0xff00ff00
            report['phases'].append(dict(phase='dirty-edge', edge=edge, below=below, passed=passed))
            # Restore the original shape before comparing damage from two equal-sized updates.
            advance('opaque')
            # A one-pixel update changes the constant alpha even outside the dirty rectangle.
            advance('fade')
            solid, mixed = pixel(frame, 8, 12), pixel(frame, 72, 12)
            report['phases'].append(dict(phase='fade', solid=solid, mixed=mixed,
                                         passed=(solid, mixed) == (0xff807f00, 0xff40bf00)))
            # The second upload changes both colour and alpha. It must not publish the old image first.
            with watch_damage(display, ready['overlay']) as count:
                advance('tint')
                tinted, control = pixel(frame, 14, 12), count()
                advance('opaque')
                opaque, combined = pixel(frame, 14, 12), count()
            passed = tinted == 0xff007f80 and opaque == 0xffff0000 and control == combined > 0
            report['phases'].append(dict(phase='combined', tinted=tinted, opaque=opaque, control=control,
                                         combined=combined, passed=passed))
            advance('failed')
            unchanged = pixel(frame, 8, 12)
            advance('fade')
            replay = pixel(frame, 8, 4)
            report['phases'].append(dict(phase='failed', before=unchanged, replay=replay,
                                         passed=unchanged == 0xffff0000 and replay == 0xff807f00))
            advance('clear-alpha')
            clear = pixel(frame, 8, 12)
            advance('restore-alpha')
            restored = pixel(frame, 8, 12)
            report['phases'].append(dict(phase='alpha-only', clear=clear, restored=restored,
                                         passed=clear == 0xff00ff00 and restored == 0xff807f00))
            advance('move')
            faded = pixel(frame, 8, 12)
            report['phases'].append(dict(phase='move', solid=faded, passed=faded == 0xff807f00))

            advance('body-only')
            color = pixel(frame, 80, 80)
            solid, mixed = pixel(frame, 8, 12), pixel(frame, 72, 12)
            report['phases'].append(dict(phase='faded-repaint', solid=solid, mixed=mixed, body=color,
                                         passed=(solid, mixed, color) == (0xff80007f, 0xff4000bf, 0xff0000ff)))
            # The last row used to contain red pixels. The new bitmap is one pixel smaller on each axis.
            state = advance('small')
            tip, edge, bottom = pixel(frame, 322, 34), pixel(frame, 323, 34), pixel(frame, 8, 35)
            passed = not state['error'] and tip == 0xffff0000 and edge == bottom == color
            report['phases'].append(dict(phase='small', error=state['error'], tip=tip, edge=edge,
                                         bottom=bottom, passed=passed))
            for phase, expected in [('remove-border', [0, 0]), ('restore-border', [4, 4]),
                                    ('fullscreen', [0, 0]), ('restore', [4, 4]), ('new-owner', [4, 4])]:
                state = advance(phase, layout=True)
                assert (state['frame'] != frame) == (phase == 'new-owner'), state
                if phase == 'fullscreen':
                    props = subprocess.check_output(['xprop', '-id', str(state['frame']), '_NET_WM_STATE'],
                                                    env=env, text=True)
                    assert '_NET_WM_STATE_FULLSCREEN' in props, props
                body = origin(state['body'], state['frame'])
                title = origin(state['overlay'], state['frame'])
                attached = state['owner_frame'] == state['frame']
                passed = attached and body == title == expected and state['offset'] == [0, 0] and state['hit']
                report['phases'].append(dict(phase=phase, body=body, title=title, attached=attached,
                                             offset=state['offset'], hit=state['hit'], passed=bool(passed)))
            if not args.existing_niri:
                check_owner_click(state)
            state = advance('resize-callback', layout=True)
            attached = origin(state['body'], state['frame']) == origin(state['overlay'], state['frame'])
            report['phases'].append(dict(phase='resize-callback', offset=state['offset'], hit=state['hit'],
                                         passed=bool(attached and state['offset'] == [0, 0] and state['hit'])))

        try:
            ready = messages.get(timeout=20)
            assert ready.get('phase') == 'ready', ready
            assert ready['frame'] != ready['body']
            frame = ready['frame']
            x.XSelectInput(display, frame, 1 << 17)  # StructureNotifyMask
            x.XSync(display, False)
            event = (C.c_long * 24)()
            if args.mixed_dpi:
                check_mixed_dpi()
            else:
                if args.caption:
                    solid, mixed = pixel(frame, 8, 12), pixel(frame, 72, 12)
                    buttons = button_edges()
                    passed = ((solid, mixed) == (0xff807f00, 0xff40bf00) and
                              buttons == [0xff00ff00, solid, solid, 0xff00ff00] * 3)
                    report['phases'].append(dict(phase='initial-alpha', solid=solid, mixed=mixed,
                                                 buttons=buttons, passed=passed))
                check_repaints()
                if args.caption:
                    check_caption()
        finally:
            if app.poll() is None:
                app.stdin.write('quit\n')
                app.stdin.flush()
                app.wait(timeout=10)
            stopped = subprocess.run([env['WINESERVER'], '-k'], env=env)
            assert stopped.returncode in (0, 1), stopped
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
            x.XCloseDisplay(display)
report['passed'] = all(phase['passed'] for phase in report['phases'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
