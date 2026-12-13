#!/usr/bin/env python3
"""Check nested job shutdown without sharing the real desktop or Wine prefix."""
import argparse
import os
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
args = parser.parse_args()
output = args.output.resolve()
output.mkdir(parents=True, exist_ok=False, mode=0o700)
wine = args.runtime.resolve() / 'bin/wine'
server = wine.with_name('wineserver')
env = {name: os.environ[name] for name in ('PATH', 'USER', 'LANG') if name in os.environ}
env.update(WINEPREFIX=str(output / 'prefix'), WINESERVER=str(server), WINEDEBUG='-all',
           HOME=str(output), XDG_RUNTIME_DIR=str(output),
           WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=')
try:
    subprocess.run([wine, 'wineboot', '-u'], env=env, timeout=90, check=True)
    for compiler in ('i686-w64-mingw32-gcc', 'x86_64-w64-mingw32-gcc'):
        program = output / (compiler.split('-')[0] + '.exe')
        subprocess.run([compiler, '-Wall', '-Wextra', '-Werror', '-O2',
                        Path(__file__).with_suffix('.c'), '-o', program], check=True)
        subprocess.run([wine, program], env=env, check=True, timeout=20)
finally:
    subprocess.run([server, '-k'], env=env, timeout=10)
    subprocess.run([server, '-w'], env=env, timeout=10)
