"""Keyboard events for the marked, isolated Mutter instance."""
from contextlib import contextmanager
import json
from pathlib import Path

from gi.repository import Gio, GLib


@contextmanager
def keyboard_input(qa, env, *, keycodes=False):
    metadata = json.loads((qa / 'desktop.json').read_text())
    assert env['DISPLAY'] == metadata['display'] and env['XDG_RUNTIME_DIR'] == metadata['runtime']
    assert env['DBUS_SESSION_BUS_ADDRESS'] == metadata['bus']
    assert Path(f"/proc/{metadata['xwayland_pid']}/stat").read_text().split()[21] == metadata['xwayland_start']
    connection = Gio.DBusConnection.new_for_address_sync(
        metadata['bus'], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    service = 'org.gnome.Mutter.RemoteDesktop'
    try:
        session = connection.call_sync(service, '/org/gnome/Mutter/RemoteDesktop', service, 'CreateSession',
                                       None, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]

        def call(method, parameters=None):
            return connection.call_sync(service, session, service + '.Session', method, parameters,
                                        None, Gio.DBusCallFlags.NONE, 5000, None)

        call('Start')
        try:
            def send_key(value, pressed):
                call('NotifyKeyboardKeycode' if keycodes else 'NotifyKeyboardKeysym', GLib.Variant('(ub)', (value, pressed)))

            yield send_key
        finally:
            call('Stop')
    finally:
        connection.close_sync(None)
