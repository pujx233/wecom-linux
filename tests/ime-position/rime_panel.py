"""Read the visible GNOME panel, not just the XIM spot reported by Wine."""
import json
import subprocess
import time

from gi.repository import Gio, GLib
from private_keyboard import keyboard_input


def check_panel(qa, target):
    bus = Gio.DBusConnection.new_for_address_sync(
        (qa / 'bus-address').read_text().strip(),
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    script = """Main.layoutManager.uiGroup.get_children().filter(p => p._dummyCursor && p.visible)
                .map(p => [p.x, p.y, p._dummyCursor.x, p._dummyCursor.y])"""
    try:
        for _ in range(25):
            time.sleep(.08)
            ok, result = bus.call_sync('org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell', 'Eval',
                                       GLib.Variant('(s)', (script,)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
            assert ok, result
            panels = json.loads(result)
            if len(panels) == 1:
                x, y, cx, cy = panels[0]
                if x == cx and y == cy and (x >= 3200) == target:
                    print('panel and cursor', x, y, flush=True)
                    return
        raise AssertionError((target, panels))
    finally:
        bus.close_sync(None)


def cross_monitors(qa, env, wine, app):
    meta = json.loads((qa / 'desktop.json').read_text())
    assert meta['bus'] == env['DBUS_SESSION_BUS_ADDRESS'] and meta['runtime'] == str(qa / 'runtime')
    # A fresh profile builds its dictionaries asynchronously. IBus reports the
    # engine name before the schema can actually convert keystrokes.
    profile = qa / '.config/ibus/rime'
    profile.mkdir(exist_ok=True, parents=True)
    (profile / 'default.custom.yaml').write_text('patch:\n  schema_list:\n    - schema: luna_pinyin\n')
    env = env | {'XMODIFIERS': '@im=ibus', 'WINE_X11_XIM_MODIFIERS': '@im=wecom-qa'}
    if subprocess.run(['ibus', 'engine'], env=env, timeout=5).returncode:
        subprocess.run(['ibus-daemon', '-d', '--panel=disable'], env=env, timeout=5)
    for _ in range(15):
        subprocess.run(['ibus', 'engine', 'rime'], env=env, timeout=4)
        time.sleep(.25)
        if subprocess.run(['ibus', 'engine'], env=env, stdout=subprocess.PIPE, timeout=3).stdout.strip() == b'rime':
            break
    else:
        raise RuntimeError('Rime unavailable on the private IBus')
    frontend = subprocess.Popen(['/usr/libexec/ibus-x11', '--server-name', 'wecom-qa'],
                                env=env | {'GDK_BACKEND': 'x11'})
    try:
        for _ in range(50):
            servers = subprocess.check_output(['xprop', '-root', 'XIM_SERVERS'], env=env, timeout=3)
            if b'@server=wecom-qa' in servers:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('Private IBus X11 frontend did not register')
        with keyboard_input(qa, env, keycodes=True) as key, subprocess.Popen(
                [wine, app, 'rime'], env=env, cwd=qa, stdout=subprocess.PIPE, text=True) as proc:
            try:
                ready = proc.stdout.readline().split()
                assert len(ready) == 2 and ready[0] == 'ready' and frontend.poll() is None
                frame = '0x' + ready[1]
                for _ in range(200):
                    if (profile / 'user.yaml').exists() and 'last_build_time' in (profile / 'user.yaml').read_text():
                        break
                    time.sleep(.1)
                else:
                    raise RuntimeError('Private Rime profile did not finish initialization')
                subprocess.run(['ibus', 'engine', 'rime'], env=env, timeout=4)
                # Enter the input context before typing the word.
                key(29, True)
                key(29, False)
                time.sleep(.15)
                # Physical N I H A O. No input is allowed between the three panel observations.
                for code in (49, 23, 35, 30, 24):
                    key(code, True)
                    key(code, False)
                    time.sleep(.06)
                check_panel(qa, False)
                for x in (3920, 560) * 3:
                    subprocess.run(['wmctrl', '-ir', frame, '-e', f'0,{x},260,-1,-1'], env=env, check=True, timeout=5)
                    check_panel(qa, x >= 3200)
                key(57, True)
                key(57, False)
                output = proc.communicate(timeout=6)[0].splitlines()
                assert proc.returncode == 0 and output == ['char 4f60', 'char 597d'], output
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        frontend.terminate()
        frontend.wait(timeout=5)
