#!/usr/bin/env python3
"""Check cross-process STA destruction and driver events behind a blocked input thread."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, required=True)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
runtime, output = args.runtime.resolve(strict=True), args.output.resolve()
output.mkdir(parents=True, exist_ok=False)
(output / '.wecom-frame-qa').touch()
(output / 'wine').symlink_to(runtime)
os.environ['WECOM_QA_ROOT'] = str(output)
sys.path.insert(0, str(Path(__file__).with_name('frame-composition')))
from isolated import desktop

def check_release_queue(source):
    combase = source / 'dlls/combase'
    functions = []
    for file, signature in [('marshal.c', 'static void proxy_manager_destroy(struct proxy_manager * This)'),
                            ('marshal.c', 'void apartment_release_deferred_proxies(struct apartment *apt)'),
                            ('apartment.c', 'static LRESULT CALLBACK apartment_wndproc(')]:
        code = (combase / file).read_text()
        start = code.rindex(signature)
        functions.append(code[start:code.index('\n}', start) + 2])
    (output / 'sta-release.inc').write_text('\n\n'.join(functions) + '\n')
    test = output / 'sta-release-queue'
    subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Werror', '-I', source / 'include', '-I', output,
                    Path(__file__).with_name('sta-release-queue.c'), '-o', test], check=True)
    subprocess.run([test], check=True)


check_release_queue(args.source)
with desktop(output, bare=True) as env:
    env.update(WINEPREFIX=str(output / 'prefix'), WINEDEBUG='-all')
    for compiler, bits in [('i686-w64-mingw32-gcc', '32'), ('x86_64-w64-mingw32-gcc', '64')]:
        for source, libs, modes in [
                ('sta-window-release', ['-municode', '-lole32', '-lshlwapi', '-luuid'],
                 ['posted', 'sync', 'nested', 'shutdown']),
                ('shared-input-wait', [], [None])]:
            executable = output / f'{source}-{bits}.exe'
            subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror',
                            str(Path(__file__).with_name(source + '.c')), '-o', executable,
                            '-luser32', *libs], check=True)
            for mode in modes:
                print(bits, source, mode or '', flush=True)
                subprocess.run([runtime / 'bin/wine', executable, *([mode] if mode else [])],
                               env=env, check=True, timeout=20)
