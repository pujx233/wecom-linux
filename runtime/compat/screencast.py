#!/usr/bin/python3
"""Serve XWayland desktop reads over a private socket, using only user-selected monitors."""
import os
from pathlib import Path
import secrets
import socket
import struct
import sys
import select

try:
    import gi
    for module in ('Gst', 'GstApp', 'GstVideo'):
        gi.require_version(module, '1.0')
    from gi.repository import Gio, GLib, Gst, GstApp, GstVideo
    try:
        from gi.repository.GLibUnix import fd_source_new
    except ImportError:  # GLib before 2.84
        from gi.repository.GLib import unix_fd_source_new as fd_source_new
except (ImportError, ValueError) as error:
    # Keep the private socket alive so each GDI read does not spawn a failing helper.
    print(f'XWayland desktop capture unavailable: {error}', file=sys.stderr)
    Gst = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from display_geometry import x11_monitors

PORTAL = 'org.freedesktop.portal.Desktop'
DESKTOP = '/org/freedesktop/portal/desktop'
CAST = 'org.freedesktop.portal.ScreenCast'
REQUEST = 'org.freedesktop.portal.Request'
SESSION = 'org.freedesktop.portal.Session'
GEOMETRY = struct.Struct('=iiii')
IDLE_SECONDS = 2
FIRST_FRAME_TIMEOUT_MS = 5000
# Start can succeed while GNOME still composites the closing chooser. Count stream
# setup against this observed interval, as the portal has no animation-done signal.
CHOOSER_FADE_MS = 350


class PortalCancelled(PermissionError):
    """The user dismissed the portal prompt."""


def monitor_rect(monitors, properties):
    """Translate portal compositor coordinates into XRandR pixels. VideoCrop is frame-local."""
    if len(monitors) == 1:
        return tuple(monitors[0][k] for k in ('x', 'y', 'width', 'height'))
    if 'position' not in properties or 'size' not in properties:
        raise ValueError('The portal did not identify the selected output')
    x, y = properties['position']
    width, height = properties['size']
    if min(width, height) <= 0:
        raise ValueError('Invalid monitor size')
    matches = []
    for monitor in monitors:
        mx, my, mw, mh = (monitor[k] for k in ('x', 'y', 'width', 'height'))
        scale = mw / width
        if abs(height * scale - mh) <= 2 and abs(x * scale - mx) <= 2 and abs(y * scale - my) <= 2:
            matches.append((mx, my, mw, mh))
    if len(matches) != 1:
        raise ValueError('No unique XRandR output for the portal selection')
    return matches[0]


def video_info_from_caps(caps):
    if hasattr(GstVideo.VideoInfo, 'new_from_caps'):
        try:
            info = GstVideo.VideoInfo.new_from_caps(caps)
        except TypeError as exc:  # PyGObject reports a NULL constructor result as TypeError.
            raise ValueError('Invalid screen frame caps') from exc
        if info is not None:
            return info
    else:  # GStreamer 1.16 fills the instance and returns a boolean.
        info = GstVideo.VideoInfo()
        if info.from_caps(caps):
            return info
    raise ValueError('Invalid screen frame caps')


def frame_bytes(data, offset, stride, output, request):
    """Copy only the authorized intersection, leaving the rest of a multi-monitor bitmap black."""
    mx, my, mw, mh = output
    x, y, width, height = request
    if stride < mw * 4 or offset < 0 or offset + (mh - 1) * stride + mw * 4 > len(data):
        raise ValueError('Invalid BGRx plane')
    if request == output and stride == width * 4:
        return data[offset:offset + height * stride]
    left, top = max(x, mx), max(y, my)
    right, bottom = min(x + width, mx + mw), min(y + height, my + mh)
    if right <= left or bottom <= top:
        return None
    result = bytearray(width * height * 4)
    count = (right - left) * 4
    for row in range(top, bottom):
        src = offset + (row - my) * stride + (left - mx) * 4
        dst = ((row - y) * width + left - x) * 4
        result[dst:dst + count] = data[src:src + count]
    return result


class Capture:
    def __init__(self, bus, client=None):
        self.client = client
        self.bus = bus
        self.session = self.subscription = self.pipeline = self.fd = None
        self.sample = self.sink = self.output = None
        self.revoked = False
        self.present_after = 0
        self.streams = {}

    def close_object(self, path, interface):
        try:
            self.bus.call_sync(PORTAL, path, interface, 'Close', None, None, Gio.DBusCallFlags.NONE, 1500)
        except GLib.Error as error:
            if not error.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_METHOD):
                print(f'{interface}.Close: {error}', file=sys.stderr)

    def wait(self, ready):
        # Wine owns the deadline for the whole read. Closing its socket cancels any phase.
        context = GLib.MainContext.default()
        peer = None
        if self.client:
            peer = fd_source_new(self.client.fileno(), GLib.IO_HUP | GLib.IO_ERR)
            peer.set_callback(lambda *_: GLib.SOURCE_REMOVE)
            peer.attach(context)
        try:
            while True:
                if peer and peer.is_destroyed():
                    raise ConnectionError('Screen reader disconnected')
                if self.revoked:
                    raise RuntimeError('Screen stream revoked')
                if ready():
                    return
                context.iteration(True)
        finally:
            if peer:
                peer.destroy()

    def request(self, method, signature, *args, **options):
        # Subscribe before sending. A fast portal can emit Response before the method returns.
        options['handle_token'] = GLib.Variant('s', 'wecom_' + secrets.token_hex(12))
        params = GLib.Variant(signature, (*args, options))
        handle = None
        result = []

        def response(bus, sender, path, interface, signal, values):
            if path == handle:
                result.append(values.unpack())

        subscription = self.bus.signal_subscribe(PORTAL, REQUEST, 'Response', None, None, 0, response)
        try:
            reply = self.bus.call_sync(PORTAL, DESKTOP, CAST, method, params, GLib.VariantType('(o)'), 0, 4000)
            handle, = reply.unpack()
            try:
                self.wait(lambda: bool(result))
            except (ConnectionError, RuntimeError):
                self.close_object(handle, REQUEST)
                raise
            code, fields = result[0]
            if code == 1:
                raise PortalCancelled(f'{method} cancelled')
            if code:
                raise RuntimeError(f'{method} failed')
            return fields
        finally:
            self.bus.signal_unsubscribe(subscription)

    def open(self, request):
        token = GLib.Variant('s', 'wecom_' + secrets.token_hex(12))
        result = self.request('CreateSession', '(a{sv})', session_handle_token=token)
        self.session = result['session_handle']
        self.subscription = self.bus.signal_subscribe(PORTAL, SESSION, 'Closed', self.session, None, 0, self.on_closed)
        # The meeting picker reads each monitor exactly once, before a thumbnail can be clicked.
        # Only offer multiple selection for those individual reads. The full-desktop screenshot
        # still uses one source, with black outside the area the user chose.
        monitors = x11_monitors()
        individual = len(monitors) > 1 and any(monitor_rect([m], {}) == request for m in monitors)
        self.request('SelectSources', '(oa{sv})', self.session, types=GLib.Variant('u', 1),
                     multiple=GLib.Variant('b', individual))
        streams = self.request('Start', '(osa{sv})', self.session, '')['streams']
        if 'GNOME' in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':'):
            self.present_after = GLib.get_monotonic_time() + CHOOSER_FADE_MS * 1000
        if not streams or (not individual and len(streams) != 1):
            raise ValueError('Invalid portal selection')
        for node, properties in streams:
            output = monitor_rect(monitors, properties)
            if output in self.streams:
                raise ValueError('Duplicate portal output')
            self.streams[output] = (node, properties)
        if not individual:
            self.start_stream(next(iter(self.streams)))

    def start_stream(self, output):
        self.stop_stream()
        self.output = output
        node, properties = self.streams[output]
        _, _, width, height = output
        if min(width, height) <= 0 or width * height > 64 * 1024 * 1024:
            raise ValueError('Invalid XRandR output')
        reply, fds = self.bus.call_with_unix_fd_list_sync(
            PORTAL, DESKTOP, CAST, 'OpenPipeWireRemote', GLib.Variant('(oa{sv})', (self.session, {})),
            GLib.VariantType('(h)'), Gio.DBusCallFlags.NONE, 4000, None)
        self.fd = fds.get(reply.unpack()[0])
        self.pipeline = Gst.parse_launch(
            'pipewiresrc name=desktop always-copy=true ! videoconvert ! videoscale add-borders=false ! '
            f'video/x-raw,format=BGRx,width={width},height={height},pixel-aspect-ratio=1/1 ! '
            'appsink name=frames max-buffers=1 drop=true sync=false')
        source = self.pipeline.get_by_name('desktop')
        source.set_property('fd', self.fd)
        if 'pipewire-serial' in properties:
            source.set_property('target-object', str(properties['pipewire-serial']))
        else:
            source.set_property('path', str(node))
        self.sink = self.pipeline.get_by_name('frames')
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError('Cannot start PipeWire stream')

    def on_closed(self, *_):
        self.revoked = True
        self.sample = None

    def frame_ready(self):
        failure = self.pipeline.get_bus().pop_filtered(Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if failure and failure.type == Gst.MessageType.ERROR:
            raise RuntimeError(str(failure.parse_error()[0]))
        if self.revoked:
            raise RuntimeError('Screen stream revoked')
        if failure or self.sink.is_eos():
            raise RuntimeError('No active screen stream')
        latest = self.sink.try_pull_sample(0)
        if latest is not None:
            self.sample = latest
        return self.sample is not None

    def first_frame(self):
        if self.present_after > GLib.get_monotonic_time():
            fade = GLib.timeout_source_new(0)
            fade.set_ready_time(self.present_after)
            fade.set_callback(lambda *_: GLib.SOURCE_REMOVE)
            fade.attach(None)
            try:
                self.wait(fade.is_destroyed)
            finally:
                fade.destroy()

        # The streaming thread only wakes the context. Pull the latest sample and
        # handle errors, revocation and disconnects on the same thread as D-Bus.
        context = GLib.MainContext.default()

        def new_sample(sink):
            context.wakeup()
            return Gst.FlowReturn.OK

        bus = self.pipeline.get_bus()
        messages = fd_source_new(bus.get_pollfd().fd, GLib.IO_IN)
        messages.set_callback(lambda *_: GLib.SOURCE_CONTINUE)
        messages.attach(context)
        handler = self.sink.connect('new-sample', new_sample)
        self.sink.set_property('emit-signals', True)
        # A stalled stream need not emit an error. Do not spend the rest of the consent budget on it.
        timeout = GLib.timeout_source_new(FIRST_FRAME_TIMEOUT_MS)
        timeout.set_callback(lambda *_: GLib.SOURCE_REMOVE)
        timeout.attach(context)
        try:
            self.wait(lambda: self.frame_ready() or timeout.is_destroyed())
            if self.sample is None:
                raise TimeoutError('Timed out waiting for the first screen frame')
        finally:
            timeout.destroy()
            self.sink.set_property('emit-signals', False)
            self.sink.disconnect(handler)
            messages.destroy()

    def send(self, client, request):
        if self.session is None:
            self.open(request)
        if request != self.output and self.streams:
            if request in self.streams:
                # The socket serializes reads. Never reuse a buffer from the previous monitor.
                self.start_stream(request)
            elif self.output is None or len(self.streams) > 1:
                client.sendall(b'\x00')
                return
        if self.sample is None:
            self.first_frame()
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        self.frame_ready()
        buf = self.sample.get_buffer()
        plane = GstVideo.buffer_get_video_meta(buf) or video_info_from_caps(self.sample.get_caps())
        ok, mapping = buf.map(Gst.MapFlags.READ)
        if not ok:
            raise RuntimeError('Cannot read screen frame')
        try:
            pixels = frame_bytes(memoryview(mapping.data), plane.offset[0], plane.stride[0], self.output, request)
            if pixels is None:
                # A request entirely outside the selected screen has no authorized pixels.
                client.sendall(b'\x00')
                return
            client.sendall(b'\x01')
            client.sendall(pixels)
        except TimeoutError as exc:
            raise ConnectionError('Screen reader stopped receiving frames') from exc
        finally:
            buf.unmap(mapping)

    def stop_stream(self):
        self.sample = None
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
        if self.fd is not None:
            os.close(self.fd)
        self.pipeline = self.sink = self.fd = self.output = None

    def close(self):
        self.stop_stream()
        if self.subscription:
            self.bus.signal_unsubscribe(self.subscription)
        if self.session and not self.revoked:
            self.close_object(self.session, SESSION)


def serve(client):
    capture = None
    suspended = False
    try:
        while True:
            # Do not reopen the chooser on every frame after cancellation, revocation or a stream failure.
            if (capture or suspended) and not select.select([client], [], [], IDLE_SECONDS)[0]:
                if capture:
                    capture.close()
                capture, suspended = None, False
                continue
            client.setblocking(True)
            data = client.recv(GEOMETRY.size, socket.MSG_WAITALL)
            if len(data) != GEOMETRY.size:
                break
            request = GEOMETRY.unpack(data)
            width, height = request[2:]
            if min(width, height) <= 0 or width * height > 64 * 1024 * 1024:
                break
            client.settimeout(5)
            if Gst is not None and not suspended:
                try:
                    if capture is None:
                        capture = Capture(Gio.bus_get_sync(Gio.BusType.SESSION, None), client)
                    capture.send(client, request)
                    continue
                except (GLib.Error, RuntimeError, ValueError, KeyError, PermissionError, TimeoutError) as error:
                    print(f'XWayland desktop capture: {error}', file=sys.stderr, flush=True)
                    # Report a portal decision only to the read that encountered it.
                    # An unavailable preview, EOS or a pipeline error is not a revocation.
                    status = b'\x00'
                    if isinstance(error, PortalCancelled):
                        status = b'\x02'
                    elif capture and capture.revoked and capture.output in (None, request):
                        # A portal can close the session before Start replies to a dismissed chooser.
                        status = b'\x03'
                    if capture:
                        capture.close()
                    capture, suspended = None, True
                    client.sendall(status)
                    continue
            client.sendall(b'\x00')
    finally:
        if capture:
            capture.close()


if __name__ == '__main__':
    if Gst is not None:
        Gst.init(None)
    with socket.socket(fileno=0) as peer:
        try:
            serve(peer)
        except ConnectionError:
            pass
