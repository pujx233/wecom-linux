"""Check owned popup ordering at normal and topmost layer boundaries."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from isolated import desktop

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--bits', choices=('32', '64'), required=True)
args = parser.parse_args()
qa, runtime = args.output.resolve(), args.runtime.resolve()
qa.mkdir(parents=True, exist_ok=False)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(runtime)
os.environ['WECOM_QA_ROOT'] = str(qa)
source = Path(__file__).with_name('owner-order.c')
compiler = ('i686' if args.bits == '32' else 'x86_64') + '-w64-mingw32-gcc'
subprocess.run([compiler, '-O2', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(qa / 'order.exe'),
                '-luser32', '-lgdi32'], check=True)
report = dict(bits=args.bits, cases=[], runtime=str(runtime), runtime_sha256={},
              fixture_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
for module in ('win32u.so', 'winex11.so'):
    report['runtime_sha256'][module] = hashlib.sha256(
        (runtime / 'lib/wine/x86_64-unix' / module).read_bytes()).hexdigest()
with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'), WINEDEBUG='-all,+win',
               WINE_X11_OWNED_FRAME='1', WINE_X11_FRAME_ATTACHED_CLASSES='OwnerOrderPopup',
               WINEDLLOVERRIDES='winewayland.drv=d;mscoree,mshtml,winemenubuilder=')
    try:
        for scenario in ('normal-adjacent', 'normal-boundary', 'normal-top', 'topmost-owner'):
            command = [str(runtime / 'bin/wine'), str(qa / 'order.exe'), scenario]
            with (qa / (scenario + '.log')).open('w') as log:
                result = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE, stderr=log, timeout=20)
            (qa / (scenario + '.jsonl')).write_text(result.stdout)
            stages = [json.loads(line) for line in result.stdout.splitlines()]
            for stage in stages:
                windows = {window['name']: window for window in stage['windows']}
                owner, popup, guard = (windows[name] for name in ('owner', 'popup', 'guard'))
                expected_topmost = scenario == 'topmost-owner' or (
                    scenario in ('normal-adjacent', 'normal-boundary') and stage['stage'] == 'created')
                passed = result.returncode == 0 and stage['operation_result']
                passed &= bool(popup['exstyle'] & 8) == expected_topmost
                passed &= bool(owner['exstyle'] & 8) == (scenario == 'topmost-owner')
                passed &= popup['owner'] == owner['hwnd'] and popup['rank'] < owner['rank']
                if guard['hwnd']:
                    passed &= bool(guard['exstyle'] & 8) == (scenario != 'topmost-owner')
                    if scenario == 'topmost-owner':
                        passed &= owner['rank'] < guard['rank']
                    elif not expected_topmost:
                        passed &= guard['rank'] < popup['rank']
                report['cases'].append(dict(name=scenario + '-' + stage['stage'], state=stage,
                                           passed=bool(passed)))
            if not stages:
                report['cases'].append(dict(name=scenario, exit_code=result.returncode, passed=False))
    finally:
        subprocess.run([env['WINESERVER'], '-k'], env=env)
        subprocess.run([env['WINESERVER'], '-w'], env=env, check=True, timeout=10)
report['passed'] = len(report['cases']) == 12 and all(case['passed'] for case in report['cases'])
(qa / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
raise SystemExit(0 if report['passed'] else 1)
