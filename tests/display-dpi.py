#!/usr/bin/env python3
"""Exercise desktop DPI settings and independently specified XWayland display layouts."""
import argparse
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--files', type=Path)
args, rest = parser.parse_known_args()
root = args.files.resolve(strict=True) if args.files else Path(__file__).resolve().parents[1] / 'runtime'
sys.path.insert(0, str(root / ('template/wecom-compat/scripts' if args.files else 'compat')))
from display_geometry import gnome_outputs, xwayland_dpi

spec = importlib.util.spec_from_file_location('configure_prefix', root / 'configure-prefix.py')
configure_prefix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure_prefix)


class XSettingsDpi(unittest.TestCase):
    @staticmethod
    def packet(settings, order='<'):
        data = bytearray(struct.pack(order + 'B3xII', int(order == '>'), 1, len(settings)))
        for name, value in settings:
            name = name.encode()
            data += struct.pack(order + 'BxH', 0, len(name)) + name
            data += b'\0' * (-len(data) % 4)
            data += struct.pack(order + 'Ii', 1, value)
        return bytes(data)

    def test_xfce_window_scale_and_font_dpi(self):
        for order in ('<', '>'):
            for dpi, scale, expected in [(96, 1, 96), (96, 2, 192), (120, 2, 240)]:
                for settings in ([('Xft/DPI', dpi * 1024), ('Gdk/WindowScalingFactor', scale)],
                                 [('Gdk/WindowScalingFactor', scale), ('Xft/DPI', dpi * 1024)]):
                    with self.subTest(order=order, settings=settings):
                        self.assertEqual(configure_prefix.xsettings_dpi(self.packet(settings, order)), expected)

    def test_gnome_scaled_and_unscaled_font_dpi(self):
        settings = [('Xft/DPI', 240 * 1024), ('Gdk/WindowScalingFactor', 2),
                    ('Gdk/UnscaledDPI', 120 * 1024)]
        self.assertEqual(configure_prefix.xsettings_dpi(self.packet(settings)), 240)

    def test_independent_settings(self):
        for settings, expected in [([('Xft/DPI', 144 * 1024)], 144),
                                   ([('Gdk/WindowScalingFactor', 2)], 192),
                                   ([('Xft/DPI', -1), ('Gdk/WindowScalingFactor', 2)], 192),
                                   ([('Net/DoubleClickTime', 250)], None)]:
            with self.subTest(settings=settings):
                self.assertEqual(configure_prefix.xsettings_dpi(self.packet(settings)), expected)

    def test_incomplete_settings_do_not_return_partial_dpi(self):
        data = self.packet([('Xft/DPI', 96 * 1024), ('Gdk/WindowScalingFactor', 2)])
        for length in range(len(data)):
            with self.subTest(length=length):
                self.assertIsNone(configure_prefix.xsettings_dpi(data[:length]))


class DesktopProbe(unittest.TestCase):
    @patch.dict(os.environ, {'XDG_SESSION_TYPE': 'wayland', 'XDG_CURRENT_DESKTOP': 'GNOME'}, clear=True)
    @patch.object(configure_prefix, 'x11_dpi', return_value=None)
    def test_physical_layout_uses_primary_scale(self, x11):
        logical = [(0, 0, 1.0, 0, False, [], {}), (1920, 0, 2.0, 0, True, [], {})]
        with patch('display_geometry.gnome_state', return_value=(1, [], logical, {'layout-mode': 2})):
            self.assertEqual(configure_prefix.desktop_dpi(), 192)
            x11.return_value = 144
            self.assertEqual(configure_prefix.desktop_dpi(), 144)

    @patch.dict(os.environ, {'NIRI_SOCKET': 'test', 'XDG_CURRENT_DESKTOP': 'KDE'}, clear=True)
    @patch.object(configure_prefix, 'x11_dpi', return_value=None)
    @patch.object(configure_prefix.shutil, 'which', return_value='kscreen-doctor')
    @patch.object(configure_prefix.subprocess, 'run')
    def test_optional_probes(self, run, which, x11):
        with patch.dict(sys.modules, {'gi.repository': None}):
            run.side_effect = [Mock(stdout='null'), subprocess.TimeoutExpired('kscreen-doctor', 3)]
            self.assertEqual(configure_prefix.desktop_dpi(), 96)
            run.side_effect = [Mock(stdout='{'), Mock(stdout='{"outputs":[{"enabled":true,"scale":1.5}]}')]
            self.assertEqual(configure_prefix.desktop_dpi(), 144)
            self.assertEqual(run.call_count, 4)

    @patch.object(configure_prefix, 'x11_dpi', return_value=144)
    @patch.dict(os.environ, {'NIRI_SOCKET': 'test'})
    def test_x11_precedes_other_outputs(self, x11):
        with patch.object(configure_prefix.subprocess, 'run') as run:
            self.assertEqual(configure_prefix.desktop_dpi(), 144)
            run.assert_not_called()

    def test_registry_names_and_boundaries(self):
        reg = ('[CONTROL PANEL\\\\desktop] 1234\n"logpixels"=dword:00000090\n'
               '[Other]\n"LogPixels"=dword:00000060\n"DpiAwareness"=dword:00000000\n')
        read = configure_prefix.registry_dword
        self.assertEqual(read(reg, r'Control Panel\Desktop', 'LogPixels'), 144)
        self.assertEqual(read(reg, 'other', 'dpiAwareness'), 0)
        self.assertIsNone(read(reg, r'Control Panel\Desktop', 'dpiAwareness'))
        self.assertIsNone(read(reg, 'Control Panel', 'LogPixels'))


class DisplayDpi(unittest.TestCase):
    def measure(self, outputs, monitors):
        modes, logical = [], []
        x = 0
        for i, (name, width, height, scale, transform) in enumerate(outputs):
            spec = (name, '', '', '')
            modes.append((spec, [('mode', width, height, 60, scale, [], {'is-current': True})], {}))
            logical.append((x, 0, scale, transform, i == 0, [spec], {}))
            x += round((height if transform % 2 else width) / scale)
        state = (1, modes, logical, {'layout-mode': 1})
        x11 = [dict(name=name, width=w, height=h) for name, w, h in monitors]
        return xwayland_dpi(x11, gnome_outputs(state))

    def test_fractional_desktop(self):
        for scale, widths in [(1.25, (3072, 6144)), (1.5, (2560, 5120))]:
            with self.subTest(scale=scale):
                outputs = [('A', 1920, 1080, scale, 0), ('B', 3840, 2160, scale, 0)]
                self.assertEqual(self.measure(outputs, [
                    ('B', widths[1], round(4320 / scale)), ('A', widths[0], round(2160 / scale)),
                ]), 192)

    def test_mixed_and_rotated(self):
        outputs = [('A', 1920, 1080, 1, 1), ('B', 3840, 2160, 2, 0)]
        self.assertEqual(self.measure(outputs, [('A', 2160, 3840), ('B', 3840, 2160)]), 192)
        self.assertEqual(self.measure(outputs, [('A', 1080, 1920), ('B', 1920, 1080)]), 96)

    def test_change_only_one_output_resolution(self):
        for width, height in [(2560, 1440), (3840, 2160)]:
            with self.subTest(scale=1, mode=(width, height)):
                outputs = [('A', 1920, 1080, 1, 0), ('B', width, height, 1, 0)]
                self.assertEqual(self.measure(outputs, [('A', 1920, 1080), ('B', width, height)]), 96)
        for width, height, x_width, x_height in [(1920, 1080, 3072, 1728), (3200, 2000, 5120, 3200)]:
            with self.subTest(scale=1.25, mode=(width, height)):
                outputs = [('A', width, height, 1.25, 0), ('B', 3840, 2160, 1.25, 0)]
                self.assertEqual(self.measure(outputs, [('A', x_width, x_height), ('B', 6144, 3456)]), 192)

    def test_inconsistent_layout(self):
        outputs = [('A', 1920, 1080, 1, 0), ('B', 3840, 2160, 2, 0)]
        for monitors in [
            [('A', 1920, 1080)], [('A', 1920, 1080), ('C', 1920, 1080)],
            [('A', 1920, 1080), ('B', 3840, 2160)], [('A', 1920, 2160), ('B', 1920, 1080)],
        ]:
            with self.subTest(monitors=monitors):
                self.assertIsNone(self.measure(outputs, monitors))


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0], *rest])
