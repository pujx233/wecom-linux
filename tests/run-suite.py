#!/usr/bin/env python3
"""Run the Wine and launcher regression groups in separate, account-free directories."""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
PACKAGING = HERE.parent / 'packaging'
sys.path.insert(0, str(PACKAGING))
from package import digest, digest_launcher, digest_runtime


def verify_runtime(files, manifest, report):
    report['runtime_verified'] = False
    report['runtime_manifest'] = str(manifest.resolve())
    differences = report['runtime_mismatches'] = {}
    try:
        spec = json.loads((PACKAGING / 'release.json').read_text())
        pinned = json.loads(manifest.read_text())
        hashes = pinned['artifacts_sha256'] if 'artifacts_sha256' in pinned else pinned['runtime_sha256']
        if not isinstance(hashes, dict):
            raise ValueError('Expected a component name to SHA256 mapping')
        for name, relative in spec['wine_components'].items():
            path = files / relative
            actual = digest(path) if path.is_file() else None
            report['runtime_sha256'][name] = actual
            if not actual or hashes.get(name) != actual:
                differences[name] = {'expected': hashes.get(name), 'actual': actual}
        report['wine_runtime_sha256'] = digest_runtime(files / 'wine')
        if 'launcher_sha256' in pinned:
            report['launcher_sha256'] = digest_launcher(files)
        for name in ('wine_runtime_sha256', 'launcher_sha256'):
            if report.get(name) != pinned.get(name):
                differences[name] = {'expected': pinned.get(name), 'actual': report[name]}
    except (KeyError, OSError, TypeError, ValueError) as error:
        report['verification_error'] = str(error)
        return False
    report['runtime_verified'] = not differences
    return not differences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--files', required=True, type=Path, help='Prepared package files directory')
    parser.add_argument('--source', required=True, type=Path, help='Patched Wine source tree')
    parser.add_argument('--xlib-source', type=Path, default=HERE.parents[1] / 'libX11-wecom-source.tar.zst',
                        help='Matching private libX11 source directory or bundled archive')
    parser.add_argument('--output', required=True, type=Path, help='New result directory')
    parser.add_argument('--previous-files', type=Path, help='Previous package files for the upgrade test')
    parser.add_argument('--runtime-manifest', type=Path,
                        help='Pinned component hashes for the selected runtime')
    parser.add_argument('--case', action='append', help='Run only the named groups; may be repeated')
    parser.add_argument('--list-cases', action='store_true', help='List the registered groups without running them')
    parser.add_argument('--camera', action='store_true',
                        help='Include format enumeration; requires an available camera')
    parser.add_argument('--keep-prefixes', action='store_true', help="Keep successful groups' disposable Wine prefixes")
    args = parser.parse_args()
    files, source, output = args.files.resolve(), args.source.resolve(), args.output.resolve()
    wine = files / 'wine'
    manifest = args.runtime_manifest or PACKAGING / 'packaged-runtime.json'
    features = {name: os.environ.get(name) or '1'
                for name in ('WECOM_SHARED_CEF_IMAGE', 'WECOM_SHARED_PE_IMAGE')}
    cases = {}

    def add(name, script, arguments=(), env=None, prepare=False):
        cases[name] = (script, [str(a) for a in arguments], env or {}, prepare)

    add('launcher', 'launcher-startup.py', ['--files', files])
    add('display-dpi', 'display-dpi.py')
    add('initial-thread-dpi', 'run-initial-thread-dpi.py',
        ['--runtime', wine, '--output', output / 'initial-thread-dpi'])
    add('dpi-message', 'run-dpi-message.py', ['--runtime', wine, '--output', output / 'dpi-message'])
    add('dynamic-display-dpi', 'frame-composition/run-dynamic-display-dpi.py',
        ['--runtime', wine, '--output', output / 'dynamic-display-dpi'])
    add('dynamic-display-dpi-extents', 'frame-composition/run-dynamic-display-dpi.py',
        ['--runtime', wine, '--output', output / 'dynamic-display-dpi-extents', '--external-caption'])
    add('dynamic-display-dpi-pm', 'frame-composition/run-dynamic-display-dpi.py',
        ['--runtime', wine, '--output', output / 'dynamic-display-dpi-pm', '--pm-only',
         '--state', 'maximized', '--state', 'minimized', '--restore-mode', 'both'])
    for bits in ('32', '64'):
        for name in ('frame-dpi-constraints', 'flash-attention', 'frame-configure-ack',
                     'state-refresh-dpi', 'attached-dpi-anchor', 'offscreen-dpi'):
            case = name + '-' + bits
            add(case, 'frame-composition/run-' + name + '.py',
                ['--runtime', wine, '--output', output / case, '--bits', bits])
    add('selection-contracts', 'run-selection-contracts.py',
        ['--runtime', wine, '--output', output / 'selection-contracts'])
    add('launcher-clean', 'launcher-startup.py', ['--files', files, '--clean-env'])
    add('ibus-supervision', 'ibus-supervision.py', ['--script', files / 'template/wecom-compat/scripts/ibus-xim.py'])
    version = ''
    if not args.list_cases and (not args.case or {'cef-image-cache', 'pe-image-cache'}.intersection(args.case)):
        version = (files / 'application-version').read_text().split()[0]
    cef_arguments = ['--runtime', wine, '--output', output / 'cef-image-cache', '--cef-dir',
                     files / 'template/drive_c/Program Files (x86)/WXWork' / version / 'compatible_web']
    if args.previous_files:
        cef_arguments += ['--baseline-runtime', args.previous_files / 'wine']
    add('cef-image-cache', 'cef-image-cache/run.py', cef_arguments)
    add('pe-image-cache', 'pe-image-cache/run.py', ['--runtime', wine, '--output', output / 'pe-image-cache',
        '--resource-dir', files / 'template/drive_c/Program Files (x86)/WXWork' / version])
    add('native-size', 'frame-composition/run-native-size.py', ['--source', source, '--out', output / 'native-size'])
    add('frame-compositor', 'frame-composition/run-frame-compositor.py',
        ['--source', source, '--runtime', wine, '--output', output / 'frame-compositor'])
    for bits in ('32', '64'):
        for label, scale in [('100', '1'), ('133', '1.3333333333333333'), ('200', '2')]:
            add('frame-resize-input-' + bits + '-' + label, 'frame-composition/run-frame-resize-input.py',
                ['--bits', bits, '--scale', scale], prepare=True)
    add('surface-commit', 'frame-composition/run-surface-commit-routing.py',
        ['--source', source, '--runtime', wine, '--output', output / 'surface-commit'])
    add('surface-transition', 'run-surface-transition.py',
        ['--runtime', wine, '--output', output / 'surface-transition'])
    add('surface-lock', 'draw-completion/run-surface-region-lock.py',
        [source / 'dlls/win32u/window.c', output / 'surface-lock/result.json'])
    add('pnp-queue', 'pnp-relations/run-queue.py', ['--source', source, '--output', output / 'pnp-queue'])
    add('bluetooth-names', 'bluetooth-names.py', ['--source', source, '--output', output / 'bluetooth-names'])
    add('winebth-registry', 'winebth-registry.py', ['--scripts', files / 'template/wecom-compat/scripts'])
    add('software-licensing', 'software-licensing/run.py',
        ['--runtime', wine, '--output', output / 'software-licensing'])
    add('systray', 'systray/run.py', ['--runtime', wine, '--output', output / 'systray'])
    add('notifications', 'systray/run-notifications.py', ['--runtime', wine, '--output', output / 'notifications'])
    add('preview-shadow', 'preview-shadow/run.py',
        ['--runtime', wine, '--output', output / 'preview-shadow'])
    add('udisks', 'udisks-dbus/run-match.py',
        ['--source', source / 'dlls/mountmgr.sys/dbus.c', '--out', output / 'udisks'])
    for bits in ('32', '64'):
        name = 'pnp-' + bits
        add(name, 'pnp-relations/run-properties.py', ['--wine', wine, '--out', output / name, '--bits', bits])
    for name, script in [('popup', 'run-regression.py'), ('foreign-dc', 'dc-regression.py')]:
        add(name, script, ['--runtime', wine, '--output', output / name])
    add('popup-owned-frame', 'run-regression.py',
        ['--runtime', wine, '--output', output / 'popup-owned-frame', '--owned-frame'])
    for bits in ('32', '64'):
        name = 'cursor-' + bits
        add(name, 'cursor-regression.py', ['--wine', wine, '--manifest', manifest,
                                         '--exe', output / ('cursor-' + bits + '.exe'), '--out', output / name])
    add('message-waits', 'run-message-waits.py',
        ['--runtime', wine, '--source', source, '--output', output / 'message-waits'])
    add('mouse-queue', 'run-mouse-queue.py', ['--runtime', wine, '--output', output / 'mouse-queue'])
    add('xim-callbacks', 'run-xim-callbacks.py',
        ['--runtime', wine, '--source', args.xlib_source, '--output', output / 'xim-callbacks'])
    add('clipboard-ole', 'run-clipboard-ole.py', ['--runtime', wine, '--output', output / 'clipboard-ole'])
    add('gdiplus', 'run-gdiplus.py', ['--runtime', wine, '--output', output / 'gdiplus'])
    if args.camera:
        add('camera', 'run-camera-media-type.py', ['--runtime', wine, '--output', output / 'camera'])
    for bits in ('32', '64'):
        add('workspace-state-' + bits, 'frame-composition/run-workspace-state.py',
            ['--runtime', wine, '--output', output / ('workspace-state-' + bits), '--bits', bits])
        add('popup-focus-' + bits, 'frame-composition/run-popup-focus.py', ['--bits', bits], prepare=True)
        for name, extra in [('restore-focus-', []), ('restore-foreground-', ['--foreground-first'])]:
            case = name + bits
            add(case, 'frame-composition/run-restore-focus.py',
                ['--runtime', wine, '--output', output / case, '--bits', bits, *extra])
    for name, extra in [('first', []), ('cancel', ['--cancel'])]:
        add(name, 'frame-composition/run-first-transaction.py', [output / name, wine, name, *extra],
            {'WECOM_QA_SCALE': '2'})
    for name, extra in [('owned-placement', []), ('owned-placement-transparent', ['--transparent'])]:
        add(name, 'frame-composition/run-owned-placement.py',
            ['--runtime', wine, '--output', output / name, '--shared-frame', *extra])
    for name, scale, extra in [('first-odd-1', '1', []), ('first-odd-2', '2', []),
                                ('cancel-odd-2', '2', ['--cancel'])]:
        add(name, 'frame-composition/run-first-transaction.py',
            [output / name, wine, name, '--odd-size', '--compact', *extra], {'WECOM_QA_SCALE': scale})
    for bits in ('32', '64'):
        for name, script in [('anchor', 'attached-anchor'), ('host-reentry', 'host-reentry'),
                             ('state-refresh', 'state-refresh'), ('paint-resume', 'paint-resume'),
                             ('frame-remap', 'frame-remap'),
                             ('odd-geometry', 'odd-geometry')]:
            case = name + '-' + bits
            add(case, 'frame-composition/run-' + script + '.py',
                ['--runtime', wine, '--output', output / case, '--bits', bits])
        case = 'maximized-remap-' + bits
        add(case, 'frame-composition/run-frame-remap.py',
            ['--runtime', wine, '--output', output / case, '--bits', bits, '--full-workarea'])
    add('roles-32', 'frame-composition/run-frame-roles.py', ['--bits', '32'], prepare=True)
    for bits in ('32', '64'):
        add('roles-input-' + bits, 'frame-composition/run-frame-roles.py',
            ['--bits', bits, '--input-only'], prepare=True)
        add('owner-order-' + bits, 'frame-composition/run-owner-order.py',
            ['--runtime', wine, '--output', output / ('owner-order-' + bits), '--bits', bits])
    for name, script in [('frame-sync', 'frame-sync'),
                         ('frame-reuse', 'frame-sync-reuse'), ('shape', 'shape-clip')]:
        add(name, 'frame-composition/run-' + script + '.py', ['--runtime', wine, '--output', output / name])
    add('own-dc', 'draw-completion/run-own-dc-caret.py', ['--runtime', wine, '--output', output / 'own-dc'])
    for name, script, env in [
        ('resize', 'resize-drawable', {}), ('extents-move', 'resize-extents', {}),
        ('extents-no-ack', 'resize-extents', {'WECOM_QA_NO_EXTENDED_SYNC': '1'}),
        ('extents-still', 'resize-extents', {'WECOM_QA_STATIONARY': '1'}),
        ('extents-direct', 'resize-extents', {'WECOM_QA_DELAY_WM': '0'}),
        ('extents-native-gdi', 'resize-extents', {'WECOM_QA_DIRECT_GDI': '1'}),
        ('extents-native-dc', 'resize-extents', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_DIRECT_DC': '1'}),
        ('extents-native-child-dc', 'resize-extents', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_CHILD_DC': '1'}),
        ('extents-native-foreign-dc', 'resize-extents', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_FOREIGN_DC': '1'}),
        ('foreign', 'foreign-frame', {}), ('roles', 'frame-roles', {}),
        ('input', 'popup-input', {}), ('create', 'create-reparent', {}),
        ('cards', 'card-stack', {}), ('display-removal', 'display-removal', {}),
        ('display-removal-resize', 'display-removal', {'WECOM_HOTPLUG_PENDING': 'resize'}),
        ('display-removal-move', 'display-removal', {'WECOM_HOTPLUG_PENDING': 'move'}),
        ('display-removal-update', 'display-removal', {'WECOM_HOTPLUG_PENDING': 'update'}),
        ('display-removal-minimized', 'display-removal', {'WECOM_HOTPLUG_MINIMIZED': '1'})]:
        add(name, 'frame-composition/run-' + script + '.py', env=env, prepare=True)
    for scale in ('1', '2'):
        add('maximize-' + scale, 'frame-composition/run-maximize.py', ['--scale', scale], prepare=True)
        add('workarea-' + scale, 'frame-composition/run-maximize.py',
            ['--scale', scale, '--workarea-cycle'], prepare=True)
        add('workarea-layout-' + scale, 'frame-composition/run-maximize.py',
            ['--scale', scale, '--workarea-cycle', '--repeat-maximized-rect'], prepare=True)
        add('fullscreen-' + scale, 'frame-composition/run-maximize.py',
            ['--scale', scale, '--workarea-cycle', '--fullscreen'], prepare=True)
        add('host-state-' + scale, 'frame-composition/run-maximize.py',
            ['--scale', scale, '--workarea-cycle', '--host-state-cycle', '--fullscreen'], prepare=True)
    for name, extra in [
        ('ime-96', ['--dpi', '96']), ('ime-192', ['--dpi', '192']),
        ('ime-unaware', ['--dpi', '192', '--awareness', 'unaware']),
        ('ime-32', ['--dpi', '192', '--bits', '32']),
        ('ime-plain', ['--dpi', '192', '--frame', '0', '--candidate']),
        ('ime-position', ['--dpi', '192', '--preedit', 'position']),
        ('ime-mixed', ['--mixed-scale', '--candidate']), ('ime-candidate', ['--candidate']),
        ('ime-candidate-32', ['--bits', '32', '--candidate']),
        ('ime-candidate-96', ['--dpi', '96', '--candidate']),
        ('ime-candidate-unaware', ['--awareness', 'unaware', '--candidate'])]:
        add(name, 'ime-position/run-isolated.py',
            ['--runtime', wine, '--output', output / name, '--name', 'run', *extra])
    for parent_bits, child_bits in [('32', '32'), ('32', '64'), ('64', '32'), ('64', '64')]:
        name = 'ime-process-' + parent_bits + '-' + child_bits
        add(name, 'ime-position/run-process.py',
            ['--runtime', wine, '--source', source, '--output', output / name,
             '--parent-bits', parent_bits, '--child-bits', child_bits, '--queue-probe'])
    add('xim-lifecycle', 'ime-position/run-xim-lifecycle.py',
        ['--source', source, '--output', output / 'xim-lifecycle'])
    add('xim-stock-hook-control', 'ime-position/run-reconnect.py',
        ['--runtime', wine, '--output', output / 'xim-stock-hook-control', '--one-shot-frontend', '--rounds', '2'])
    for bits in ('32', '64'):
        name = 'xim-reconnect-' + bits
        add(name, 'ime-position/run-reconnect.py',
            ['--runtime', wine, '--output', output / name, '--bits', bits])
        name = 'ime-gnome-restarts-' + bits
        add(name, 'ime-position/run-continuous.py',
            ['--runtime', wine, '--output', output / name, '--bits', bits, '--gnome-restarts'])
        name = 'ime-continuous-' + bits
        add(name, 'ime-position/run-continuous.py',
            ['--runtime', wine, '--output', output / name, '--bits', bits])
    add('pending-native-minimize', 'frame-composition/run-maximize.py',
        ['--scale', '1', '--case', 'negative-secondary-shadow', '--pending-native-minimize'], prepare=True)
    add('pending-native-restore', 'frame-composition/run-maximize.py',
        ['--scale', '2', '--case', 'negative-secondary-overlapped', '--pending-native-restore'], prepare=True)
    add('reentrant-fullscreen', 'frame-composition/run-maximize.py',
        ['--scale', '1', '--case', 'negative-secondary-shadow', '--reentrant-fullscreen'], prepare=True)
    add('initial-fullscreen', 'frame-composition/run-fullscreen-map.py', prepare=True)
    add('maximize-startup', 'frame-composition/run-maximize-startup.py',
        ['--runtime', wine, '--output', output / 'maximize-startup'])
    add('fullscreen-host-reply', 'frame-composition/run-fullscreen-map.py', ['--host-reply'], prepare=True)
    add('display-change-fullscreen', 'frame-composition/run-fullscreen-map.py', ['--display-change'], prepare=True)
    add('clipboard', 'run-clipboard-files.py', ['--runtime', wine, '--qa', output / 'clipboard'])
    bitmap_args = ['--runtime', wine, '--output', output / 'clipboard-bitmap']
    if args.previous_files:
        bitmap_args += ['--previous-runtime', args.previous_files / 'wine']
    add('clipboard-bitmap', 'run-clipboard-bitmap.py', bitmap_args)
    add('prefix-settings', 'prefix-settings.py',
        ['--files', files, '--qa', output / 'prefix-settings', '--locale-switch'])
    add('upgrade', 'package-upgrade.py',
        ['--files', files, '--old-files', args.previous_files, '--qa', output / 'upgrade'])
    add('native-dialogs', 'run-native-file-dialogs.py',
        ['--runtime', wine, '--files', files, '--output', output / 'native-dialogs'])
    if args.list_cases:
        print('\n'.join(cases))
        return 0
    selected = args.case or list(cases)
    if unknown := set(selected) - cases.keys():
        parser.error('Unknown groups: ' + ', '.join(sorted(unknown)))
    if 'upgrade' in selected and args.previous_files is None:
        parser.error('The upgrade group requires --previous-files')
    if len(selected) != len(set(selected)):
        parser.error('Case names must be unique')
    base_env = {key: value for key, value in os.environ.items()
                if not key.startswith(('WECOM_QA_', 'WECOM_HOTPLUG_')) and key != 'PYTHONOPTIMIZE'}
    output.mkdir(parents=True, exist_ok=False)
    (output / 'tmp').mkdir()
    base_env['TMPDIR'] = str(output / 'tmp')
    report = {'runtime': str(wine), 'source': str(source), 'selected': selected, 'groups': [],
              'runtime_sha256': {}, 'runtime_features': features,
              'host_desktop_used': False, 'account_used': False}
    report.update(runtime_verified=None, complete=False, passed=False)
    if args.runtime_manifest or set(selected) - {'display-dpi', 'launcher', 'launcher-clean'}:
        if not verify_runtime(files, manifest, report):
            (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
            reason = report.get('verification_error') or ', '.join(report['runtime_mismatches'])
            print(f'Runtime verification failed: {reason}', file=sys.stderr)
            return 1
    for name in selected:
        script, arguments, extra, prepare = cases[name]
        directory = output / name
        if prepare:
            directory.mkdir()
            (directory / '.wecom-frame-qa').touch()
            (directory / 'wine').symlink_to(wine)
        elif name == 'surface-lock':
            directory.mkdir()
        env = base_env | features
        env.update(extra, WECOM_QA_ROOT=str(directory))
        started = time.monotonic()
        print('START ' + name, flush=True)
        log_path = output / (name + '.log')
        with log_path.open('w') as log:
            if name.startswith('cursor-'):
                compiler = 'i686-w64-mingw32-gcc' if name.endswith('32') else 'x86_64-w64-mingw32-gcc'
                subprocess.run([compiler, '-O2', '-Wall', '-Wextra', str(HERE / 'foreign-cursor-test.c'),
                                '-o', str(output / (name + '.exe')), '-lgdi32', '-luser32'],
                               env=env, stdout=log, stderr=log, check=True)
            result = subprocess.run([sys.executable, str(HERE / script), *arguments],
                                    env=env, stdout=log, stderr=log)
        passed = result.returncode == 0
        coverage = {}
        if passed and name in ('systray', 'notifications', 'maximize-startup',
                               'workspace-state-32', 'workspace-state-64'):
            details = directory / 'result.json'
            summary = json.loads(details.read_text()) if details.is_file() else {}
            passed = bool(summary.get('passed') and summary.get('checks'))
            if name == 'notifications':
                passed = passed and summary.get('complete') is True
        if passed and name == 'native-dialogs':
            details = directory / 'results' / 'review-result.json'
            if details.is_file():
                summary = json.loads(details.read_text())
                coverage = {'expected_cases': summary['expected_cases'], 'executed_cases': len(summary['cases'])}
                passed = (summary['passed'] and not summary['filtered'] and
                          coverage['executed_cases'] == coverage['expected_cases'])
            else:
                passed = False
            if not passed:
                with log_path.open('a') as log:
                    print('The file-dialog group did not report its complete unfiltered matrix.', file=log)
        removed_prefixes = 0
        if passed and not args.keep_prefixes:
            prefixes = []
            for root, directories, names in os.walk(directory, followlinks=False):
                # Runtime directories may contain the document portal's FUSE mount.
                directories[:] = [d for d in directories if d not in ('runtime', 'wine', 'template')]
                if {'system.reg', 'user.reg'}.issubset(names) and 'drive_c' in directories:
                    prefixes.append(Path(root))
                    directories.clear()
            for prefix in prefixes:
                private_env = env | {'WINEPREFIX': str(prefix)}
                with log_path.open('a') as log:
                    stopped = subprocess.run([str(wine / 'bin/wineserver'), '-k'], env=private_env,
                                             stdout=log, stderr=log, timeout=5)
                    if stopped.returncode not in (0, 1):
                        raise subprocess.CalledProcessError(stopped.returncode, stopped.args)
                    subprocess.run([str(wine / 'bin/wineserver'), '-w'], env=private_env,
                                   stdout=log, stderr=log, check=True, timeout=10)
                shutil.rmtree(prefix)
                removed_prefixes += 1
        report['groups'].append({'name': name, 'exit_code': result.returncode, 'passed': passed, **coverage,
                                'removed_prefixes': removed_prefixes,
                                 'seconds': round(time.monotonic() - started, 2), 'log': str(log_path)})
        report['complete'] = len(report['groups']) == len(selected)
        report['passed'] = report['complete'] and all(g['passed'] for g in report['groups'])
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
        print(f'END {name}: {0 if passed else result.returncode or 1}', flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
