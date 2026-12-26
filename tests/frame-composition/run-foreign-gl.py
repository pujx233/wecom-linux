"""Check foreign GL child presentation across resizing and late frame attachment."""
import ctypes as C
import json
import os
from pathlib import Path
import select
import subprocess
import time

from isolated import desktop
from native_input import ClientMessage, Event, connection, x

x.XGetImage.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_ulong, C.c_int]
x.XGetImage.restype = C.c_void_p
x.XGetPixel.argtypes = [C.c_void_p, C.c_int, C.c_int]
x.XGetPixel.restype = C.c_ulong
x.XDestroyImage.argtypes = [C.c_void_p]
x.XSelectInput.argtypes = [C.c_void_p, C.c_ulong, C.c_long]
x.XSync.argtypes = [C.c_void_p, C.c_int]
x.XConnectionNumber.argtypes = [C.c_void_p]
x.XCheckTypedWindowEvent.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_void_p]
damage = C.CDLL('libXdamage.so.1')
damage.XDamageQueryExtension.argtypes = [C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_int)]
damage.XDamageCreate.argtypes = [C.c_void_p, C.c_ulong, C.c_int]
damage.XDamageCreate.restype = C.c_ulong
damage.XDamageDestroy.argtypes = [C.c_void_p, C.c_ulong]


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
    # VisibilityNotify only tells us that the server has mapped the window.
    # The owner must process the earlier MapNotify and Expose before sampling.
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

    assert wait_event(display, root, 33, reply), 'Window thread did not acknowledge the map'


def wait_viewable(env, display, window):
    # The WM may still be mapping the ancestor frame when ShowWindow returns.
    x.XSelectInput(display, window, 1 << 16)  # VisibilityChangeMask
    x.XSync(display, True)
    info = subprocess.check_output(['xwininfo', '-id', str(window), '-stats'],
                                   env=env | {'LC_ALL': 'C'}, timeout=3, text=True)
    assert 'Depth: 32' in info, info
    assert 'Map State: IsViewable' in info or wait_event(display, window, 15), info  # VisibilityNotify


def present(display, proc, window):
    # SwapBuffers queues work on another X connection. Watch the last surface
    # that must change before releasing the renderer, then wait for its damage.
    base, error = C.c_int(), C.c_int()
    assert damage.XDamageQueryExtension(display, C.byref(base), C.byref(error))
    handle = damage.XDamageCreate(display, window, 0)  # XDamageReportRawRectangles
    try:
        x.XSync(display, True)  # discard initial damage
        proc.stdin.write(b'\n')
        return wait_event(display, window, base.value)
    finally:
        damage.XDamageDestroy(display, handle)


def popup_pixels(display, window, *rows):
    # Read the native surface exactly once while the renderer is blocked.
    # GetPixel would lose alpha.
    top = min(rows)
    image = x.XGetImage(display, window, 110, top, 1, max(rows) - top + 1, C.c_ulong(-1), 2)
    assert image
    try:
        return [x.XGetPixel(image, 0, row - top) for row in rows]
    finally:
        x.XDestroyImage(image)


def read_windows(proc, mode, phase):
    assert select.select([proc.stdout], [], [], 15)[0], (mode, phase, 'no renderer response')
    message = proc.stdout.readline().split()
    assert message[:2] == [b'sample', phase.encode()], (mode, phase, message)
    body, frame, title = map(int, message[2:])
    assert body and frame, (mode, phase, message)
    return body, frame, title


def check_popup(env, mode):
    phases = ['red', 'green', 'blue'] if mode == 'active' else ['red', 'attached', 'green', 'blue']
    if mode == 'late':
        phases += ['hidden', 'restored', 'yellow']
    colors = {'red': (0xffff0000, 0xffff0101), 'green': (0xff00ff00, 0xff01ff01),
              'blue': (0xff0000ff, 0xff0101ff), 'yellow': (0xffffff00, 0xffffff01)}
    samples = {}
    with connection(env) as display, subprocess.Popen([wine, app, mode], env=env, stdin=subprocess.PIPE,
                                                      stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            body, frame, title = read_windows(proc, mode, 'ready')
            wait_viewable(env, display, body)
            if title:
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
                    wait_viewable(env, display, body)
                    wait_viewable(env, display, title)
                    sync_window_thread(display, frame)
                argb, under = popup_pixels(display, body, 110, 20)
                caption = popup_pixels(display, title, 20)[0] if title else None
                if phase == 'restored':
                    # Unmapping may discard contents. The old attachment snapshot must not return.
                    red, blend = colors['red']
                    passed = red not in (argb, under) and caption != blend
                else:
                    expected, blend = colors['red' if phase == 'attached' else phase]
                    unframed = phase == 'red' and mode != 'active'
                    passed = ((body == frame) == unframed and argb == under == expected
                              and caption == (None if unframed else blend))
                samples[phase] = dict(body=body, frame=frame, title=title, body_argb=hex(argb),
                                      under_caption=hex(under), caption_argb=hex(caption) if title else None,
                                      damaged=damaged, passed=passed and damaged is not False)
            proc.stdin.write(b'\n')
        finally:
            proc.communicate(timeout=10)
        assert proc.returncode == 0, (mode, proc.returncode)
    return dict(samples=samples, passed=all(s['passed'] for s in samples.values()))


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
    popups = {mode: check_popup(popup_env, mode) for mode in ('late', 'active', 'move')}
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
    raise SystemExit(f'Unexpected GL frame colors: {result}')
