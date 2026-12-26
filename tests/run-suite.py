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
import tempfile

HERE = Path(__file__).resolve().parent
PACKAGING = HERE.parent / 'packaging'
sys.path.insert(0, str(PACKAGING))
from package import digest, digest_launcher, digest_runtime, source_tree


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


def select_groups(parser, args, catalog):
    available = []
    release = set()
    for name, info in catalog.items():
        requirement = info['requires']
        if requirement and not getattr(args, requirement.replace('-', '_')):
            continue
        if info['level'] == 'release':
            release.add(name)
        quick = args.level == 'quick' and info['level'] == 'release' and info['quick']
        if quick or args.level in ('all', info['level']):
            available.append(name)
    selected = args.case or available
    for name in selected:
        if name not in catalog:
            parser.error(f'Unknown group: {name}')
        if name not in available:
            info = catalog[name]
            required = '--level ' + info['level']
            if info['requires']:
                required += ' --' + info['requires']
            parser.error(f'{name} is outside the current selection. Use {required}')
    if len(selected) != len(set(selected)):
        parser.error('Case names must be unique')
    return selected, release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--files', type=Path, help='Prepared package files directory')
    parser.add_argument('--source', type=Path, help='Patched Wine source tree')
    parser.add_argument('--xlib-source', type=Path, default=HERE.parents[1] / 'libX11-wecom-source.tar.zst',
                        help='Matching private libX11 source directory or bundled archive')
    parser.add_argument('--output', type=Path, help='New result directory')
    parser.add_argument('--previous-files', type=Path, help='Previous package files for the upgrade test')
    parser.add_argument('--runtime-manifest', type=Path,
                        help='Pinned component hashes for the selected runtime')
    parser.add_argument('--case', action='append', help='Run only the named groups; may be repeated')
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--level', choices=('release', 'development', 'experimental', 'all'), default='release',
                       help='Select one level (default: release) or explicitly request all levels')
    scope.add_argument('--quick', dest='level', action='store_const', const='quick',
                       help='Select the core subset of the release groups')
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument('--list-cases', action='store_true', help='List groups matching the current selection')
    listing.add_argument('--catalog', action='store_true', help='Print the full group catalog as JSON')
    parser.add_argument('--rime', action='store_true', help='Include the GNOME candidate popup with ibus-rime')
    parser.add_argument('--gnome-tray', action='store_true',
                        help='Check the GNOME panel with the AppIndicators extension and XEmbed')
    parser.add_argument('--camera', action='store_true',
                        help='Include format enumeration; requires an available camera')
    parser.add_argument('--keep-prefixes', action='store_true', help="Keep successful groups' disposable Wine prefixes")
    args = parser.parse_args()
    if not (args.list_cases or args.catalog) and not (args.files and args.source and args.output):
        parser.error('Running groups requires --files, --source and --output')
    files, source, output = ((path or Path()).resolve() for path in (args.files, args.source, args.output))
    wine = files / 'wine'
    manifest = args.runtime_manifest or PACKAGING / 'packaged-runtime.json'
    features = {name: os.environ.get(name) or '1'
                for name in ('WECOM_SHARED_CEF_IMAGE', 'WECOM_SHARED_PE_IMAGE')}
    cases = {}
    catalog = {}

    def add(name, script, arguments=(), env=None, prepare=False, *, level='release', quick=False, requires=None):
        cases[name] = (script, arguments, env or {}, prepare)
        catalog[name] = dict(level=level, quick=quick, requires=requires)

    add('launcher', 'launcher-startup.py', ['--files', files], quick=True)
    add('display-dpi', 'display-dpi.py', ['--files', files], quick=True)
    for name, mode in [('window-stack', 'stack'), ('window-placement', 'placement'),
                       ('scale-return', 'scale'), ('capture-exit', 'capture')]:
        add(name, 'frame-composition/run-window-transitions.py', [mode],
            env={'WECOM_QA_SCALE': '2'} if mode == 'scale' else {}, prepare=True, quick=True)
    add('ime-rime', 'ime-position/run-caret.py', ['--rime'], prepare=True, requires='rime')
    add('ime-caret', 'ime-position/run-caret.py', prepare=True, quick=True)
    add('capture-deadline', 'frame-composition/run-window-transitions.py', ['capture-deadline'],
        level='development', prepare=True)
    add('desktop-capture', 'desktop-capture.py', ['--files', files], quick=True)
    add('process-exit', 'process-exit.py', ['--runtime', wine, '--output', output / 'process-exit'], quick=True)
    add('initial-thread-dpi', 'run-initial-thread-dpi.py',
        ['--runtime', wine, '--output', output / 'initial-thread-dpi'])
    add('dpi-message', 'run-dpi-message.py', ['--runtime', wine, '--output', output / 'dpi-message'])
    display_probe = 'frame-composition/run-dynamic-display-dpi.py'
    add('fixed-display-dpi', display_probe, ['--runtime', wine, '--output', output / 'fixed-display-dpi'])
    for name, extra in [
        ('dynamic-display-dpi', []),
        ('dynamic-display-dpi-extents', ['--external-caption']),
        ('dynamic-display-dpi-pm', ['--pm-only', '--state', 'maximized', '--state', 'minimized',
                                    '--restore-mode', 'both']),
    ]:
        add(name, display_probe, ['--runtime', wine, '--output', output / name, '--track-desktop-dpi', *extra],
            level='experimental')
    for bits in ('32', '64'):
        for name, level in [('flash-attention', 'release'), ('frame-configure-ack', 'development'),
                            ('frame-dpi-constraints', 'experimental'), ('state-refresh-dpi', 'experimental'),
                            ('attached-dpi-anchor', 'experimental'), ('offscreen-dpi', 'experimental')]:
            case = name + '-' + bits
            add(case, 'frame-composition/run-' + name + '.py',
                ['--runtime', wine, '--output', output / case, '--bits', bits], level=level)
    add('selection-contracts', 'run-selection-contracts.py',
        ['--runtime', wine, '--output', output / 'selection-contracts'])
    add('launcher-clean', 'launcher-startup.py', ['--files', files, '--clean-env'])
    add('ibus-supervision', 'ibus-supervision.py', ['--script', files / 'template/wecom-compat/scripts/ibus-xim.py'])
    cef_arguments = ['--runtime', wine, '--output', output / 'cef-image-cache']
    pe_arguments = ['--runtime', wine, '--output', output / 'pe-image-cache']
    if args.previous_files:
        cef_arguments += ['--baseline-runtime', args.previous_files / 'wine']
    add('cef-image-cache', 'cef-image-cache/run.py', cef_arguments)
    add('pe-image-cache', 'pe-image-cache/run.py', pe_arguments)
    add('native-size', 'frame-composition/run-native-size.py',
        ['--source', source, '--out', output / 'native-size'], level='development')
    add('frame-compositor', 'frame-composition/run-shape-clip.py',
        ['--caption', '--runtime', wine, '--output', output / 'frame-compositor'])
    add('frame-compositor-dpi', 'frame-composition/run-shape-clip.py',
        ['--caption', '--mixed-dpi', '--runtime', wine, '--output', output / 'frame-compositor-dpi'])
    for bits in ('32', '64'):
        for label, scale in [('100', '1'), ('133', '1.3333333333333333'), ('200', '2')]:
            add('frame-resize-input-' + bits + '-' + label, 'frame-composition/run-frame-resize-input.py',
                ['--bits', bits, '--scale', scale], prepare=True)
    add('surface-transition', 'run-surface-transition.py',
        ['--runtime', wine, '--output', output / 'surface-transition'])
    add('surface-lock', 'draw-completion/run-surface-region-lock.py',
        [source / 'dlls/win32u/window.c', output / 'surface-lock/result.json'], level='development')
    add('pnp-queue', 'pnp-relations/run-queue.py', ['--source', source, '--output', output / 'pnp-queue'],
        level='development')
    add('bluetooth-names', 'bluetooth-names.py', ['--source', source, '--output', output / 'bluetooth-names'])
    add('winebth-registry', 'winebth-registry.py', ['--scripts', files / 'template/wecom-compat/scripts'])
    add('software-licensing', 'software-licensing/run.py',
        ['--runtime', wine, '--output', output / 'software-licensing'])
    add('systray', 'systray/run.py', ['--runtime', wine, '--output', output / 'systray'])
    add('systray-x11', 'systray/run.py', ['--runtime', wine, '--output', output / 'systray-x11', '--x11'])
    for scale in (1, 2):
        add('systray-gnome' + ('-192' if scale == 2 else ''), 'systray/run-gnome.py',
            [files / 'template/wecom-compat/scripts/display_geometry.py'],
            env={'WECOM_QA_SCALE': str(scale)}, prepare=True, requires='gnome-tray')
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
        ['--runtime', wine, '--source', args.xlib_source, '--output', output / 'xim-callbacks'], level='development')
    add('clipboard-ole', 'run-clipboard-ole.py', ['--runtime', wine, '--output', output / 'clipboard-ole'])
    add('gdiplus', 'run-gdiplus.py', ['--runtime', wine, '--output', output / 'gdiplus'])
    add('camera', 'run-camera-media-type.py', ['--runtime', wine, '--output', output / 'camera'], requires='camera')
    for bits in ('32', '64'):
        add('workspace-state-' + bits, 'frame-composition/run-workspace-state.py',
            ['--runtime', wine, '--output', output / ('workspace-state-' + bits), '--bits', bits])
        add('popup-focus-' + bits, 'frame-composition/run-popup-focus.py', ['--bits', bits], prepare=True)
        for name, extra in [('restore-focus-', []), ('restore-foreground-', ['--foreground-first']),
                            ('restore-icccm-', ['--no-hidden']), ('restore-taskbar-', ['--host-restore'])]:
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
        for name, script, level in [('anchor', 'attached-anchor', 'release'),
                                    ('host-reentry', 'host-reentry', 'development'),
                                    ('state-refresh', 'state-refresh', 'release'),
                                    ('paint-resume', 'paint-resume', 'development'),
                                    ('frame-remap', 'frame-remap', 'release'),
                                    ('odd-geometry', 'odd-geometry', 'release')]:
            case = name + '-' + bits
            add(case, 'frame-composition/run-' + script + '.py',
                ['--runtime', wine, '--output', output / case, '--bits', bits], level=level)
        case = 'maximized-remap-' + bits
        add(case, 'frame-composition/run-frame-remap.py',
            ['--runtime', wine, '--output', output / case, '--bits', bits, '--full-workarea'])
    for mode in ('pending-move', 'pending-resize', 'create-after-move', 'drag-style'):
        add('caption-' + mode, 'frame-composition/run-frame-move-race.py', ['--' + mode],
            level='development', prepare=True)
    add('roles-32', 'frame-composition/run-frame-roles.py', ['--bits', '32'], prepare=True)
    for bits in ('32', '64'):
        add('roles-input-' + bits, 'frame-composition/run-frame-roles.py',
            ['--bits', bits, '--input-only'], prepare=True)
        add('owner-order-' + bits, 'frame-composition/run-owner-order.py',
            ['--runtime', wine, '--output', output / ('owner-order-' + bits), '--bits', bits])
    for name, script in [('frame-sync', 'frame-sync'), ('frame-reuse', 'frame-sync-reuse')]:
        add(name, 'frame-composition/run-' + script + '.py',
            ['--runtime', wine, '--output', output / name], level='development')
    add('shape', 'frame-composition/run-shape-clip.py', ['--runtime', wine, '--output', output / 'shape'])
    add('own-dc', 'draw-completion/run-own-dc-caret.py', ['--runtime', wine, '--output', output / 'own-dc'])
    for name, script, env in [
        ('resize', 'resize-drawable', {}), ('extents-move', 'resize-extents', {}),
        ('extents-still', 'resize-extents', {'WECOM_QA_STATIONARY': '1'}),
        ('extents-direct', 'resize-extents', {'WECOM_QA_DELAY_WM': '0'}),
        ('extents-native-gdi', 'resize-extents', {'WECOM_QA_DIRECT_GDI': '1'}),
        ('foreign', 'foreign-frame', {}), ('foreign-gl', 'foreign-gl', {}),
        ('roles', 'frame-roles', {}),
        ('input', 'popup-input', {}), ('create', 'create-reparent', {}),
        ('cards', 'card-stack', {}), ('display-removal', 'display-removal', {}),
        ('display-removal-minimized', 'display-removal', {'WECOM_HOTPLUG_MINIMIZED': '1'})]:
        add(name, 'frame-composition/run-' + script + '.py', env=env, prepare=True)
    for name, env in [
        ('extents-no-ack', {'WECOM_QA_NO_EXTENDED_SYNC': '1'}),
        ('extents-native-dc', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_DIRECT_DC': '1'}),
        ('extents-native-child-dc', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_CHILD_DC': '1'}),
        ('extents-native-foreign-dc', {'WECOM_QA_DIRECT_GDI': '1', 'WECOM_QA_FOREIGN_DC': '1'}),
    ]:
        add(name, 'frame-composition/run-resize-extents.py', env=env, prepare=True, level='development')
    for action in ('resize', 'move', 'update'):
        add('display-removal-' + action, 'frame-composition/run-display-removal.py',
            env={'WECOM_HOTPLUG_PENDING': action}, prepare=True, level='development')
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
             '--parent-bits', parent_bits, '--child-bits', child_bits, '--queue-probe'],
            level='release' if parent_bits == child_bits else 'development')
    add('xim-lifecycle', 'ime-position/run-xim-lifecycle.py',
        ['--source', source, '--output', output / 'xim-lifecycle'], level='development')
    add('xim-stock-hook-control', 'ime-position/run-reconnect.py',
        ['--runtime', wine, '--output', output / 'xim-stock-hook-control', '--one-shot-frontend', '--rounds', '2'],
        level='development')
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
        ['--scale', '1', '--case', 'negative-secondary-shadow', '--pending-native-minimize'],
        prepare=True, level='development')
    add('pending-native-restore', 'frame-composition/run-maximize.py',
        ['--scale', '2', '--case', 'negative-secondary-overlapped', '--pending-native-restore'],
        prepare=True, level='development')
    add('reentrant-fullscreen', 'frame-composition/run-maximize.py',
        ['--scale', '1', '--case', 'negative-secondary-shadow', '--reentrant-fullscreen'],
        prepare=True, level='development')
    add('initial-fullscreen', 'frame-composition/run-fullscreen-map.py', prepare=True)
    add('maximize-startup', 'frame-composition/run-maximize-startup.py',
        ['--runtime', wine, '--output', output / 'maximize-startup'])
    add('fullscreen-host-reply', 'frame-composition/run-fullscreen-map.py', ['--host-reply'],
        prepare=True, level='development')
    add('display-change-fullscreen', 'frame-composition/run-fullscreen-map.py', ['--display-change'], prepare=True)
    add('clipboard', 'run-clipboard-files.py', ['--runtime', wine, '--qa', output / 'clipboard'], quick=True)
    bitmap_args = ['--runtime', wine, '--output', output / 'clipboard-bitmap']
    if args.previous_files:
        bitmap_args += ['--previous-runtime', args.previous_files / 'wine']
    add('clipboard-bitmap', 'run-clipboard-bitmap.py', bitmap_args)
    add('prefix-settings', 'prefix-settings.py',
        ['--files', files, '--qa', output / 'prefix-settings', '--locale-switch'])
    add('prefix-tracking', 'prefix-settings.py',
        ['--files', files, '--qa', output / 'prefix-tracking', '--track-desktop-dpi'], level='experimental')
    add('upgrade', 'package-upgrade.py',
        ['--files', files, '--old-files', args.previous_files, '--qa', output / 'upgrade'])
    add('native-dialogs', 'run-native-file-dialogs.py',
        ['--runtime', wine, '--files', files, '--output', output / 'native-dialogs'])

    if args.catalog:
        print(json.dumps(catalog, indent=2))
        return 0
    selected, release = select_groups(parser, args, catalog)
    if args.list_cases:
        print('\n'.join(selected))
        return 0
    if 'upgrade' in selected and args.previous_files is None:
        parser.error('The upgrade group requires --previous-files')
    if {'cef-image-cache', 'pe-image-cache'}.intersection(selected):
        version = (files / 'application-version').read_text().split()[0]
        app = files / 'template/drive_c/Program Files (x86)/WXWork' / version
        cef_arguments.extend(['--cef-dir', app / 'compatible_web'])
        pe_arguments.extend(['--resource-dir', app])
    base_env = {key: value for key, value in os.environ.items()
                if not key.startswith(('WECOM_QA_', 'WECOM_HOTPLUG_'))
                and key not in ('PYTHONOPTIMIZE', 'WECOM_TRACK_DESKTOP_DPI', 'WECOM_DPI')}
    output.mkdir(parents=True, exist_ok=False)
    (output / 'tmp').mkdir()
    base_env['TMPDIR'] = str(output / 'tmp')
    counts = {}
    for name in selected:
        level = catalog[name]['level']
        counts.setdefault(level, dict(selected=0, passed=0, failed=0))['selected'] += 1
    report = {'runtime': str(wine), 'source': str(source), 'selected': selected, 'groups': [],
              'scope': args.level, 'levels': counts, 'release_passed': None,
              'runtime_sha256': {}, 'runtime_features': features,
              'host_desktop_used': False, 'account_used': False}
    report.update(runtime_verified=None, complete=False, passed=False)
    if args.runtime_manifest or set(selected) - {'display-dpi', 'launcher', 'launcher-clean'}:
        if not verify_runtime(files, manifest, report):
            (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
            reason = report.get('verification_error') or ', '.join(report['runtime_mismatches'])
            print(f'Runtime verification failed: {reason}', file=sys.stderr)
            return 1
    if any(isinstance(arg, Path) and arg.is_relative_to(source)
           for name in selected for arg in cases[name][1]):
        pinned = json.loads(manifest.read_text())
        expected = pinned.get('patched_tree') or pinned.get('source_bundle', {}).get('patched_tree')
        if not expected:
            expected = json.loads((PACKAGING / 'release.json').read_text())['source_bundle']['patched_tree']
        with tempfile.TemporaryDirectory(dir=output / 'tmp') as tmp:
            report['patched_tree'] = source_tree(source, Path(tmp))
        if report['patched_tree'] != expected:
            report['verification_error'] = f"Wrong patched Wine source tree, expected {expected}"
            (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
            print(report['verification_error'], file=sys.stderr)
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
        if passed and name in ('systray', 'systray-x11', 'systray-gnome', 'systray-gnome-192',
                               'notifications', 'maximize-startup',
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
        level = catalog[name]['level']
        counts[level]['passed' if passed else 'failed'] += 1
        if level == 'release' and counts[level]['passed'] + counts[level]['failed'] == len(release):
            report['release_passed'] = report['runtime_verified'] and not counts[level]['failed']
        report['groups'].append({'name': name, 'level': level, 'exit_code': result.returncode, 'passed': passed,
                                 'removed_prefixes': removed_prefixes, **coverage,
                                 'seconds': round(time.monotonic() - started, 2), 'log': str(log_path)})
        report['complete'] = len(report['groups']) == len(selected)
        report['passed'] = report['complete'] and all(g['passed'] for g in report['groups'])
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
        print(f'END {name}: {0 if passed else result.returncode or 1}', flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
