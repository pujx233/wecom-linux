#!/usr/bin/env python3
"""Resize the native decoration with real pointer drags, without application hit-test assistance."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import threading
import time

from gi.repository import Gio, GLib
from PIL import Image
from fixture_maps import window_runtime
from isolated import desktop
from native_input import window_region
from screencast import recording

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--bits', type=int, choices=(32, 64), default=64)
parser.add_argument('--scale', type=float, default=1)
args = parser.parse_args()
qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine, server = qa / 'wine/bin/wine', qa / 'wine/bin/wineserver'
exe = qa / 'frame-resize-input.exe'
compiler = 'i686' if args.bits == 32 else 'x86_64'
subprocess.run([compiler + '-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                str(Path(__file__).with_name('frame-resize-input.c')), '-o', str(exe), '-lgdi32', '-luser32'],
               check=True)
resize_cases = (
    ('top-left', -1, -1, 13), ('top', 0, -1, 12), ('top-right', 1, -1, 14),
    ('right', 1, 0, 11), ('bottom-right', 1, 1, 17), ('bottom', 0, 1, 15),
    ('bottom-left', -1, 1, 16), ('left', -1, 0, 10),
    ('application-veto', 1, 0, 11), ('rounded-corner', 1, 1, 17),
    ('caption-left', -1, -1, 13), ('caption-right', 1, -1, 14),
    ('min-width', 1, -1, 14), ('min-height', -1, 1, 16))
expected_cases = {'client-click', 'caption-button', 'frame-attachment', 'frame-input-region',
                  'pointer-constraint', 'visual-shadow-pass-through'}
expected_cases.update(name for name, *_ in resize_cases)
report = {'bits': args.bits, 'scale': args.scale, 'host_desktop_used': False, 'cases': [],
          'styles_preserved': True, 'decoration_unhit': True}
x = C.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XDefaultRootWindow.argtypes = [C.c_void_p]
x.XDefaultRootWindow.restype = C.c_ulong
x.XGetGeometry.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7
x.XTranslateCoordinates.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_int, C.c_int] + [C.c_void_p] * 3
x.XFree.argtypes = [C.c_void_p]
x.XCloseDisplay.argtypes = [C.c_void_p]
x.XGrabPointer.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_uint, C.c_int, C.c_int,
                          C.c_ulong, C.c_ulong, C.c_ulong]
x.XUngrabPointer.argtypes = [C.c_void_p, C.c_ulong]
x.XSync.argtypes = [C.c_void_p, C.c_int]
x.XQueryTree.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 4
x.XQueryPointer.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7


def mask(rectangles, size):
    image = Image.new('1', size)
    for left, top, width, height in rectangles:
        image.paste(1, (left, top, left + width, top + height))
    return image


try:
    with desktop(qa, '3200x2000', fractional=args.scale != int(args.scale)) as env:
        bus = Gio.DBusConnection.new_for_address_sync(
            env['DBUS_SESSION_BUS_ADDRESS'],
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)

        def display_call(method, parameters=None):
            return bus.call_sync('org.gnome.Mutter.DisplayConfig', '/org/gnome/Mutter/DisplayConfig',
                                'org.gnome.Mutter.DisplayConfig', method, parameters, None,
                                Gio.DBusCallFlags.NONE, 5000, None).unpack()

        serial, monitors, _, _ = display_call('GetCurrentState')
        spec, modes, _ = monitors[0]
        mode = next(mode for mode in modes if mode[6].get('is-current'))
        factor = next(scale for scale in mode[5] if abs(scale - args.scale) < .01)
        display_call('ApplyMonitorsConfig', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})',
                     (serial, 1, [(0, 0, factor, 0, True, [(spec[0], mode[0], {})])], {})))
        env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(server),
                   WINEDEBUG=os.environ.get('QA_WINEDEBUG', '-all'),
                   WINE_X11_OWNED_FRAME='1',
                   WINE_X11_FRAME_ATTACHED_CLASSES='ResizeInputCaption;ResizeInputShadow',
                   WINE_X11_FRAME_DECORATION_CLASSES='ResizeInputShadow',
                   WINE_X11_FRAME_CAPTION_CLASSES='ResizeInputCaption',
                   WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
        saved = os.environ.get('XAUTHORITY')
        os.environ['XAUTHORITY'] = env['XAUTHORITY']
        display = x.XOpenDisplay(env['DISPLAY'].encode())
        if saved is None:
            os.environ.pop('XAUTHORITY')
        else:
            os.environ['XAUTHORITY'] = saved
        assert display
        root = x.XDefaultRootWindow(display)

        def geometry(window):
            parent, child = C.c_ulong(), C.c_ulong()
            px, py = C.c_int(), C.c_int()
            width, height, border, depth = [C.c_uint() for _ in range(4)]
            assert x.XGetGeometry(display, window, C.byref(parent), C.byref(px), C.byref(py),
                                  C.byref(width), C.byref(height), C.byref(border), C.byref(depth))
            assert x.XTranslateCoordinates(display, window, root, 0, 0,
                                           C.byref(px), C.byref(py), C.byref(child))
            return [px.value, py.value, width.value, height.value]

        def parent_window(window):
            tree_root, parent, children, child_count = C.c_ulong(), C.c_ulong(), C.c_void_p(), C.c_uint()
            assert x.XQueryTree(display, window, C.byref(tree_root), C.byref(parent),
                                C.byref(children), C.byref(child_count))
            x.XFree(children)
            return parent.value

        with (qa / 'fixture.log').open('w') as log, recording(
                qa, env, 'resize-input', interactive=True, monitor=spec[0]) as capture:
            app = subprocess.Popen([wine, exe], env=env, text=True, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=log, bufsize=1)
            lines = Queue()

            def read():
                for line in app.stdout:
                    lines.put(json.loads(line))
                lines.put({'exit': app.wait()})

            reader = threading.Thread(target=read, daemon=True)
            reader.start()

            def snapshot(command='s'):
                app.stdin.write(command + '\n')
                app.stdin.flush()
                event = lines.get(timeout=8)
                assert event.get('event') == 'state', event
                report['styles_preserved'] &= event['shadow_exstyle'] == event['expected_shadow_exstyle']
                report['decoration_unhit'] &= event['shadow_presses'] == 0
                return event

            def frame_margins(state):
                x, y, w, h = state['native_body']
                fx, fy, fw, fh = state['native_frame'] = geometry(state['frame'])
                return x - fx, y - fy, fx + fw - x - w, fy + fh - y - h

            def activate():
                state = snapshot('a')
                deadline = time.monotonic() + 3
                while True:
                    active = subprocess.check_output(['xprop', '-root', '_NET_ACTIVE_WINDOW'], env=env, text=True)
                    if active.split()[-1] == hex(state['frame']):
                        return
                    assert time.monotonic() < deadline, ('fixture activation not acknowledged', active)
                    time.sleep(.02)

            try:
                ready = lines.get(timeout=15)
                assert ready.get('event') == 'ready', ready
                modules = window_runtime(ready['frame'], env, qa / 'wine', exe.name)
                report['loaded_modules'] = {path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                            for path in modules if path.endswith(('/win32u.so', '/winex11.so'))}
                activate()
                time.sleep(.4)
                capture(qa / 'ready.png')
                with Image.open(qa / 'ready.png') as frame:
                    image_size = frame.size
                root_size = geometry(root)[2:]
                report['image_size'], report['x_root_size'] = image_size, root_size

                def pointer_position():
                    pointer_root, child = C.c_ulong(), C.c_ulong()
                    rx, ry, wx, wy, mask = C.c_int(), C.c_int(), C.c_int(), C.c_int(), C.c_uint()
                    assert x.XQueryPointer(display, root, C.byref(pointer_root), C.byref(child),
                                           C.byref(rx), C.byref(ry), C.byref(wx), C.byref(wy), C.byref(mask))
                    return [rx.value, ry.value], child.value

                def pointer(px, py, wait=True):
                    deadline = time.monotonic() + 2
                    while True:
                        capture.pointer(px * image_size[0] / root_size[0], py * image_size[1] / root_size[1])
                        if not wait:
                            return
                        time.sleep(.01)
                        position, target = pointer_position()
                        if abs(position[0] - px) <= 1 and abs(position[1] - py) <= 1:
                            return position, target
                        assert time.monotonic() < deadline, ('pointer motion not delivered', [px, py], position)

                def click(px, py):
                    pointer(px, py)
                    time.sleep(.08)
                    capture.button(True)
                    time.sleep(.08)
                    capture.button(False)
                    time.sleep(.08)

                before = snapshot()
                bx, by, bw, bh = geometry(before['body'])
                # Activate the fresh fixture before checking delivery to its content controls.
                click(bx + bw / 2, by + bh / 2)
                before = snapshot()
                click(bx + bw / 2, by + bh / 2)
                after = snapshot()
                report['cases'].append({'name': 'client-click', 'before': before, 'after': after,
                                        'passed': after['client_presses'] == before['client_presses'] + 1})
                caption_point = [bx + bw - 20, by + 14]
                click(*caption_point)
                after_caption = snapshot()
                report['cases'].append({'name': 'caption-button', 'after': after_caption,
                                        'expected_pointer': caption_point, 'pointer': pointer_position(),
                                        'passed': after_caption['caption_presses'] == after['caption_presses'] + 1})
                outer = geometry(before['frame'])
                region = window_region(display, before['frame'], 2)  # ShapeInput
                shadow_region = window_region(display, before['shadow'], 2)
                shadow_parent = parent_window(before['shadow'])
                caption_parent = parent_window(before['caption'])
                caption = geometry(before['caption'])
                report['cases'].append({'name': 'frame-attachment', 'shadow_parent': shadow_parent,
                                        'caption_parent': caption_parent, 'caption_geometry': caption,
                                        'frame': before['frame'], 'geometry': outer, 'shadow_input': shadow_region,
                                        'shadow_exstyle': before['shadow_exstyle'],
                                        'passed': shadow_parent == caption_parent == before['frame'] and
                                                  caption[:3] == [bx, by, bw] and
                                                  outer[2] > bw and outer[3] > bh and not shadow_region and
                                                  before['shadow_exstyle'] == before['expected_shadow_exstyle']})
                sx = bw / (before['rect'][2] - before['rect'][0])
                sy = bh / (before['rect'][3] - before['rect'][1])
                border_x, border_y = before['border'][0] * sx, before['border'][1] * sy
                expected_region = [bx - outer[0] - border_x, by - outer[1] - border_y,
                                   bw + 2 * border_x, bh + 2 * border_y]
                # The resize band is continuous around all four edges. A rounded corner
                # outside this band must still follow the body's exact native shape.
                left, top, width, height = map(round, expected_region)
                expected = mask([(left, top, width, height)], outer[2:])
                body = mask(window_region(display, before['body'], 0), (bw, bh))  # ShapeBounding
                # An inset rectangle also misses the window corners. Check the mask's own bounds.
                bounds = body.getbbox()
                assert bounds, 'empty body region'
                x0, y0, x1, y1 = bounds
                rounded = not any(body.getpixel((x, y)) for x in (x0, x1 - 1) for y in (y0, y1 - 1))
                dx, dy = round(border_x), round(border_y)
                interior = body.crop((dx, dy, bw - dx, bh - dy))
                expected.paste(interior, (bx - outer[0] + dx, by - outer[1] + dy))
                continuous = mask(region, outer[2:]) == expected
                report['cases'].append({'name': 'frame-input-region', 'rectangles': region,
                                        'expected': expected_region, 'body_bounds': bounds, 'rounded': rounded,
                                        'continuous': continuous, 'passed': rounded and continuous})
                if continuous:
                    pointer(bx - border_x / 2, by - border_y / 2)
                    time.sleep(.08)
                    grabbed = x.XGrabPointer(display, before['frame'], False, 0, 1, 1,
                                              before['frame'], 0, 0)
                    x.XSync(display, False)
                    x.XUngrabPointer(display, 0)
                    x.XSync(display, False)
                    report['cases'].append({'name': 'pointer-constraint', 'passed': grabbed == 0,
                                            'grab_status': grabbed})
                    # The grab masks motion at this corner. Leave it before testing a fresh hover.
                    pointer(bx + bw / 2, by + bh / 2)
                    time.sleep(.2)
                for name, horizontal, vertical, hit in resize_cases:
                    snapshot('r')
                    activate()
                    if name == 'application-veto':
                        snapshot('v')
                    constraint = {'min-width': 'w', 'min-height': 'h'}.get(name)
                    if constraint:
                        snapshot(constraint)
                    time.sleep(.2)
                    before = snapshot()
                    bx, by, bw, bh = before['native_body'] = geometry(before['body'])
                    px = bx + bw / 2
                    py = by + bh / 2
                    if horizontal:
                        px = bx - border_x / 2 if horizontal < 0 else bx + bw + border_x / 2
                    if vertical:
                        py = by - border_y / 2 if vertical < 0 else by + bh + border_y / 2
                    if name.startswith('caption-'):
                        px, py = (bx + 2 if horizontal < 0 else bx + bw - 3), by + 2
                    if name == 'rounded-corner':
                        px, py = bx + bw - 1, by + bh - 1
                    dx, dy = horizontal * 40, vertical * 30
                    if constraint:
                        dx, dy = -dx, -dy
                        margins = frame_margins(before)
                    pointer(px, py)
                    time.sleep(.08)
                    hover = snapshot()
                    hover_point, hover_target = pointer_position()
                    lifecycle = 0 if name == 'application-veto' else 1
                    capture.button(True)
                    held = []
                    try:
                        # Wait for SC_SIZE and, unless vetoed, WM_ENTERSIZEMOVE before the first motion.
                        deadline = time.monotonic() + 2
                        while True:
                            pressed = snapshot()
                            if (pressed['size_commands'] > before['size_commands'] and
                                    pressed['enters'] == before['enters'] + lifecycle):
                                break
                            assert time.monotonic() < deadline, (name, 'resize press not acknowledged', pressed)
                            time.sleep(.01)
                        for step in range(1, 11):
                            pointer(px + dx * step / 10, py + dy * step / 10, wait=False)
                            time.sleep(.025)
                        time.sleep(.1)
                        if constraint:
                            # Holding still at the limit must not generate more corrections.
                            held.append(snapshot())
                            time.sleep(.2)
                            held.append(snapshot())
                    finally:
                        capture.button(False)
                    time.sleep(.3)
                    after = snapshot()
                    after['native_body'] = geometry(after['body'])
                    after['native_caption'] = geometry(after['caption'])
                    expected = list(before['rect'])
                    if not lifecycle:
                        dx = dy = 0
                    if constraint == 'w':
                        dx = 0
                    if constraint == 'h':
                        dy = 0
                    if horizontal:
                        expected[0 if horizontal < 0 else 2] += dx * (before['rect'][2] - before['rect'][0]) / bw
                    if vertical:
                        expected[1 if vertical < 0 else 3] += dy * (before['rect'][3] - before['rect'][1]) / bh
                    settled = True
                    if constraint:
                        settled = (frame_margins(after) == margins and
                                   before['corrections'] < held[0]['corrections'] ==
                                   held[1]['corrections'] == after['corrections'] and
                                   all(state['button_down'] and state['rect'] == after['rect'] for state in held))
                    passed = (settled and after['native_caption'][:3] == after['native_body'][:3] and
                              all(abs(a - e) <= 3 for a, e in zip(after['rect'], expected)) and
                              after['enters'] == before['enters'] + lifecycle and
                              after['exits'] == before['exits'] + lifecycle and
                              after['nc_presses'] == before['nc_presses'] + 1 and
                              after['size_commands'] == before['size_commands'] + 1 and
                              after['pressed_size_commands'] == before['pressed_size_commands'] + 1 and
                              after['button_hit'] == hit and hover['cursor_hit'] == hit and not after['button_down'])
                    report['cases'].append({'name': name, 'before': before, 'after': after, 'hover': hover, 'held': held,
                                            'pressed': pressed, 'pointer': hover_point, 'pointer_target': hover_target,
                                            'expected': expected, 'passed': passed})
                # Clicking through the shadow activates and raises the backdrop; test it after resizing.
                activate()
                time.sleep(.2)
                before = snapshot()
                bx, by, bw, bh = geometry(before['body'])
                click(bx - 20 * sx, by + bh / 2)
                after = snapshot()
                report['cases'].append({'name': 'visual-shadow-pass-through', 'before': before, 'after': after,
                                        'passed': after['backdrop_presses'] == before['backdrop_presses'] + 1 and
                                                  after['size_commands'] == before['size_commands'] and
                                                  after['enters'] == before['enters']})
                capture(qa / 'after.png')
            finally:
                if app.poll() is None:
                    subprocess.run([server, '-k'], env=env, check=True, timeout=10)
                app.wait(timeout=10)
                reader.join(timeout=5)
                x.XCloseDisplay(display)
except Exception as error:
    report['error'] = repr(error)
finally:
    report['passed'] = ('error' not in report and {case['name'] for case in report['cases']} == expected_cases
                        and report['styles_preserved'] and report['decoration_unhit']
                        and all(case['passed'] for case in report['cases']))
    (qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
