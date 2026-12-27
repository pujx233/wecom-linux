"""Check explicit Win32 operations and compositor acknowledgements in a private desktop."""
import ctypes as C
from pathlib import Path
import os
import re
import subprocess
import sys
import time

from gi.repository import Gio, GLib
from isolated import desktop
from native_input import activate_window, connection, x


def change_scale(env, scale):
    address = env['DBUS_SESSION_BUS_ADDRESS']
    assert address == (qa / 'bus-address').read_text().strip() != os.environ.get('DBUS_SESSION_BUS_ADDRESS')
    bus = Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    service = 'org.gnome.Mutter.DisplayConfig'

    def call(method, params=None):
        return bus.call_sync(service, '/org/gnome/Mutter/DisplayConfig', service, method, params, None,
                             Gio.DBusCallFlags.NONE, 5000, None).unpack()
    try:
        serial, outputs, logical, _ = call('GetCurrentState')
        assert len(outputs) == 1 and logical[0][2] != scale
        spec, modes, _ = outputs[0]
        assert spec[0].startswith('Meta-')
        mode = next(m for m in modes if m[6].get('is-current'))
        layout = [(0, 0, scale, 0, True, [(spec[0], mode[0], {})])]
        call('ApplyMonitorsConfig', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})', (serial, 1, layout, {})))
        assert call('GetCurrentState')[2][0][2] == scale
    finally:
        bus.close_sync(None)


x.XTranslateCoordinates.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_int, C.c_int] + [C.c_void_p] * 3


def check_stack(env, frames, order, active, topmost, *geometry):
    body, *windows = frames
    labels = dict(zip(windows, 'ABC'))
    props = subprocess.check_output(['xprop', '-root', '_NET_CLIENT_LIST_STACKING', '_NET_ACTIVE_WINDOW'],
                                    env=env, text=True, timeout=5).splitlines()
    stack, focus = [[int(v, 16) for v in re.findall(r'0x[0-9a-f]+', line)] for line in props]
    actual = ''.join(labels[w] for w in reversed(stack) if w in labels)
    if len(windows) == 2:
        point, expected = (350, 350), order[0]
        state = subprocess.check_output(['xprop', '-id', str(windows[1]), '_NET_WM_STATE'],
                                        env=env, text=True, timeout=5)
        assert ('_NET_WM_STATE_ABOVE' in state) == bool(int(topmost)), state
    else:
        # A ends at y=570. Sample the overlap of B and C outside A.
        point, expected = (680, 610), order.replace('A', '')[0]
    with connection(env) as display:
        root = x.XDefaultRootWindow(display)
        dx, dy, child = C.c_int(), C.c_int(), C.c_ulong()
        assert x.XTranslateCoordinates(display, root, root, *point, C.byref(dx), C.byref(dy), C.byref(child))
        hit = labels.get(child.value, child.value)
    print('native', actual, 'focus', [labels.get(w) for w in focus], 'hit', hit, flush=True)
    assert actual == order and focus == [windows['ABC'.index(active)]], props
    assert hit == expected, (order, hit)
    info = subprocess.check_output(['xwininfo', '-id', str(body)], env=env, text=True, timeout=5)
    fields = ('Absolute upper-left X', 'Absolute upper-left Y', 'Width', 'Height')
    rect = [int(re.search(rf'{field}:\s+(-?\d+)', info)[1]) for field in fields]
    assert rect == list(map(int, geometry)), rect


def check_overlay_tools(env, edge, toolbar, panel):
    # The selector is full-screen. It must not cover either tool after the secondary panel opens.
    with connection(env) as display:
        root = x.XDefaultRootWindow(display)
        dx, dy, child = C.c_int(), C.c_int(), C.c_ulong()
        for y, window in ((750, toolbar), (880, panel)):
            assert x.XTranslateCoordinates(display, root, root, int(edge) + 340, y,
                                            C.byref(dx), C.byref(dy), C.byref(child))
            assert child.value == int(window, 16), (y, hex(child.value), window)


def check_reaped():
    # The Win32 caller stays alive at the checkpoint, even after the final failed request.
    pids = (qa / 'helper.pids').read_text().splitlines()
    assert len(set(pids)) == len(pids) == 5
    for _ in range(100):
        left = [pid for pid in pids if Path('/proc', pid).exists()]
        if not left:
            return
        time.sleep(.03)
    raise AssertionError({pid: Path('/proc', pid, 'stat').read_text().split()[2] for pid in left})


def run(name, env):
    frames = []
    with subprocess.Popen([wine, app, name], cwd=qa, env=env, stdout=subprocess.PIPE, text=True) as client:
        try:
            for line in client.stdout:
                print(line.rstrip(), flush=True)
                if line.startswith('frames '):
                    frames = [int(v, 16) for v in line.split()[1:]]
                elif line.startswith('activate '):
                    activate_window(env, frames[1 + 'ABC'.index(line.split()[1])])
                elif line.startswith('stack '):
                    check_stack(env, frames, *line.split()[1:])
                elif line.startswith('overlay-tools '):
                    check_overlay_tools(env, *line.split()[1:])
                if not line.startswith('check '):
                    continue
                step = line.split()[1]
                if step == 'reaped':
                    check_reaped()
                elif name == 'scale':
                    change_scale(env, float(step[-3:]) / 100)
                (qa / step).touch()
            assert client.wait(timeout=10) == 0, name
        finally:
            if client.poll() is None:
                client.kill()


qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine = qa / 'wine/bin/wine'
app = qa / 'fixture.exe'
case = sys.argv[1]
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Werror', Path(__file__).with_name('window-transitions.c'),
                '-o', app, '-lgdi32', '-luser32'], check=True)
with desktop(qa, second_monitor='2560x1440' if case == 'placement' else None) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'), WINEDEBUG='-all',
               WINE_X11_OWNED_FRAME='1', WINE_WECOM_FIRST_PRESENT_ARGB='1',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    if case == 'stack':
        run('stack', env)
    elif case == 'placement':
        env['WINE_X11_CENTER_ANCHOR_CLASSES'] = 'WeWorkWindow'
        for name, exe in [('meeting', app.name), ('other', 'different.exe')]:
            run(name, env | {'WINE_X11_CENTER_CLASSES': exe + ':Qt5158QWindowIcon'})
        helper = qa / 'overlay.py'
        helper.write_text("""import os, socket, struct
with socket.socket(fileno=0) as sock:
    reply = int(os.environ['OVERLAY_REPLY'])
    while len(request := sock.recv(16, socket.MSG_WAITALL)) == 16:
        sock.sendall(bytes([reply]))
        if reply == 1:
            x, y, width, height = struct.unpack('=iiii', request)
            sock.sendall(bytes(width * height * 4))
        reply = 0  # Repeated reads in one burst do not open the portal again.
""")
        env.update(WINE_X11_OVERLAY_CLASSES='SnapshotWnd', WINE_X11_SCREENCAST=str(helper),
                   WINE_X11_OVERLAY_TOOL_CLASSES='WXworkWindow - SnapshotToolbarWindow;WXworkWindow')
        for action, status in [('cancel', 2), ('worker', 2), ('partial', 2), ('stale', 2), ('renew', 2),
                               ('failed', 0), ('revoked', 3), ('ready', 1), ('unrelated', 2)]:
            exe = 'different.exe' if action == 'unrelated' else app.name
            run('overlay-' + action, env | {'WINE_X11_OVERLAY_EXE': exe, 'OVERLAY_REPLY': str(status)})
        env.update(WINE_X11_SCREENCAST_TRACKER='Qt5158QWindowIcon:screen_share_tracker',
                   WINE_X11_SCREENCAST_TOOLBAR='Qt5158QWindowToolSaveBits:共享工具栏')
        for action, status in [('revoked', 3), ('cancel', 2), ('preview', 2), ('mismatch', 3),
                               ('owned', 3), ('duplicate', 3), ('failed', 0), ('unrelated', 3)]:
            exe = 'different.exe' if action == 'unrelated' else app.name
            run('share-' + action, env | {'WINE_X11_SCREENCAST_EXE': exe, 'OVERLAY_REPLY': str(status)})
    elif case == 'scale':
        for key in (r'HKCU\Control Panel\Desktop', r'HKCU\Software\Wine\Fonts'):
            subprocess.run([wine, 'reg', 'add', key, '/v', 'LogPixels', '/t', 'REG_DWORD', '/d', '192', '/f'],
                           env=env, check=True, timeout=30)
        subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
        run('scale', env)
    elif case == 'capture-deadline':
        # Exercise the production deadline and framing without accessing the user's portal.
        helper = qa / 'partial.py'
        helper.write_text(r"""import socket, struct, time
from pathlib import Path
calls = Path(__file__).with_suffix('.calls')
with socket.socket(fileno=0) as sock:
    first = not calls.exists()
    with calls.open('a') as log:
        print('partial' if first else 'full', file=log)
    if first:
        assert len(sock.recv(16, socket.MSG_WAITALL)) == 16
        time.sleep(12)
        sock.sendall(b'\x01\x33\x22')
        time.sleep(10)
        sock.sendall(b'\x11\x00')
        sock.settimeout(34)
        assert sock.recv(1) == b''
    else:
        for _ in range(2):
            x, y, width, height = struct.unpack('=iiii', sock.recv(16, socket.MSG_WAITALL))
            sock.sendall(b'\x01' + b'\x33\x22\x11\x00' * (width * height))
""")
        run(case, env | {'WINE_X11_SCREENCAST': str(helper)})
        assert helper.with_suffix('.calls').read_text().splitlines() == ['partial', 'full']
    elif case == 'capture':
        # Reproduce EOF before exit, without opening a portal on the host.
        helper = qa / 'helper.py'
        helper.write_text("""import os, socket, time
from pathlib import Path
with socket.socket(fileno=0) as sock:
    assert len(sock.recv(16, socket.MSG_WAITALL)) == 16
    with Path(__file__).with_suffix('.pids').open('a') as log:
        print(os.getpid(), file=log)
time.sleep(.1)
""")
        run('capture', env | {'WINE_X11_SCREENCAST': str(helper)})
    else:
        raise ValueError(case)
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
