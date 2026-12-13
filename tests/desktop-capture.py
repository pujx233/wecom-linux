#!/usr/bin/env python3
"""Exercise the packaged portal helper without opening a user's desktop."""
import argparse
from pathlib import Path
import socket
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
        monitors = [left, right]
        stream = {'position': (800, 0), 'size': (1280, 800)}
        self.assertEqual(cast.monitor_rect(monitors, stream), (1600, 0, 2560, 1600))
        for props in ({}, {'position': (0, 0), 'size': (0, 0)}, stream | {'position': (1200, 200)}):
            with self.assertRaises(ValueError):
                cast.monitor_rect(monitors, props)

    def test_crop_and_stride(self):
        frame = b'hdr' + b'aaaabbbb....ccccdddd'
        output = (1, 1, 2, 2)
        self.assertEqual(cast.frame_bytes(frame, 3, 12, output, (0, 1, 2, 2)), b'\0'*4 + b'aaaa' + b'\0'*4 + b'cccc')
        self.assertEqual(cast.frame_bytes(frame, 3, 12, output, (2, 2, 2, 1)), b'dddd' + b'\0'*4)
        self.assertEqual(cast.frame_bytes(frame, 3, 12, output, (4, 4, 1, 1)), b'\0'*4)
        for offset, stride in ((3, 7), (-1, 8), (4, 12)):
            with self.assertRaises(ValueError):
                cast.frame_bytes(frame, offset, stride, output, output)

    def test_subscribe_before_call_and_cancel(self):
        bus = Mock()
        def reply(*args):
            callback = bus.signal_subscribe.call_args.args[-1]
            self.assertEqual(args[4].get_type_string(), '(osa{sv})')
            result = cast.GLib.Variant('(ua{sv})', (1, {}))
            cast.GLib.idle_add(callback, None, None, '/request', None, None, result)
            return cast.GLib.Variant('(o)', ('/request',))
        bus.call_sync.side_effect = reply
        with self.assertRaises(PermissionError):
            cast.Capture(bus).request('Start', '(osa{sv})', '/session', '')
        bus.signal_unsubscribe.assert_called_once()

    def test_disconnected_reader_cancels_outstanding_request(self):
        bus = Mock()
        bus.call_sync.return_value = cast.GLib.Variant('(o)', ('/request',))
        client, reader = socket.socketpair()
        reader.close()
        with client, self.assertRaises(TimeoutError):
            cast.Capture(bus, client).request('Start', '(osa{sv})', '/session', '')
        self.assertEqual(bus.call_sync.call_args.args[1:4], ('/request', cast.REQUEST, 'Close'))

    def test_denial_suppresses_repeated_requests(self):
        client, reader = socket.socketpair()
        with client, reader, patch.object(cast, 'Gio'), patch.object(cast, 'Capture') as capture:
            capture.return_value.send.side_effect = PermissionError('denied')
            reader.sendall(cast.GEOMETRY.pack(0, 0, 100, 100) * 2)
            reader.shutdown(socket.SHUT_WR)
            cast.serve(client)
            self.assertEqual(reader.recv(2), b'\0\0')
            capture.return_value.send.assert_called_once()
            capture.return_value.close.assert_called_once()

    def test_missing_bus_suppresses_repeated_requests(self):
        client, reader = socket.socketpair()
        with client, reader, patch.object(cast, 'Gio') as gio:
            gio.bus_get_sync.side_effect = cast.GLib.Error('no session bus')
            reader.sendall(cast.GEOMETRY.pack(0, 0, 100, 100) * 2)
            reader.shutdown(socket.SHUT_WR)
            cast.serve(client)
            self.assertEqual(reader.recv(2), b'\0\0')
            gio.bus_get_sync.assert_called_once()

    def test_frame_and_revocation(self):
        cast.Gst.init(None)
        c = cast.Capture(None)
        c.session, c.output = 'mock', (0, 0, 16, 8)
        c.pipeline = cast.Gst.parse_launch('videotestsrc pattern=red ! video/x-raw,format=BGRx,width=16,height=8 ! '
                                          'appsink name=frames max-buffers=1 drop=true sync=false')
        c.sink = c.pipeline.get_by_name('frames')
        c.pipeline.set_state(cast.Gst.State.PLAYING)
        client, reader = socket.socketpair()
        with client, reader:
            try:
                c.send(client, c.output)
                self.assertEqual(reader.recv(513)[:4], b'\x01\x00\x00\xff')
                c.on_closed()
                with self.assertRaises(RuntimeError):
                    c.send(client, c.output)
            finally:
                c.on_closed()
                c.close()
        self.assertIsNone(c.sample)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0], *rest])
