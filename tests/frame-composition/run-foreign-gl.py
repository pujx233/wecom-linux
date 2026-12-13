"""Check the first GL frame presented after a resize by another process."""
import json
import os
from pathlib import Path
import subprocess

from isolated import desktop

qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine = qa / 'wine/bin/wine'
app = qa / 'foreign-gl.exe'
subprocess.run(['x86_64-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                Path(__file__).with_name('foreign-gl.c'), '-o', app, '-lopengl32', '-lgdi32', '-luser32'],
               check=True)
with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    subprocess.run([wine, 'reg', 'add', r'HKCU\Software\Wine\X11 Driver', '/v', 'ClientSideGraphics',
                    '/t', 'REG_SZ', '/d', 'N', '/f'], env=env, check=True, timeout=90)
    frames = subprocess.check_output([wine, app], env=env, timeout=35, text=True).splitlines()
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)

# Each row contains the COLORREF inside the original bounds and at the far corner.
# In frame 1 only, the owner expands the child between glFinish and SwapBuffers.
expected = ['frame 0 ff ff', 'frame 1 ff00 ff00', 'frame 2 ff0000 ff0000']
result = {'expected': expected, 'observed': frames, 'passed': frames == expected}
(qa / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
if not result['passed']:
    raise SystemExit(f'Unexpected GL frame colors: {frames}')
