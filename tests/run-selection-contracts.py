#!/usr/bin/env python3
"""Check typed file selections and automatic activation with the packaged Wine."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent / 'frame-composition'))
from isolated import desktop

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
runtime = args.runtime.resolve()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)
(root / '.wecom-frame-qa').touch()
(root / 'wine').symlink_to(runtime)
os.environ['WECOM_QA_ROOT'] = str(root)
report = {'account_used': False, 'host_desktop_used': False, 'cases': [], 'components': {}}
here = Path(__file__).parent
for bits, compiler in [('32', 'i686'), ('64', 'x86_64')]:
    for name, language, extra in [('file-selection', 'g++', ['-municode', '-static-libstdc++',
                                                          '-lole32', '-lshell32', '-luuid']),
                                  ('noactivate-selection', 'gcc', [])]:
        source = here / (name + ('.cpp' if language == 'g++' else '.c'))
        subprocess.run([compiler + '-w64-mingw32-' + language, '-O2', '-Wall', '-Wextra',
                        '-Wno-unused-parameter', '-static-libgcc', str(source),
                        '-o', str(root / (name + bits + '.exe')), *extra], check=True)
    for module in ['comdlg32.dll', 'shell32.dll']:
        path = runtime / 'lib/wine' / ('i386-windows' if bits == '32' else 'x86_64-windows') / module
        report['components'][module + bits] = hashlib.sha256(path.read_bytes()).hexdigest()
path = runtime / 'lib/wine/x86_64-unix/win32u.so'
report['components']['win32u.so'] = hashlib.sha256(path.read_bytes()).hexdigest()
files = root / 'files'
(files / 'sub').mkdir(parents=True)
for name in ['first.txt', 'second file.txt', '中文 文件.txt', 'sub/inner.txt']:
    (files / name).write_text('Selection contract fixture\n')
with desktop(root, bare=True) as env:
    env.update(WINEPREFIX=str(root / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
               WINEDEBUG='-all', WINE_NATIVE_FILE_DIALOGS='0')
    # The packaged prefix contains real directories, including the account under Documents.
    profile = root / 'prefix/drive_c/users' / getpass.getuser()
    for place in ('Desktop', 'Documents'):
        folder = profile / place
        if folder.is_symlink():
            folder.unlink()
        folder.mkdir(exist_ok=True)
    marker = profile / 'Documents/WXWork/test-account'
    marker.parent.mkdir()
    marker.write_bytes(b'unchanged')
    home = root / 'home'
    env['HOME'] = str(home)
    (home / '我的文档').mkdir(parents=True)
    (files / '我的桌面').mkdir()
    downloads, pictures = home / '我的下载', files / '我的图片'
    # Use the same names as in the initial folder so only the exact selected path distinguishes navigation.
    for target, name in ((downloads, 'first.txt'), (pictures, 'second file.txt')):
        target.mkdir()
        (target / name).touch()
    (Path(env['XDG_CONFIG_HOME']) / 'user-dirs.dirs').write_text(
        'XDG_DOCUMENTS_DIR="$HOME/我的文档"\n'
        f'XDG_DESKTOP_DIR="{files}/我的桌面"\n'
        'XDG_DOWNLOAD_DIR="$HOME/我的下载"\n'
        f'XDG_PICTURES_DIR="{pictures}"\n')
    for bits in ['32', '64']:
        for name in ['file-selection', 'noactivate-selection']:
            command = [str(runtime / 'bin/wine'), str(root / (name + bits + '.exe'))]
            if name == 'file-selection':
                for folder in (files, home / '我的文档', files / '我的桌面', downloads, pictures):
                    command.append('Z:' + str(folder).replace('/', chr(92)))
            log = root / (name + bits + '.log')
            with log.open('w') as stream:
                result = subprocess.run(command, env=env, stdout=stream, stderr=stream, timeout=45)
            text = log.read_text()
            report['cases'].append({'name': name, 'bits': bits, 'exit_code': result.returncode,
                                    'passed': result.returncode == 0 and 'failures=0' in text,
                                    'stdout': text})
    assert marker.read_bytes() == b'unchanged'
    assert not (home / '我的文档/WXWork').exists()
report['passed'] = len(report['cases']) == 4 and all(case['passed'] for case in report['cases'])
(root / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'passed': report['passed'], 'report': str(root / 'result.json')}))
raise SystemExit(0 if report['passed'] else 1)
