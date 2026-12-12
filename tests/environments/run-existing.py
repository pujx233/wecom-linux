#!/usr/bin/env python3
"""Run frame fixtures against the selected VM desktop without spawning another compositor."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

from PIL import Image, ImageGrab

assert Path('/etc/wecom-repro-profile').is_file(), 'Run only in the disposable VM'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--prefix', type=Path, required=True, help='Idle blank prefix created in the VM')
parser.add_argument('--desktop', choices=['x11', 'kwin'], required=True)
parser.add_argument('--keep-prefixes', action='store_true', help='Retain the successful case prefix')
parser.add_argument('runner', choices=['frame-roles', 'create-reparent', 'attached-anchor',
                                     'resize-drawable', 'frame-sync', 'host-reentry'])
parser.add_argument('arguments', nargs=argparse.REMAINDER)
args = parser.parse_args()
qa = args.output.resolve()
runtime = args.runtime.resolve(strict=True)
tests = Path(__file__).resolve().parents[1] / 'frame-composition'
assert args.prefix.resolve().is_relative_to(Path.home() / 'qa'), 'Use the VM-owned blank prefix'
assert (args.prefix / 'system.reg').is_file()
sys.path.insert(0, str(tests))
import isolated
import screencast


@contextmanager
def desktop(root, *unused, **options):
    assert root.resolve() == qa
    shutil.copytree(args.prefix, root / 'prefix', symlinks=True)
    env = os.environ | {'DBUS_SYSTEM_BUS_ADDRESS': 'unix:path=' + str(root / 'no-system-bus')}
    keys = ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS',
            'XDG_SESSION_TYPE', 'XDG_CURRENT_DESKTOP')
    (root / 'vm-desktop.json').write_text(json.dumps({key: env.get(key) for key in keys}, indent=2) + '\n')
    yield env


@contextmanager
def recording(root, env, name, **options):
    def capture(target):
        target = Path(target)
        if args.desktop == 'x11':
            ImageGrab.grab(xdisplay=env['DISPLAY']).save(target)
        else:
            output = json.loads(subprocess.check_output(['kscreen-doctor', '-j'], env=env, text=True))
            width = max(item['pos']['x'] + round(item['size']['width'] / item['scale'])
                        for item in output['outputs'] if item['enabled'])
            height = max(item['pos']['y'] + round(item['size']['height'] / item['scale'])
                         for item in output['outputs'] if item['enabled'])
            subprocess.run([sys.executable, str(tests / 'kwin-capture.py'), str(target),
                            '--area', '0', '0', str(width), str(height)], env=env, check=True)
            xrandr = subprocess.check_output(['xrandr', '--current'], env=env, text=True)
            native = tuple(map(int, re.search(r'current (\d+) x (\d+)', xrandr).groups()))
            with Image.open(target) as image:
                transform = {'logical_capture_size': list(image.size), 'xwayland_size': list(native),
                             'scale_x': native[0] / image.width, 'scale_y': native[1] / image.height,
                             'outputs': output['outputs'], 'resampling': 'nearest'}
                image.resize(native, Image.Resampling.NEAREST).save(target)
            target.with_suffix('.transform.json').write_text(json.dumps(transform, indent=2) + '\n')
    yield capture


isolated.desktop = desktop
screencast.recording = recording
os.environ['WECOM_QA_ROOT'] = str(qa)
direct = args.runner in ('frame-roles', 'create-reparent', 'resize-drawable')
if direct:
    qa.mkdir(parents=True, exist_ok=False)
    (qa / '.wecom-frame-qa').touch()
    (qa / 'wine').symlink_to(runtime, target_is_directory=True)
    options = []
else:
    options = ['--runtime', str(runtime), '--output', str(qa)]
if args.desktop == 'kwin':
    os.environ['WECOM_QA_ROOT'] = str(qa)
sys.argv = [str(tests / f'run-{args.runner}.py'), *options, *args.arguments]
successful = False
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
    successful = True
except SystemExit as result:
    successful = result.code in (None, 0)
    if not successful:
        raise
finally:
    if successful and not args.keep_prefixes:
        prefix = qa / 'prefix'
        assert qa.is_relative_to(Path.home() / 'qa') and (qa / '.wecom-frame-qa').is_file()
        assert prefix.is_dir() and not prefix.is_symlink()
        env = os.environ | {'WINEPREFIX': str(prefix)}
        subprocess.run([str(runtime / 'bin/wineserver'), '-w'], env=env, check=True, timeout=10)
        marker = b'WINEPREFIX=' + os.fsencode(prefix)
        active = []
        for process in Path('/proc').iterdir():
            if not process.name.isdigit():
                continue
            try:
                if marker in (process / 'environ').read_bytes().split(b'\0'):
                    active.append(process.name)
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                pass
        assert not active, f'Fixture processes still use {prefix}: {active}'
        shutil.rmtree(prefix)
