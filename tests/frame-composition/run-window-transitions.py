"""Check explicit Win32 operations and compositor acknowledgements in a private desktop."""
from pathlib import Path
import os
import re
import subprocess
import sys
import time

from gi.repository import Gio, GLib
from isolated import desktop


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


def check_stack(env, frames, index):
    props = subprocess.check_output(['xprop', '-root', '_NET_CLIENT_LIST_STACKING', '_NET_ACTIVE_WINDOW'],
                                    env=env, text=True, timeout=5).splitlines()
    print(props, flush=True)
    stack, active = [[int(v, 16) for v in re.findall(r'0x[0-9a-f]+', line)] for line in props]
    assert [w for w in stack if w in frames] == (frames[::-1] if index % 2 else frames)
    assert active == [frames[1]]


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
                if not line.startswith('check '):
                    continue
                step = line.split()[1]
                if step.startswith('top'):
                    check_stack(env, frames, int(step[-1]))
                elif step == 'reaped':
                    check_reaped()
                else:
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
