"""Check foreign GDI and GL child presentation across resizing and late frame attachment."""
import ctypes as C
import json
import os
from pathlib import Path
import select
import subprocess
import time

from isolated import desktop
from native_input import ClientMessage, Event, connection, damage_events, window_region, x


def wait_event(display, window, event_type, matches=None):
    deadline = time.monotonic() + 3
    event = Event()
    while time.monotonic() < deadline:
        if x.XCheckTypedWindowEvent(display, window, event_type, C.byref(event)):
            if matches is None or matches(event):
                return True
        else:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([x.XConnectionNumber(display)], [], [], remaining)[0]:
                return False
    return False


def sync_window_thread(display, window):
    # Moving the GL child can damage the old image before the owner composites the swap.
    # Let the owner process earlier X events while the renderer is still blocked.
    root = x.XDefaultRootWindow(display)
    x.XSelectInput(display, root, 1 << 19)  # SubstructureNotifyMask
    ping = x.XInternAtom(display, b'_NET_WM_PING', False)
    protocols = x.XInternAtom(display, b'WM_PROTOCOLS', False)
    serial = (time.monotonic_ns() // 1000000) & 0x7fffffff
    request = Event()
    request.client = ClientMessage(33, 0, True, display, window, protocols, 32,
                                   (C.c_long * 5)(ping, serial, window, 0, 0))
    assert x.XSendEvent(display, window, False, 0, C.byref(request))
    x.XSync(display, False)

    def reply(event):
        return event.client.message_type == protocols and list(event.client.data)[:3] == [ping, serial, window]

    assert wait_event(display, root, 33, reply), 'Window thread did not reply to _NET_WM_PING'


def wait_viewable(env, display, window, depth=32):
    # The WM may still be mapping the ancestor frame when ShowWindow returns.
    x.XSelectInput(display, window, 1 << 16)  # VisibilityChangeMask
    x.XSync(display, True)
    info = subprocess.check_output(['xwininfo', '-id', str(window), '-stats'],
                                   env=env | {'LC_ALL': 'C'}, timeout=3, text=True)
    assert f'Depth: {depth}' in info, info
    assert 'Map State: IsViewable' in info or wait_event(display, window, 15), info  # VisibilityNotify


def present(display, proc, window):
    # The renderer queues work on another X connection. Watch the last surface
    # that must change before releasing the renderer, then wait for its damage.
    with damage_events(display, window) as event_type:
        x.XSync(display, True)  # discard initial damage
        proc.stdin.write(b'\n')
        return wait_event(display, window, event_type)


def popup_pixels(display, window, column, *rows):
    # Read the native surface exactly once while the renderer is blocked.
    # GetPixel would lose alpha.
    top = min(rows)
    image = x.XGetImage(display, window, column, top, 1, max(rows) - top + 1, C.c_ulong(-1), 2)
    assert image
    try:
        return [x.XGetPixel(image, 0, row - top) for row in rows]
    finally:
        x.XDestroyImage(image)


def read_message(proc, mode, phase):
    assert select.select([proc.stdout], [], [], 15)[0], (mode, phase, 'no renderer response')
    return proc.stdout.readline().split()


def read_windows(proc, mode, phase):
    message = read_message(proc, mode, phase)
    assert message[:2] == [b'sample', phase.encode()], (mode, phase, message)
    body, frame, title = map(int, message[2:])
    assert body and frame, (mode, phase, message)
    return body, frame, title


MASK_MODES = ('gdi-mask', 'gdi-mask-steps')
STRIPE_MODES = ('gdi-right', 'gdi-bottom', *MASK_MODES)


def check_popup(env, mode):
    depth = 24 if mode.startswith('gdi') or mode == 'rgb' else 32
    with connection(env) as display, subprocess.Popen([wine, app, mode], env=env, stdin=subprocess.PIPE,
                                                      stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            background = 0xff0000
            if mode == 'gdi-right':
                # No class brush. Use the Win32 system colour reported by the test app.
                message = read_message(proc, mode, 'background')
                assert message[0] == b'background', message
                r, g, b = map(int, message[1:])
                background = (r << 16) | (g << 8) | b
                assert background != 0x202020, 'The edge marker must differ from COLOR_WINDOW'
            body, frame, title = read_windows(proc, mode, 'ready')
            wait_viewable(env, display, body, depth)
            if title:
                wait_viewable(env, display, title)
            sync_window_thread(display, frame)
            if mode in STRIPE_MODES:
                assert body != frame and title
                samples = check_stripes(display, proc, mode, body, frame, title, background)
            else:
                samples = check_frames(env, display, proc, mode, depth, body, frame, title)
            proc.stdin.write(b'\n')
        finally:
            proc.communicate(timeout=10)
        assert proc.returncode == 0, (mode, proc.returncode)
    return dict(samples=samples, passed=all(s['passed'] for s in samples.values()))


x.XGetGeometry.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7


def window_geometry(display, window):
    parent, left, top = C.c_ulong(), C.c_int(), C.c_int()
    width, height, border, depth = C.c_uint(), C.c_uint(), C.c_uint(), C.c_uint()
    assert x.XGetGeometry(display, window, C.byref(parent), C.byref(left), C.byref(top),
                          C.byref(width), C.byref(height), C.byref(border), C.byref(depth))
    return left.value, top.value, width.value, height.value


def sync_stripe_geometry(display, frame, body, phase, target):
    # The owner can answer a ping while the WM still clips the title to the previous frame size.
    # Subscribe before reading the size so a concurrent ConfigureNotify cannot be missed.
    x.XSelectInput(display, frame, 1 << 17)  # StructureNotifyMask

    def configured(event=None):
        return window_geometry(display, frame)[2:] == target

    if not configured():
        assert wait_event(display, frame, 22, configured), (phase, target, window_geometry(display, frame))
    sync_window_thread(display, frame)
    outer = window_geometry(display, frame)[2:]
    inner = window_geometry(display, body)
    # This fixed popup has no resize border. Its body fills the WM frame.
    assert outer == target and inner == (0, 0, *target), (phase, target, outer, inner)
    return dict(geometry=inner[2:], frame_size=outer)


def check_mask(display, body, phase, expected):
    shape = window_region(display, body, 0)  # ShapeBounding
    assert len(shape) > 1, (phase, shape)
    clip = max(x + w for x, y, w, h in shape), max(y + h for x, y, w, h in shape)
    assert clip == expected, (phase, shape)
    return clip


def title_pixel(rgb):
    # The premultiplied title bitmap contains (1, 1, 1, 1) at every pixel.
    def blend(channel):
        return 1 + (channel * 254 + 127) // 255
    return 0xff000000 | sum(blend((rgb >> shift) & 255) << shift for shift in (16, 8, 0))


def stripe_stages(mode, body, title):
    # Each row names the expected damage source, drawable size and visible bounds.
    old, middle, full = (260, 180), (400, 260), (540, 400)
    yield 'red', title, old, old
    if mode in MASK_MODES:
        yield 'partial', None, middle, old
        yield 'masked', None, full, old
        if mode == 'gdi-mask-steps':
            yield 'intermediate', None, full, middle
            yield 'marked', body, full, middle
        yield 'revealed', None, full, full
    else:
        yield 'expanded', None, full, full
    yield 'black', body if mode == 'gdi-bottom' else title, full, full
    yield 'green', title if mode == 'gdi-bottom' else body, full, full
    yield 'blue', title, full, full


def stripe_pixel(mode, phase, background, x, y):
    # Check the last application write at this point, including the overlapping corner.
    if phase == 'blue':
        return 0x0000ff
    right, bottom = x >= 260, y >= 180
    first, second = (bottom, right) if mode == 'gdi-bottom' else (right, bottom)
    if phase == 'green' and second:
        return 0x00ff00
    if phase in ('black', 'green') and first:
        return 0
    if mode in MASK_MODES and (x, y) == (120, 100):
        return 0xffff00
    if mode == 'gdi-mask-steps' and phase in ('marked', 'revealed') and (x, y) == (320, 100):
        return 0x00ffff
    return background


def check_stripes(display, proc, mode, body, frame, title, background):
    # Include a point in each growth increment. Row 20 lies under the title.
    grid = {(260, 180): ((120,), (20, 100)),
            (400, 260): ((120, 320), (20, 100, 220)),
            (540, 400): ((120, 320, 410), (20, 100, 220, 290))}
    samples = {}
    for phase, target, size, visible in stripe_stages(mode, body, title):
        damaged = None
        if target:
            damaged = present(display, proc, target)
        else:
            proc.stdin.write(b'\n')  # hold the renderer until the expanded body has been inspected
        assert read_windows(proc, mode, phase) == (body, frame, title)
        sizes = sync_stripe_geometry(display, frame, body, phase, size)
        if mode in MASK_MODES:
            sizes['clip'] = check_mask(display, body, phase, visible)
        columns, rows = grid[visible]
        under, *content = zip(*(popup_pixels(display, body, column, *rows) for column in columns))
        pixels = tuple(pixel for row in content for pixel in row)
        caption = tuple(popup_pixels(display, title, column, 20)[0] for column in columns)
        top = tuple(stripe_pixel(mode, phase, background, x, rows[0]) for x in columns)
        expected = tuple(stripe_pixel(mode, phase, background, x, y) for y in rows[1:] for x in columns)
        if mode == 'gdi-right':
            # Verify the original edge detail as well as the light right and bottom strips.
            pixels += tuple(popup_pixels(display, body, 259, 90))
            expected += (0x0000ff if phase == 'blue' else 0x202020,)
        blend = tuple(title_pixel(pixel) for pixel in top)
        passed = (pixels, under, caption) == (expected, top, blend) and damaged is not False
        samples[phase] = dict(body=list(map(hex, pixels)), expected=list(map(hex, expected)),
                              under_caption=list(map(hex, under)), caption=list(map(hex, caption)),
                              damaged=damaged, passed=passed, **sizes)
    return samples


def check_frames(env, display, proc, mode, depth, body, frame, title):
    gdi = mode in ('gdi', 'gdi-late')
    active = gdi or mode in ('active', 'rgb')
    column = 310 if gdi else 110  # inside the newly exposed strip
    phases = ['red', 'green', 'blue'] if active else ['red', 'attached', 'green', 'blue']
    if mode == 'late':
        phases += ['hidden', 'restored', 'yellow']
    colors = {'red': (0xffff0000, 0xffff0101), 'green': (0xff00ff00, 0xff01ff01),
              'blue': (0xff0000ff, 0xff0101ff), 'yellow': (0xffffff00, 0xffffff01)}
    samples = {}
    if gdi:
        proc.stdin.write(b'\n')
        assert read_windows(proc, mode, 'expanded') == (body, frame, title)
        sync_window_thread(display, frame)
    if mode == 'gdi-late':
        # The renderer obtains its first DC before activation reparents the body.
        assert body == frame and not title
        proc.stdin.write(b'\n')
        current, frame, title = read_windows(proc, mode, 'attached')
        assert current == body and frame != body and title
        wait_viewable(env, display, title)
        sync_window_thread(display, frame)
    for phase in phases:
        damaged = None
        if phase == 'hidden':
            x.XSelectInput(display, frame, 1 << 17)  # StructureNotifyMask
            x.XSync(display, True)
            proc.stdin.write(b'\n')
            assert wait_event(display, frame, 18), 'Frame was not hidden'  # UnmapNotify
        elif phase in colors:
            damaged = present(display, proc, title or body)
        else:
            proc.stdin.write(b'\n')  # attach or restore without another swap
        current = read_windows(proc, mode, phase)
        assert current[0] == body and (phase == 'attached' or current == (body, frame, title)), current
        body, frame, title = current
        if phase == 'hidden':
            continue
        if phase in ('attached', 'restored'):
            wait_viewable(env, display, body, depth)
            wait_viewable(env, display, title)
        sync_window_thread(display, frame)
        argb, under = popup_pixels(display, body, column, 110, 20)
        caption = popup_pixels(display, title, column, 20)[0] if title else None
        if phase == 'restored':
            # Before the next swap only the last frame or a discarded drawable is valid.
            blue, blend = colors['blue']
            passed = (argb, under, caption) in ((blue, blue, blend), (0, 0, 0x01010101))
        else:
            expected, blend = colors['red' if phase == 'attached' else phase]
            if depth == 24:
                expected &= 0xffffff
            unframed = phase == 'red' and not active
            passed = ((body == frame) == unframed and argb == under == expected
                      and caption == (None if unframed else blend))
        samples[phase] = dict(body=body, frame=frame, title=title, body_argb=hex(argb),
                              under_caption=hex(under), caption_argb=hex(caption) if title else None,
                              damaged=damaged, passed=passed and damaged is not False)
    if gdi:
        # Reusing the same DC to read the body must not composite the caption again.
        with damage_events(display, title) as event_type:
            x.XSync(display, True)
            proc.stdin.write(b'\n')
            assert read_windows(proc, mode, 'read') == (body, frame, title)
            sync_window_thread(display, frame)
            x.XSync(display, False)  # collect damage from the owner's separate GDI connection
            damaged = bool(x.XCheckTypedWindowEvent(display, title, event_type, C.byref(Event())))
            samples['read'] = dict(damaged=damaged, passed=not damaged)
        x.XSync(display, False)  # destroy the damage handle before the renderer exits
    return samples


qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine = qa / 'wine/bin/wine'
app = qa / 'foreign-gl.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                Path(__file__).with_name('foreign-gl.c'), '-o', app, '-lopengl32', '-lgdi32', '-luser32'],
               check=True)
with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    # The desktop bootstraps the prefix without the frame settings. Start the test
    # with its own X11 configuration, as a normal launch after wineboot would.
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
    popup_env = env | dict(WINE_X11_FIXED_TRANSIENT_ARGB='1', WINE_X11_OWNED_FRAME='1',
                           WINE_X11_FRAME_ATTACHED_CLASSES='TitleBarWindow',
                           WINE_X11_FRAME_CAPTION_CLASSES='TitleBarWindow')
    modes = ('late', 'active', 'move', 'rgb', 'gdi', *STRIPE_MODES)
    popups = {mode: check_popup(popup_env, mode) for mode in modes}
    popups['gdi-late'] = check_popup(popup_env | {'WINE_X11_FIXED_TRANSIENT_ARGB': '0'}, 'gdi-late')
    # The resize fixture needs the standard X11 desktop, without the popup settings.
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
    subprocess.run([wine, 'reg', 'add', r'HKCU\Software\Wine\X11 Driver', '/v', 'ClientSideGraphics',
                    '/t', 'REG_SZ', '/d', 'N', '/f'], env=env, check=True, timeout=90)
    frames = subprocess.check_output([wine, app], env=env, timeout=35, text=True).splitlines()
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)

# Each row contains the COLORREF inside the original bounds and at the far corner.
# In frame 1 only, the owner expands the child between glFinish and SwapBuffers.
expected = ['frame 0 ff ff', 'frame 1 ff00 ff00', 'frame 2 ff0000 ff0000']
result = {'expected': expected, 'observed': frames, 'popups': popups,
          'passed': frames == expected and all(case['passed'] for case in popups.values())}
(qa / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
if not result['passed']:
    raise SystemExit(f'Unexpected child presentation: {result}')
