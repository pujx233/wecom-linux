"""Check the first GL frame presented after a resize by another process."""
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from isolated import desktop


def popup_pixel(env, window, y):
    # GetPixel only exposes RGB. Read the native ARGB surface before compositing.
    x = C.CDLL('libX11.so.6')
    x.XOpenDisplay.restype = C.c_void_p
    x.XGetImage.restype = C.c_void_p
    x.XGetPixel.restype = C.c_ulong
    with patch.dict(os.environ, XAUTHORITY=env['XAUTHORITY']):
        display = C.c_void_p(x.XOpenDisplay(env['DISPLAY'].encode()))
    assert display
    try:
        image = C.c_void_p(x.XGetImage(display, C.c_ulong(window), 110, y, 1, 1, C.c_ulong(-1), 2))
        assert image
        try:
            return x.XGetPixel(image, 0, 0)
        finally:
            x.XDestroyImage(image)
    finally:
        x.XCloseDisplay(display)


qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine = qa / 'wine/bin/wine'
app = qa / 'foreign-gl.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                Path(__file__).with_name('foreign-gl.c'), '-o', app, '-lopengl32', '-lgdi32', '-luser32'],
               check=True)
with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    popup_env = env | dict(WINE_X11_FIXED_TRANSIENT_ARGB='1', WINE_X11_OWNED_FRAME='1',
                           WINE_X11_FRAME_ATTACHED_CLASSES='TitleBarWindow',
                           WINE_X11_FRAME_CAPTION_CLASSES='TitleBarWindow')
    with subprocess.Popen([wine, app, 'popup'], env=popup_env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            for line in proc.stdout:
                if line.startswith('popup '):
                    body, title = map(int, line.split()[1:])
                    argb = popup_pixel(env, body, 110)
                    caption = popup_pixel(env, title, 20)
                    break
            else:
                raise RuntimeError('No native popup after GL presentation')
        finally:
            proc.communicate('quit', timeout=10)
        assert proc.returncode == 0
    subprocess.run([wine, 'reg', 'add', r'HKCU\Software\Wine\X11 Driver', '/v', 'ClientSideGraphics',
                    '/t', 'REG_SZ', '/d', 'N', '/f'], env=env, check=True, timeout=90)
    frames = subprocess.check_output([wine, app], env=env, timeout=35, text=True).splitlines()
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)

# Each row contains the COLORREF inside the original bounds and at the far corner.
# In frame 1 only, the owner expands the child between glFinish and SwapBuffers.
expected = ['frame 0 ff ff', 'frame 1 ff00 ff00', 'frame 2 ff0000 ff0000']
result = {'expected': expected, 'observed': frames, 'popup_argb': hex(argb),
          'caption_argb': hex(caption),
          'passed': frames == expected and argb == 0xff0000ff and caption == 0xff0101ff}
(qa / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
if not result['passed']:
    raise SystemExit(f'Unexpected GL frame colors: {result}')
