#!/usr/bin/env python3
"""Exercise the packaged portal helper without opening a user's desktop."""
import argparse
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
        monitors = [left, right]
        stream = {'position': (800, 0), 'size': (1280, 800)}
        self.assertEqual(cast.monitor_rect(monitors, stream), (1600, 0, 2560, 1600))
        for props in ({}, {'position': (0, 0), 'size': (0, 0)}, dict(stream, position=(1200, 200))):
            with self.assertRaises(ValueError):
                cast.monitor_rect(monitors, props)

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

    def test_denial_suppresses_requests_until_idle(self):
        client, reader = socket.socketpair()
        denied = Mock()
        denied.send.side_effect = PermissionError('denied')
        with reader, patch.object(cast, 'Gio'), patch.object(cast, 'select') as poll:
            # Two reads in one burst, then a new capture after the idle timeout.
            ready = ([client], [], [])
            poll.select.side_effect = [ready, ([], [], []), ready]
            with client, patch.object(cast, 'Capture', side_effect=[denied, self.red_capture()]):
                reader.sendall(cast.GEOMETRY.pack(0, 0, 1, 1) * 3)
                reader.shutdown(socket.SHUT_WR)
                cast.serve(client)
            denied.send.assert_called_once()
            denied.close.assert_called_once()
            self.assertEqual(reader.recv(6, socket.MSG_WAITALL), b'\0\0\x01\x00\x00\xff')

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

    def red_capture(self):
        cast.Gst.init(None)
        c = cast.Capture(Mock())
        c.session, c.output = 'mock', (0, 0, 16, 8)
        c.pipeline = cast.Gst.parse_launch('videotestsrc pattern=red ! video/x-raw,format=BGRx,width=16,height=8 ! '
                                          'appsink name=frames max-buffers=1 drop=true sync=false')
        c.sink = c.pipeline.get_by_name('frames')
        c.pipeline.set_state(cast.Gst.State.PLAYING)
        return c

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
        c = self.red_capture()
        client, reader = socket.socketpair()
        with client, reader:
            try:
                with patch.object(cast.GstVideo, 'buffer_get_video_meta', return_value=None):
                    c.send(client, c.output)
                self.assertEqual(reader.recv(513, socket.MSG_WAITALL)[:4], b'\x01\x00\x00\xff')
                c.send(client, (16, 0, 16, 8))
                self.assertEqual(reader.recv(1), b'\0')
                c.send(client, c.output)
                self.assertEqual(reader.recv(513, socket.MSG_WAITALL)[:4], b'\x01\x00\x00\xff')
                c.on_closed()
                with self.assertRaises(RuntimeError):
                    c.send(client, c.output)
            finally:
                c.on_closed()
                c.close()
        self.assertIsNone(c.sample)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0], *rest])
