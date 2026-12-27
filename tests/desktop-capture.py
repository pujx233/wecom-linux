#!/usr/bin/env python3
"""Exercise the packaged portal helper without opening a user's desktop."""
import argparse
from contextlib import closing
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--files', type=Path)
args, rest = parser.parse_known_args()
scripts = args.files / 'template/wecom-compat/scripts' if args.files else Path(__file__).resolve().parents[1] / 'runtime/compat'
sys.path.insert(0, str(scripts))
import screencast as cast


class CaptureTests(unittest.TestCase):
    def test_monitor_coordinates(self):
        left = dict(x=0, y=0, width=1600, height=900)
        right = dict(x=1600, y=0, width=2560, height=1600)
        self.assertEqual(cast.monitor_rect([right], {}), (1600, 0, 2560, 1600))
        monitors = [left, right]
        stream = {'position': (800, 0), 'size': (1280, 800)}
        self.assertEqual(cast.monitor_rect(monitors, stream), (1600, 0, 2560, 1600))
        for props in ({}, {'position': (0, 0), 'size': (0, 0)}, dict(stream, position=(1200, 200))):
            with self.assertRaises(ValueError):
                cast.monitor_rect(monitors, props)

    def test_picker_routes_only_explicitly_selected_monitors(self):
        monitors = [dict(x=x, y=0, width=16, height=8) for x in (0, 16, 32)]
        left, right, other = [(m['x'], 0, 16, 8) for m in monitors]
        streams = [(17, {'position': (8, 0), 'size': (8, 4)}),
                   (12, {'position': (0, 0), 'size': (8, 4)})]
        reader, client = socket.socketpair()
        with reader, client, closing(cast.Capture(Mock())) as c, patch.object(cast, 'x11_monitors', return_value=monitors):
            c.request = Mock(side_effect=[{'session_handle': '/session'}, {}, {'streams': streams}])
            opened = []

            def start(output):
                c.stop_stream()
                self.assertIsNone(c.sample)
                opened.append(c.streams[output][0])
                color = 'red' if output == left else 'blue'
                video = self.video_capture('videotestsrc pattern=' + color)
                c.pipeline, c.sink, c.output = video.pipeline, video.sink, output

            c.start_stream = start
            reader.settimeout(1)
            for requested, pixel in [(other, None), (left, b'\x00\x00\xff'), (right, b'\xff\x00\x00'),
                                     (other, None), (right, b'\xff\x00\x00'), (left, b'\x00\x00\xff')]:
                c.send(client, requested)
                self.assertEqual(reader.recv(1), b'\x01' if pixel else b'\x00')
                if pixel:
                    self.assertEqual(reader.recv(16 * 8 * 4, socket.MSG_WAITALL)[:3], pixel)
            self.assertEqual(opened, [12, 17, 12])
            self.assertTrue(c.request.call_args_list[1].kwargs['multiple'].unpack())
            self.assertEqual(c.request.call_count, 3)

    def test_reject_invalid_selection(self):
        monitors = [dict(x=x, y=0, width=16, height=8) for x in (0, 16)]
        left = (12, {'position': (0, 0), 'size': (8, 4)})
        right = (17, {'position': (8, 0), 'size': (8, 4)})
        for width, selected in [(32, [left, right]), (16, [left, left]), (16, [])]:
            with self.subTest(width=width, selected=selected), patch.object(cast, 'x11_monitors', return_value=monitors):
                with closing(cast.Capture(Mock())) as c:
                    c.request = Mock(side_effect=[{'session_handle': '/session'}, {}, {'streams': selected}])
                    with self.assertRaises(ValueError):
                        c.open((0, 0, width, 8))
                    self.assertEqual(c.request.call_args_list[1].kwargs['multiple'].unpack(), width == 16)
                    self.assertIsNone(c.pipeline)

    def test_crop_and_stride(self):
        frame = b'hdr' + b'aaaabbbb....ccccdddd'
        output = (1, 1, 2, 2)
        self.assertEqual(cast.frame_bytes(frame, 3, 12, output, (0, 1, 2, 2)), b'\0'*4 + b'aaaa' + b'\0'*4 + b'cccc')
        self.assertEqual(cast.frame_bytes(frame, 3, 12, output, (2, 2, 2, 1)), b'dddd' + b'\0'*4)
        for request in ((4, 4, 1, 1), (3, 1, 1, 1), (1, 3, 1, 1), (0, 0, 1, 1)):
            self.assertIsNone(cast.frame_bytes(frame, 3, 12, output, request))
        for offset, stride in ((3, 7), (-1, 8), (4, 12)):
            with self.assertRaises(ValueError):
                cast.frame_bytes(frame, offset, stride, output, output)

    def portal(self, code=0):
        bus = Mock()

        def reply(*args):
            if args[3] == 'Close':
                return
            callback = bus.signal_subscribe.call_args.args[-1]
            # A queued reply must lose to a disconnect or revocation, even without a Wine deadline.
            result = cast.GLib.Variant('(ua{sv})', (code, {}))
            response = cast.GLib.idle_source_new()
            response.set_callback(lambda *_: callback(None, None, '/request', None, None, result))
            response.attach(None)
            self.addCleanup(response.destroy)
            return cast.GLib.Variant('(o)', ('/request',))

        bus.call_sync.side_effect = reply
        return bus

    def test_subscribe_before_call_and_cancel(self):
        bus = self.portal(code=1)
        with self.assertRaises(cast.PortalCancelled):
            cast.Capture(bus).request('Start', '(osa{sv})', '/session', '')
        self.assertEqual(bus.call_sync.call_args.args[4].get_type_string(), '(osa{sv})')
        bus.signal_unsubscribe.assert_called_once()

    def test_portal_error_is_not_user_cancellation(self):
        bus = self.portal(code=2)
        with self.assertRaisesRegex(RuntimeError, 'Start failed'):
            cast.Capture(bus).request('Start', '(osa{sv})', '/session', '')
        bus.signal_unsubscribe.assert_called_once()

    def test_disconnected_reader_cancels_outstanding_request(self):
        bus = self.portal()
        client, reader = socket.socketpair()
        reader.close()
        with client, self.assertRaises(ConnectionError):
            cast.Capture(bus, client).request('Start', '(osa{sv})', '/session', '')
        self.assertEqual(bus.call_sync.call_args.args[1:4], ('/request', cast.REQUEST, 'Close'))
        bus.signal_unsubscribe.assert_called_once()

    def test_revocation_cancels_outstanding_request(self):
        bus = self.portal()
        capture = cast.Capture(bus)
        cast.GLib.idle_add(capture.on_closed)
        with self.assertRaisesRegex(RuntimeError, 'revoked'):
            capture.request('SelectSources', '(oa{sv})', '/session')
        self.assertEqual(bus.call_sync.call_args.args[1:4], ('/request', cast.REQUEST, 'Close'))
        bus.signal_unsubscribe.assert_called_once()

    def test_cancellation_suppresses_requests_until_idle(self):
        client, reader = socket.socketpair()
        denied = Mock()
        denied.send.side_effect = cast.PortalCancelled('cancelled')
        with reader, patch.object(cast, 'Gio'), patch.object(cast, 'select') as poll:
            # Two reads in one burst, then a new capture after the idle timeout.
            ready = ([client], [], [])
            poll.select.side_effect = [ready, ([], [], []), ready]
            with client, patch.object(cast, 'Capture', side_effect=[denied, self.video_capture()]):
                reader.sendall(cast.GEOMETRY.pack(0, 0, 1, 1) * 3)
                reader.shutdown(socket.SHUT_WR)
                cast.serve(client)
            denied.send.assert_called_once()
            denied.close.assert_called_once()
            self.assertEqual(reader.recv(6, socket.MSG_WAITALL), b'\x02\0\x01\x00\x00\xff')

    def test_revocation_only_notifies_the_authorized_read_once(self):
        output = (0, 0, 16, 8)
        other = (16, 0, 16, 8)
        for revoked, request, expected in ((True, output, 3), (True, other, 0), (False, output, 0)):
            client, reader = socket.socketpair()
            capture = Mock(output=output, revoked=revoked)
            capture.send.side_effect = RuntimeError('stream closed')
            with self.subTest(revoked=revoked, request=request), client, reader, patch.object(cast, 'Gio'), \
                    patch.object(cast, 'Capture', return_value=capture):
                reader.sendall(cast.GEOMETRY.pack(*request) * 2)
                reader.shutdown(socket.SHUT_WR)
                cast.serve(client)
                self.assertEqual(reader.recv(2, socket.MSG_WAITALL), bytes([expected, 0]))
                capture.send.assert_called_once()
                capture.close.assert_called_once()

    def test_session_can_close_before_start_returns_cancellation(self):
        client, reader = socket.socketpair()
        capture = cast.Capture(self.portal(code=1), client)
        capture.open = lambda _: capture.request('Start', '(osa{sv})', '/session', '')
        cast.GLib.idle_add(capture.on_closed)
        with client, reader, patch.object(cast.Gio, 'bus_get_sync'), \
                patch.object(cast, 'Capture', return_value=capture):
            reader.sendall(cast.GEOMETRY.pack(0, 0, 16, 8) * 2)
            reader.shutdown(socket.SHUT_WR)
            cast.serve(client)
            self.assertTrue(capture.revoked)
            self.assertIsNone(capture.output)
            self.assertEqual(reader.recv(2, socket.MSG_WAITALL), b'\x03\x00')

    def test_missing_bus_suppresses_repeated_requests(self):
        client, reader = socket.socketpair()
        with client, reader, patch.object(cast, 'Gio') as gio:
            gio.bus_get_sync.side_effect = cast.GLib.Error('no session bus')
            reader.sendall(cast.GEOMETRY.pack(0, 0, 100, 100) * 2)
            reader.shutdown(socket.SHUT_WR)
            cast.serve(client)
            self.assertEqual(reader.recv(2), b'\0\0')
            gio.bus_get_sync.assert_called_once()

    def test_missing_gi_keeps_the_socket_open(self):
        client, reader = socket.socketpair()
        with client, reader, subprocess.Popen([sys.executable, '-I', '-S', '-B', cast.__file__],
                                              stdin=client, stderr=subprocess.PIPE) as proc:
            client.close()
            reader.settimeout(5)
            for _ in range(3):
                reader.sendall(cast.GEOMETRY.pack(0, 0, 100, 100))
                self.assertEqual(reader.recv(1), b'\0')
            reader.close()
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual(proc.stderr.read().count(b'capture unavailable'), 1)

    def video_capture(self, source='videotestsrc pattern=red'):
        cast.Gst.init(None)
        c = cast.Capture(Mock())
        c.session, c.output = 'mock', (0, 0, 16, 8)
        c.pipeline = cast.Gst.parse_launch(f'{source} ! video/x-raw,format=BGRx,width=16,height=8 ! '
                                          'appsink name=frames max-buffers=1 drop=true sync=false')
        c.sink = c.pipeline.get_by_name('frames')
        c.pipeline.set_state(cast.Gst.State.PLAYING)
        return c

    def test_disconnect_before_first_frame(self):
        for fading in (False, True):
            client, reader = socket.socketpair()
            with self.subTest(fading=fading), client, reader, closing(self.video_capture('appsrc')) as c:
                c.client = client
                if fading:
                    c.present_after = cast.GLib.get_monotonic_time() + cast.CHOOSER_FADE_MS * 1000
                cast.GLib.idle_add(reader.close)
                with self.assertRaises(ConnectionError):
                    c.send(client, c.output)
                self.assertIsNone(c.sample)
                self.assertFalse(c.sink.get_property('emit-signals'))

    def test_stream_ends_before_first_frame(self):
        for revoked in (False, True):
            with self.subTest(revoked=revoked), closing(self.video_capture('appsrc name=source')) as c:
                if revoked:
                    cast.GLib.idle_add(c.on_closed)
                else:
                    c.pipeline.get_by_name('source').end_of_stream()
                with self.assertRaises(RuntimeError):
                    c.first_frame()
                self.assertIsNone(c.sample)
                self.assertFalse(c.sink.get_property('emit-signals'))

    def test_delayed_first_frame(self):
        with closing(self.video_capture('appsrc name=source')) as c:
            def push():
                data = cast.Gst.Buffer.new_wrapped(b'ABCD' * (16 * 8))
                c.pipeline.get_by_name('source').push_buffer(data)
            cast.GLib.idle_add(push)
            c.first_frame()
            self.assertIsNotNone(c.sample)
            self.assertFalse(c.sink.get_property('emit-signals'))

    def test_stream_stalls_before_first_frame(self):
        client, reader = socket.socketpair()
        with client, reader, closing(self.video_capture('appsrc')) as c:
            c.client = client
            guard = cast.GLib.timeout_add(2000, reader.close)
            try:
                with patch.object(cast, 'FIRST_FRAME_TIMEOUT_MS', 20), self.assertRaises(TimeoutError):
                    c.send(client, c.output)
                self.assertFalse(c.sink.get_property('emit-signals'))
            finally:
                if reader.fileno() >= 0:
                    cast.GLib.source_remove(guard)

    def test_legacy_video_info(self):
        caps = object()
        with patch.object(cast.GstVideo, 'VideoInfo', Mock(spec=[])) as video_info:
            info = video_info.return_value
            info.from_caps.return_value = True
            self.assertIs(cast.video_info_from_caps(caps), info)
            info.from_caps.assert_called_once_with(caps)
            info.from_caps.return_value = False
            with self.assertRaises(ValueError):
                cast.video_info_from_caps(caps)

    def test_non_video_caps(self):
        cast.Gst.init(None)
        caps = cast.Gst.Caps.from_string('audio/x-raw,format=S16LE,rate=44100,channels=2')
        with self.assertRaises(ValueError):
            cast.video_info_from_caps(caps)

    def test_frame_and_revocation(self):
        def assert_red_frame():
            count = c.output[2] * c.output[3]
            self.assertEqual(reader.recv(1), b'\x01')
            frame = reader.recv(4 * count)
            self.assertEqual(len(frame), 4 * count)
            # BGRx leaves the fourth byte of each pixel unspecified.
            for channel, value in enumerate((b'\x00', b'\x00', b'\xff')):
                self.assertEqual(frame[channel::4], value * count)

        client, reader = socket.socketpair()
        with client, reader, closing(self.video_capture()) as c:
            reader.setblocking(False)  # send() writes the complete response before returning.
            with patch.object(cast.GstVideo, 'buffer_get_video_meta', return_value=None):
                c.send(client, c.output)
            assert_red_frame()
            c.send(client, (16, 0, 16, 8))
            self.assertEqual(reader.recv(1), b'\0')
            c.send(client, c.output)
            assert_red_frame()
            self.assertIsNotNone(c.sample)
            c.on_closed()
            self.assertIsNone(c.sample)
            with self.assertRaises(RuntimeError):
                c.send(client, c.output)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0], *rest])
