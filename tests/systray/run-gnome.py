#!/usr/bin/env python3
"""Right-click an actual Wine tray icon on both sides of an isolated GNOME panel."""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

from PIL import Image, ImageChops
from focus import await_focus

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop
from screencast import recording


def read_panel(capture, target):
    # Measure the rendered tray.c icon, independently of the XEmbed socket and its scaling.
    capture(target)
    with Image.open(target) as image:
        panel = image.crop((0, 0, image.width, image.height // 20)).convert('RGB')
    diff = ImageChops.difference(panel, Image.new('RGB', panel.size, '#336699'))
    r, g, b = diff.split()
    return panel, ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v < 20 else 0)


def find_icon(capture, side, target, previous):
    last = None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        panel, mask = read_panel(capture, target)
        box = mask.getbbox()
        if (box and (side == 'left') == (box[0] < panel.width // 2) and box[0] != previous
                and box[2] - box[0] == box[3] - box[1] == 16 * scale):
            # Another panel item can move us between detection and hover.
            # Confirm the pointer is over this icon before the only click.
            x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            if box == last and min(panel.getpixel((box[0] - 2, y))) > 15:
                panel.save(target)
                return box
            capture.pointer(x, y)
        last = box
        time.sleep(.1)
    raise AssertionError(f'No tray icon on the {side} of the panel: {box}')


def check_pixels(send, capture, bits, box):
    left, top, right, bottom = box
    size = right - left
    edge = size // 8
    assert size == bottom - top == 16 * scale, box
    capture.pointer((left + right) // 2, (top + bottom) // 2)
    for command in (f'stripes{size}', 'small', 'transparent', 'black', 'normal'):
        assert send(command)['ok']
        target = qa / f'icon-{bits}-{command}.png'
        deadline = time.monotonic() + 4
        while True:
            capture(target)
            with Image.open(target) as image:
                panel = image.crop((left - 2, top, right + 2, bottom)).convert('RGB')
            row = [panel.getpixel((x, size // 2)) for x in range(panel.width)]
            hover = row[0]
            if command == 'normal':
                expected = [(51, 102, 153)] * size
            elif command == 'small':
                expected = [(238, 0, 153)] * size
            elif command == 'black':
                expected = [(0, 0, 0)] * size
            elif command == 'transparent':
                expected = [hover] * size
            else:
                expected = [hover if x < edge or x >= size - edge else
                            (238, 0, 153) if x % 2 else (0, 238, 153) for x in range(size)]
            # At 200% every pair would be identical after a 16px round trip.
            samples = list(zip(row[2:-2], expected))
            if command.startswith('stripes'):
                samples.append((panel.getpixel((size // 2 + 2, edge)), (0, 60, 38)))
            if min(hover) > 15 and all(abs(a - b) < 15 for pixel, ref in samples for a, b in zip(pixel, ref)):
                panel.save(target)
                break
            if time.monotonic() > deadline:
                panel.save(target)
                raise AssertionError((command, box, row))
            time.sleep(.1)


def check_tray_changes(send, capture, bits):
    def wait_icons(stage, count, sni=False):
        target = qa / f'panel-{bits}-{stage}.png'
        deadline = time.monotonic() + 6
        while True:
            panel, mask = read_panel(capture, target)
            # A second plug can exist in the X tree even if the panel replaced the first icon.
            columns = sum(mask.getprojection()[0])
            items = subprocess.check_output([
                'gdbus', 'call', '--session', '--dest', 'org.kde.StatusNotifierWatcher',
                '--object-path', '/StatusNotifierWatcher', '--method', 'org.freedesktop.DBus.Properties.Get',
                'org.kde.StatusNotifierWatcher', 'RegisteredStatusNotifierItems'], env=env, text=True)
            if columns == count * 16 * scale and items.count('/StatusNotifierItem') == int(sni):
                panel.save(target)
                return
            assert time.monotonic() < deadline, (stage, columns, items)
            time.sleep(.1)

    capture.pointer(600, 300)
    assert send('add-peer')['ok']
    wait_icons('two', 2)
    assert send('delete-peer')['ok']
    wait_icons('remaining', 1)
    for enabled in (False, True):
        subprocess.run(['gsettings', 'set', 'org.gnome.shell.extensions.appindicator',
                        'legacy-tray-enabled', str(enabled).lower()], env=env, check=True)
        wait_icons('xembed' if enabled else 'sni', 1, sni=not enabled)


def check_menu(app, capture, bits, side, change=None, previous=None):
    def receive(stage):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and select.select([app.stdout], [], [], 5)[0]:
            line = app.stdout.readline()
            assert line, f'{bits}-bit tray probe exited before {stage}'
            event = json.loads(line)
            if event.get('lparam') == 0x200:  # WM_MOUSEMOVE
                continue
            assert event['stage'] == stage, event
            return event
        raise TimeoutError(f'{bits}-bit tray probe did not report {stage}')

    def send(command):
        app.stdin.write((command + '\n').encode())
        return receive(command)

    if side == 'right':
        assert receive('ready')['bits'] == bits
        assert send('add')['ok']
        assert send('edit')['idle']
    if not change:
        subprocess.run(['gsettings', 'set', 'org.gnome.shell.extensions.appindicator', 'tray-pos', side],
                       env=env, check=True)
    await_focus(env, app, lambda: receive('editor'), b'editor\n')
    tree = subprocess.check_output(['xwininfo', '-root', '-tree'], env=env, text=True)
    assert '"WineTrayIcon-' in tree, 'Wine did not dock an XEmbed icon'
    send('arm')
    box = find_icon(capture, side, qa / f'panel-{bits}-{change or side}.png', previous)
    left, top, right, bottom = box
    capture.button(True, 273)
    time.sleep(.08)
    capture.button(False, 273)
    events = [receive('callback'), receive('callback')]
    assert [event['lparam'] for event in events] == [0x204, 0x205], events
    for event in events:
        assert left <= event['x'] < right and top <= event['y'] < bottom, (box, event)

    menu = send('menu')
    assert menu['xid'] and menu['focused'] and menu['foreground'], menu
    geometry = subprocess.check_output(['xdotool', 'getwindowgeometry', '--shell', str(menu['xid'])],
                                       env=env, text=True)
    rect = dict(field.split('=') for field in geometry.splitlines())
    x, y = int(rect['X']), int(rect['Y'])
    assert left <= x < right and top <= y <= bottom + (bottom - top), (box, rect)
    await_focus(env, app, lambda: receive('editor'), b'editor\n')
    capture.keysym(0xff1b, True)
    time.sleep(.06)
    capture.keysym(0xff1b, False)
    state = receive('escaped')
    assert state['closed'] and state['owner'] and state['focused'], state
    if change == 'removed':
        check_pixels(send, capture, bits, box)
        check_tray_changes(send, capture, bits)
    return dict(bits=bits, side=side, change=change, icon=box, callbacks=events, menu=[x, y],
                escape=state, passed=True)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('display_geometry', type=Path)
args = parser.parse_args()
qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
scale = int(os.environ.get('WECOM_QA_SCALE', '1'))
os.environ.update(AT_SPI_BUS_ADDRESS='unix:path=' + str(qa / 'no-atspi'),
                  GTK_A11Y='none', NO_AT_BRIDGE='1', HOME=str(qa))
checks = []
with desktop(qa, boot_wine=False) as env:
    env.update(XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland', LANG='zh_CN.UTF-8', LC_ALL='zh_CN.UTF-8',
               WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'), WINEDEBUG='-all',
               WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=', WINE_X11_OWNED_FRAME='1',
               WINE_X11_FIXED_TRANSIENT_ARGB='1', WINE_X11_FIXED_TRANSIENT_UTILITY='1')
    env.pop('WINE_X11_TRAY_BACKEND', None)
    installed = subprocess.check_output(['gnome-extensions', 'list'], env=env, text=True).splitlines()
    extension = next((ext for ext in installed if ext in ('ubuntu-appindicators@ubuntu.com',
                                                         'appindicatorsupport@rgcjonas.gmail.com')), None)
    assert extension, 'Install the GNOME AppIndicators extension before running this group'
    subprocess.run(['gnome-extensions', 'enable', extension], env=env, check=True)
    dpi = subprocess.check_output([sys.executable, '-B', args.display_geometry], env=env, text=True).strip()
    assert dpi == str(96 * scale), dpi
    env['WINE_X11_GNOME_TRAY_DPI'] = dpi
    # Only the probe's 32x32 solid frame has this hash. After replacing it,
    # blank, black and 64x64 solid frames must still reach the panel unchanged.
    size = 16 * scale
    (qa / f'32x32-efbe25c5-{size}.argb').write_bytes(bytes.fromhex('ffee0099') * size ** 2)
    env['WINE_X11_TRAY_ICONS'] = str(qa)
    with (qa / 'wineboot.log').open('w') as log:
        subprocess.run([qa / 'wine/bin/wine', 'wineboot.exe', '-u'], env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=60)
    neighbor = qa / 'neighbor'
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', Path(__file__).with_name('neighbor.c'),
                    '-lX11', '-o', neighbor], check=True)
    with recording(qa, env, 'gnome', interactive=True) as capture:
        # Instantiate Mutter's virtual keyboard before sending the first measured key.
        capture.keysym(0xffe1, True)
        capture.keysym(0xffe1, False)
        for bits, arch in ((32, 'i686'), (64, 'x86_64')):
            exe = qa / f'tray-{bits}.exe'
            subprocess.run([arch + '-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                            Path(__file__).with_name('tray.c'), '-o', exe, '-limm32', '-luser32', '-lgdi32',
                            '-lshell32'], check=True)
            with (qa / f'wine-{bits}.log').open('w') as log:
                probe = subprocess.Popen([qa / 'wine/bin/wine', exe], env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, bufsize=0)
                try:
                    for position in ('right', 'left'):
                        checks.append(check_menu(probe, capture, bits, position))
                    # Adding/removing another tray item moves the container while the
                    # Shell icon's own allocation and synthetic click can stay stale.
                    capture.pointer(600, 300)
                    with subprocess.Popen([neighbor], env=env, stdin=subprocess.PIPE) as other:
                        checks.append(check_menu(probe, capture, bits, 'left', 'added', checks[-1]['icon'][0]))
                    assert other.returncode == 0
                    capture.pointer(600, 300)
                    checks.append(check_menu(probe, capture, bits, 'left', 'removed', checks[-1]['icon'][0]))
                    checks.append(check_menu(probe, capture, bits, 'left', 'restored'))
                    print(checks[-5:], flush=True)
                finally:
                    probe.stdin.close()
                    probe.wait(timeout=10)
                    probe.stdout.close()
                assert probe.returncode == 0
report = dict(host_desktop_used=False, account_data_used=False, extension=extension, dpi=int(dpi),
              checks=checks, passed=len(checks) == 10)
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
