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
from native_input import Rectangle, connection, damage_events, shape, window_region, x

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
x.XGetGeometry.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.POINTER(C.c_int), C.POINTER(C.c_int),
                           C.POINTER(C.c_uint), C.POINTER(C.c_uint), C.POINTER(C.c_uint), C.POINTER(C.c_uint)]
x.XTranslateCoordinates.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_int, C.c_int,
                                    C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_ulong)]


def event_counter(display, window, event_type, matches=None):
    def count():
        event = (C.c_long * 24)()
        x.XSync(display, False)
        total = 0
        while x.XCheckTypedWindowEvent(display, window, event_type, event):
            if matches is None or matches(event):
                total += 1
        return total

    return count


def watch_shape(display, window):
    shape.XShapeQueryExtension.argtypes = [C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_int)]
    shape.XShapeSelectInput.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong]
    base, error = C.c_int(), C.c_int()
    assert shape.XShapeQueryExtension(display, C.byref(base), C.byref(error))
    shape.XShapeSelectInput(display, window, 1)  # ShapeNotifyMask
    x.XSync(display, False)
    return event_counter(display, window, base.value)


class DamageNotify(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int), ('display', C.c_void_p),
                ('drawable', C.c_ulong), ('damage', C.c_ulong), ('level', C.c_int), ('more', C.c_int),
                ('timestamp', C.c_ulong), ('area', Rectangle), ('geometry', Rectangle)]


@contextmanager
def watch_damage(display, window, point=None):
    """Count raw drawing operations on the whole drawable or at one unchanged pixel."""

    def covers_point(event):
        area = DamageNotify.from_buffer(event).area
        return area.x <= point[0] < area.x + area.width and area.y <= point[1] < area.y + area.height

    with damage_events(display, window) as event_type:
        count = event_counter(display, window, event_type, covers_point if point else None)
        count()  # Discard the initial report for the existing drawable.
        yield count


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

    def pixel(drawable, left, top):
        image = x.XGetImage(display, drawable, left, top, 1, 1, C.c_ulong(-1).value, 2)
        assert image
        value = x.XGetPixel(image, 0, 0)
        x.XDestroyImage(image)
        return value

    def size(window):
        root, left, top = C.c_ulong(), C.c_int(), C.c_int()
        width, height, border, depth = C.c_uint(), C.c_uint(), C.c_uint(), C.c_uint()
        assert x.XGetGeometry(display, window, C.byref(root), C.byref(left), C.byref(top), C.byref(width),
                              C.byref(height), C.byref(border), C.byref(depth))
        return [width.value, height.value]

    def origin(window, frame):
        left, top, child = C.c_int(), C.c_int(), C.c_ulong()
        assert x.XTranslateCoordinates(display, window, frame, 0, 0, C.byref(left), C.byref(top), C.byref(child))
        return [left.value, top.value]

    def bounding_region(window):
        return window_region(display, window, 0)  # ShapeBounding

    def input_region(window):
        return window_region(display, window, 2)  # ShapeInput

    def contains(region, px, py):
        return any(x <= px < x + w and y <= py < y + h for x, y, w, h in region)

    def child_at(frame, left, top):
        # Query the topmost mapped child at a frame-local point without moving the pointer.
        dx, dy, child = C.c_int(), C.c_int(), C.c_ulong()
        assert x.XTranslateCoordinates(display, frame, frame, left, top, C.byref(dx), C.byref(dy), C.byref(child))
        return child.value

    with connection(env) as display, (qa / 'wine.log').open('w') as log:
        command = [str(runtime / 'bin/wine'), str(fixture), 'caption' if args.caption else 'shape']
        app = subprocess.Popen(command, env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
        messages = queue.Queue()

        def read():
            for line in app.stdout:
                messages.put(json.loads(line))
            messages.put({'exit': app.wait()})

        threading.Thread(target=read, daemon=True).start()

        def advance(phase, layout=False, expected_size=(320, 32)):
            app.stdin.write(phase + '\n')
            app.stdin.flush()
            state = messages.get(timeout=10)
            assert state.get('phase') == phase and state['overlay'] == ready['overlay'], state
            assert tuple(state['size']) == expected_size, state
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
            left, top = origin(state['body'], x.XDefaultRootWindow(display))
            with recording(qa, env, 'owner-click', interactive=True) as capture:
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

        def check_popup():
            for phase in ('popup-clipped', 'popup-empty', 'popup-restored'):
                state = messages.get(timeout=20)
                assert state.get('phase') == phase, state
                if phase == 'popup-clipped':
                    popup = state['body']
                bounds = bounding_region(popup)
                expected = [] if phase == 'popup-empty' else [[0, 0, 48, 64]]
                passed = state['unchanged'] and state['frame'] == state['body'] == popup and bounds == expected
                report['phases'].append(dict(state, bounding=bounds, passed=bool(passed)))
                app.stdin.write('next\n')
                app.stdin.flush()

        def check_body_border():
            for phase, border in [('body-initial', 4), ('body-remove', 0), ('body-shrink', 0), ('body-expand', 0),
                                  ('before-hide', 0), ('after-show', 0), ('body-restore', 4), ('body-unchanged', 4),
                                  ('resize-strip', 4), ('resize-restore', 4),
                                  ('disabled-clip', 4), ('reenabled-clip', 4)]:
                state = messages.get(timeout=20)
                assert state.get('phase') == phase and state['frame'] != state['body'], state
                offset = origin(state['body'], state['frame'])
                extents = subprocess.check_output(['xprop', '-id', str(state['frame']), '_GTK_FRAME_EXTENTS'],
                                                  env=env, text=True)
                margins = [int(n) for n in extents.partition('=')[2].split(',')]
                body_size, frame_size = size(state['body']), size(state['frame'])
                passed = (state['unchanged'] and offset == [border] * 2 and margins == [border] * 4 and
                          body_size == [320, 240] and frame_size == [length + 2 * border for length in body_size])
                if phase == 'body-initial':
                    frame_id, body_id = state['frame'], state['body']
                    count = watch_shape(display, frame_id)
                else:
                    state['frame_updates'] = count()
                    passed = passed and state['frame'] == frame_id and state['body'] == body_id
                    if phase == 'body-unchanged':
                        passed = passed and not state['frame_updates']
                if phase in ('resize-strip', 'disabled-clip', 'reenabled-clip'):
                    # Four pixels on either side of the body edge form the resize band.
                    region = input_region(frame_id)
                    hits = [contains(region, px, 124) for px in (0, 163, 164, 319, 320, 327)]
                    state.update(frame_input=region, hits=hits)
                    enabled = phase != 'disabled-clip'
                    passed = passed and hits == [enabled, True, False, False, enabled, enabled]
                elif border:
                    state['frame_input'] = input_region(frame_id)
                    passed = passed and state['frame_input'] == [[0, 0, *frame_size]]
                else:
                    position = origin(frame_id, x.XDefaultRootWindow(display))
                    if phase == 'body-remove':
                        initial_position = position
                    expected = [[0, 0, 160 if phase in ('body-shrink', 'before-hide') else 320, 240]]
                    state.update(position=position, bounding=bounding_region(state['body']),
                                 frame_input=input_region(frame_id))
                    passed = (passed and position == initial_position and
                              state['bounding'] == state['frame_input'] == expected)
                report['phases'].append(dict(state, offset=offset, margins=margins, body_size=body_size,
                                             frame_size=frame_size, passed=bool(passed)))
                app.stdin.write('next\n')
                app.stdin.flush()

        def check_borderless_caption():
            # No resize strip and no geometry change can hide stale title or frame input.
            advance('opaque', layout=True)
            for phase, width in [('borderless', 320), ('shrink', 160), ('repaint', 160), ('rectangular', 320)]:
                state = advance(phase, layout=True)
                position = origin(frame, x.XDefaultRootWindow(display))
                if phase == 'borderless':
                    initial = position
                bounds = bounding_region(state['body'])
                region = input_region(frame)
                # Left title strip and rightmost button both remain in the uploaded bitmap.
                colors = [pixel(frame, px, 12) for px in (10, 315)]
                hits = [child_at(frame, px, 12) == state['overlay'] for px in (10, 315)]
                aligned = origin(state['body'], frame) == origin(state['overlay'], frame) == state['offset'] == [0, 0]
                passed = (state['frame'] == state['owner_frame'] == frame and state['hit'] and aligned and
                          position == initial and size(frame) == size(state['body']) == [320, 240] and
                          bounds == region == [[0, 0, width, 240]] and hits == [True, width == 320] and
                          colors == [0xffff0000, 0xffff0000 if width == 320 else 0])
                report['phases'].append(dict(phase='caption-' + phase, position=position, bounding=bounds,
                                             frame_input=region, hits=hits, colors=colors, passed=bool(passed)))
            advance('restore-border', layout=True)

        def check_title_layout(phase, expected):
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

        def check_owner_shape(state, phase, clipped=False):
            current = state['frame']
            # Sample the left clip, an opaque pixel, a transparent hole and the faint right corner.
            points = [(4, 4), (9, 14), (14, 16), (114, 16), (323, 4)]
            colors = [pixel(current, *point) for point in points]
            hits = [child_at(current, *point) == state['overlay'] for point in points]
            empty = 0 in state['size']
            bounds = bounding_region(state['overlay'])
            blue, red = 0xff0000ff, 0xffff0000
            expected = [blue if clipped else red] * 2 + [red, blue, 0xff0101ff]
            passed = (state['owner_frame'] == current != frame and state['offset'] == [0, 0] and
                      bool(state['hit']) == bool(bounds) == (not empty) and
                      hits == ([False] * 5 if empty else [not clipped, not clipped, True, False, True]) and
                      colors == ([blue] * 5 if empty else expected))
            report['phases'].append(dict(phase=phase, size=state['size'], colors=colors, hits=hits,
                                         bounding=bounds, passed=bool(passed)))

        def check_title_restore():
            # Zero width crosses the surface allocation boundary. No new bitmap accompanies either resize.
            state = advance('empty-title', layout=True, expected_size=(0, 0))
            check_owner_shape(state, 'empty-title')
            check_owner_shape(advance('restore-title', layout=True), 'restore-title')

            # Height alone preserves the backing size. The explicit title region must survive independently.
            advance('opaque', layout=True)
            check_owner_shape(advance('clip-title', layout=True), 'clip-title', clipped=True)
            state = advance('flat-title', layout=True, expected_size=(320, 0))
            check_owner_shape(state, 'flat-title')
            check_owner_shape(advance('restore-title', layout=True), 'restore-clipped-title', clipped=True)
            check_owner_shape(advance('unclip-title', layout=True), 'unclip-title')

        def check_owner_changes():
            # Reparent a clipped title without changing its original mask. Recolour the new body blue.
            advance('body-only', layout=True)
            advance('opaque', layout=True)
            advance('rounded', layout=True)
            check_title_layout('new-owner', [4, 4])
            advance('tint', layout=True)
            advance('body-only', layout=True)
            state = advance('opaque', layout=True)
            check_owner_shape(state, 'rounded-to-new-owner')
            if not args.existing_niri:
                check_owner_click(state)

            # A detached title must recover both ends of the first row before any new upload.
            advance('rounded', layout=True)
            detached = advance('detach', layout=True)
            raw = bounding_region(detached['overlay'])
            corners = [contains(raw, px, 0) for px in (0, 319)]
            passed = detached['owner_frame'] != detached['frame'] and all(corners)
            report['phases'].append(dict(phase='detached-title', bounding=raw, passed=passed))
            advance('rectangular', layout=True)
            # Changing the detached window's opacity must survive the next attachment, before another upload.
            advance('tint', layout=True)
            state = advance('reattach', layout=True)
            sample = pixel(state['frame'], 8, 12)
            report['phases'].append(dict(phase='reattached-alpha', pixel=sample, passed=sample == 0xff80007f))
            state = advance('opaque', layout=True)
            check_owner_shape(state, 'reattached-title')

            advance('detach', layout=True)
            advance('clear-alpha', layout=True)
            state = advance('reattach', layout=True)
            sample = pixel(state['frame'], 8, 12)
            report['phases'].append(dict(phase='reattached-clear', pixel=sample, passed=sample == 0xff0000ff))
            advance('opaque', layout=True)

            # Attach while the body is narrower than the title. Growing the body does not upload a new mask.
            advance('detach', layout=True)
            advance('narrow-body', layout=True)
            state = advance('reattach', layout=True)
            clipped = bounding_region(state['overlay'])
            state = advance('wide-body', layout=True)
            sample = pixel(state['frame'], 319, 12)
            hit = child_at(state['frame'], 319, 12) == state['overlay']
            passed = contains(clipped, 295, 8) and not contains(clipped, 315, 8) and hit and sample == 0xffff0000
            report['phases'].append(dict(phase='expanded-body', clipped=clipped, pixel=sample, hit=hit, passed=passed))

        def check_hidden_title():
            # A second title attaches without uploading a bitmap. Only the body changes.
            def sample(phase, command, color, clipped=False):
                state = advance(command, layout=True)
                current, title = state['frame'], state['overlay']
                body = pixel(current, 80, 80)
                mixed = pixel(current, 72, 12)
                # The right button is inside the original title, outside the narrowed body.
                button = pixel(current, 319, 12)
                bounds = contains(bounding_region(title), 315, 8)
                hit = child_at(current, 319, 12) == title
                accepts = contains(input_region(current), 319, 12)
                expected = 0xff807f00 if color == 0xff00ff00 else 0xff80007f
                passed = (state['owner_frame'] == current and state['hit'] and body == color and mixed == expected and
                          button == (0 if clipped else 0xffff0000) and bounds == hit == accepts == (not clipped))
                report['phases'].append(dict(phase=phase, body=body, mixed=mixed, button=button,
                                             bounds=bounds, hit=hit, accepts=accepts, passed=bool(passed)))

            blue, green = 0xff0000ff, 0xff00ff00
            sample('peer-created', 'hidden-title', blue)
            sample('peer-repaint', 'body-only', green)
            sample('peer-clip', 'shrink', green, clipped=True)
            sample('peer-restore', 'rectangular', green)
            advance('destroy-hidden', layout=True)
            # A stale title can still match its original blue background.
            sample('peer-removed-blue', 'body-only', blue)
            sample('peer-removed-green', 'body-only', green)

        def check_caption():
            # Keep the title mapped and change only the body region in both directions.
            for phase, expected in [('rounded', [0, 0]), ('rectangular', [0xffff0000, 0xff01ff01])]:
                state = advance(phase, layout=True)
                corners = [pixel(frame, px, 4) for px in (4, 323)]
                inside = [pixel(frame, px, 12) for px in (12, 42, 110)]
                hits = [child_at(frame, px, 4) == state['overlay'] for px in (4, 323)]
                passed = (corners == expected and inside == [0xffff0000, 0xff01ff01, 0xff00ff00] and
                          hits == [phase == 'rectangular'] * 2 and state['hit'])
                report['phases'].append(dict(phase=phase, corners=corners, inside=inside, hits=hits,
                                             passed=bool(passed)))

            # The last source column (321) is outside the layout but maps to its last column (319).
            shape_count = watch_shape(display, ready['overlay'])
            before = child_at(frame, 323, 12)
            # New shape pixels may generate exposures. The distant left pixel must stay untouched.
            with watch_damage(display, ready['overlay'], point=(4, 8)) as count:
                advance('dirty-edge')
                after = child_at(frame, 323, 12)
                edge = [pixel(frame, x, 12) for x in (8, 319, 322, 323)]
                below, distant = pixel(frame, 323, 13), count()
                advance('opaque')
                full = count()
            passed = edge == [0xffff0000, 0xffff0000, 0xff00ff00, 0xff0000ff] and below == 0xff00ff00
            report['phases'].append(dict(phase='dirty-edge', edge=edge, below=below, hit=[before, after],
                                         distant=distant, full=full,
                                         passed=passed and before == ready['body'] and after == ready['overlay']
                                         and distant == 0 and full > 0))
            # A one-pixel update changes the constant alpha even outside the dirty rectangle.
            advance('fade')
            solid, mixed = pixel(frame, 8, 12), pixel(frame, 72, 12)
            report['phases'].append(dict(phase='fade', solid=solid, mixed=mixed,
                                         passed=(solid, mixed) == (0xff807f00, 0xff40bf00)))
            # The second upload changes both colour and alpha. It must not publish the old image first.
            # A single pixel must never be published as background and then as blended output.
            with watch_damage(display, ready['overlay'], point=(10, 8)) as count:
                shape_count()  # Drain the preceding alpha and mask changes.
                advance('tint')
                tint_updates = shape_count()
                tinted, control = pixel(frame, 14, 12), count()
                advance('opaque')
                opaque, combined = pixel(frame, 14, 12), count()
            passed = tinted == 0xff007f80 and opaque == 0xffff0000 and control == combined == 1
            report['phases'].append(dict(phase='combined', tinted=tinted, opaque=opaque, control=control,
                                         combined=combined, title_updates=tint_updates,
                                         passed=passed and not tint_updates))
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
                                    ('fullscreen', [0, 0]), ('restore', [4, 4])]:
                check_title_layout(phase, expected)
            check_borderless_caption()
            check_owner_changes()
            state = advance('resize-callback', layout=True)
            attached = origin(state['body'], state['frame']) == origin(state['overlay'], state['frame'])
            report['phases'].append(dict(phase='resize-callback', offset=state['offset'], hit=state['hit'],
                                         passed=bool(attached and state['offset'] == [0, 0] and state['hit'])))
            check_title_restore()
            check_hidden_title()

        try:
            if not args.caption:
                check_popup()
                check_body_border()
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
                else:
                    state = advance('worker-flush', layout=True)
                    region = input_region(state['frame'])
                    # The resize strip remains active beside the new color-key hole in the body.
                    hits = [contains(region, px, 84) for px in (0, 83, 84, 91, 92, 327)]
                    report['phases'].append(dict(phase='worker-flush', hits=hits,
                                                 passed=hits == [True, True, False, False, True, True]))
        finally:
            if app.poll() is None:
                app.stdin.write('quit\n')
                app.stdin.flush()
                app.wait(timeout=10)
            report['exit_code'] = app.returncode
            stopped = subprocess.run([env['WINESERVER'], '-k'], env=env)
            assert stopped.returncode in (0, 1), stopped
            subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
report['passed'] = report['exit_code'] == 0 and all(phase['passed'] for phase in report['phases'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
