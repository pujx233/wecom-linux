"""Build and inspect the Win32 UI probe used by packaged client tests."""
import json
from pathlib import Path
import subprocess


def build_probe(qa, bits=64):
    arch = {32: 'i686', 64: 'x86_64'}[bits]
    probe = qa / ('ui-environment32.exe' if bits == 32 else 'ui-environment.exe')
    subprocess.run([f'{arch}-w64-mingw32-gcc', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-Wno-missing-field-initializers', Path(__file__).with_name('ui-environment.c'),
                    '-o', probe, '-luser32', '-lgdi32', '-lcomdlg32', '-lshell32'], check=True)
    return probe


def login_windows(files, probe, env):
    target = probe.with_name('inspect.jsonl')
    with target.open('w') as out, probe.with_name('inspect.log').open('a') as err:
        subprocess.run([files / 'wine/bin/wine', probe, 'inspect'], env=env,
                       stdout=out, stderr=err, check=True, timeout=20)
    windows = (json.loads(line) for line in target.read_text().splitlines() if line.startswith('{'))
    return [window for window in windows if window['class'] == 'WeChatLogin']
