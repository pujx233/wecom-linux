"""Keep the active preedit on caret recreation and cancel only an editor transfer."""
from pathlib import Path
import os
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'frame-composition'))
from isolated import desktop


def prepare(qa):
    app = qa / 'caret.exe'
    subprocess.run(['i686-w64-mingw32-gcc', '-O2', '-Wall', '-Werror', Path(__file__).with_name('caret.c'),
                    '-o', app, '-limm32', '-lgdi32', '-luser32'], check=True)
    return app


qa = Path(os.environ['WECOM_QA_ROOT']).resolve()
wine = qa / 'wine/bin/wine'
app = prepare(qa)
rime = '--rime' in sys.argv
if rime:
    for key in ('IBUS_ADDRESS', 'IBUS_DAEMON_PID', 'IBUS_ADDRESS_FILE', 'IBUS_SOCKET_PATH'):
        os.environ.pop(key, None)
    os.environ.update(HOME=str(qa), LANG='zh_CN.UTF-8', LC_ALL='zh_CN.UTF-8',
                      XDG_CURRENT_DESKTOP='GNOME', XDG_SESSION_TYPE='wayland')
with desktop(qa, size='3200x2000' if rime else '1600x1000', second_monitor='2560x1440' if rime else None, allow_eval=rime) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(qa / 'wine/bin/wineserver'), WINEDEBUG='-all',
               WINE_X11_OWNED_FRAME='1', WINE_IME_WINDOWLESS_CLASS='WeWorkWindow',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    if rime:
        from rime_panel import cross_monitors
        subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
        cross_monitors(qa, env, wine, app)
    else:
        for name in ('edit', 'transfer', 'unrelated'):
            print(name, flush=True)
            options = {'WINE_IME_WINDOWLESS_CLASS': 'OtherWindow'} if name == 'unrelated' else {}
            subprocess.run([wine, app, name], cwd=qa, env=env | options, timeout=20, check=True)
    subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=30)
