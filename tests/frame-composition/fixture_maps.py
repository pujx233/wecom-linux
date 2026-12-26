"""Find the Wine process that owns a test window, including WoW64 launches through start.exe."""
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess


def window_runtime(frame, env, runtime, executable='fixture.exe'):
    text = subprocess.check_output(['xprop', '-id', str(frame), '_NET_WM_PID'], env=env, text=True, timeout=3)
    process = Path('/proc') / re.search(r'=\s*(\d+)', text)[1]
    assert os.fsencode('WINEPREFIX=' + env['WINEPREFIX']) in (process / 'environ').read_bytes().split(b'\0')
    command = (process / 'cmdline').read_bytes().partition(b'\0')[0]
    name = PureWindowsPath(os.fsdecode(command)).name
    assert name.casefold() == executable.casefold(), (process, name, executable)
    lines = (process / 'maps').read_text().splitlines()
    paths = sorted({line.split(None, 5)[5] for line in lines if
                    '/lib/wine/' in line and ('winex11' in line or 'win32u' in line)})
    for module in ('win32u.so', 'winex11.so'):
        expected = runtime / 'lib/wine/x86_64-unix' / module
        assert any(Path(path).samefile(expected) for path in paths), (expected, paths)
    return paths
