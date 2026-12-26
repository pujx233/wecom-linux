#!/usr/bin/env python3
"""Test fresh startup, deferred upgrades and the next launch without an account."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--files', required=True, type=Path, help='Prepared package files directory')
previous = parser.add_mutually_exclusive_group(required=True)
previous.add_argument('--old-template', type=Path, help='Previous, never-logged-in template')
previous.add_argument('--old-files', type=Path, help='Previous package files, including its Wine runtime')
parser.add_argument('--qa', required=True, type=Path, help='New disposable directory, preferably on a build volume')
args = parser.parse_args()
files = args.files.resolve(strict=True)
old_files = args.old_files.resolve(strict=True) if args.old_files else files
old_template = old_files / 'template' if args.old_files else args.old_template.resolve(strict=True)
prefix_modules = json.loads((files / 'wine-prefix-files.json').read_text())
qa = args.qa.resolve()
assert not qa.exists(), 'Use a new disposable QA directory'
qa.mkdir(parents=True)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(files / 'wine', target_is_directory=True)
os.environ['WECOM_QA_ROOT'] = str(qa)
sys.path.insert(0, str(Path(__file__).resolve().parent / 'frame-composition'))
from isolated import desktop
from screencast import recording


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def applications(prefix):
    apps = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / 'cmdline').read_bytes().split(b'\0')
            if not command[0].endswith(b'WXWork.exe'):
                continue
            variables = (entry / 'environ').read_bytes().split(b'\0')
            if os.fsencode('WINEPREFIX=' + str(prefix)) in variables:
                apps.append(entry)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return apps


version, revision = (files / 'application-version').read_text().split()
app = Path('drive_c/Program Files (x86)/WXWork/WXWork.exe')
expected = digest(files / 'template' / app)
original = {name: digest(files / 'template' / name) for name in ('user.reg', 'system.reg', str(app))}
report = {'application_version': version, 'account_used': False, 'main_desktop_used': False, 'phases': []}
licensing_probes = {}
for bits, compiler in (('32', 'i686-w64-mingw32-gcc'), ('64', 'x86_64-w64-mingw32-gcc')):
    probe = qa / ('slwga-' + bits + '.exe')
    subprocess.run([compiler, '-O2', '-Wall', '-Wextra',
                    str(Path(__file__).with_name('software-licensing') / 'slwga.c'), '-o', str(probe)], check=True)
    licensing_probes[bits] = probe
commands = qa / 'commands-without-archiver'
commands.mkdir()
for directory in os.get_exec_path():
    path = Path(directory)
    if not path.is_dir():
        continue
    for program in path.iterdir():
        target = commands / program.name
        if program.name not in ('7z', '7zz', '7za') and program.is_file() and not target.exists():
            target.symlink_to(program.resolve())
assert all(shutil.which(name, path=str(commands)) is None for name in ('7z', '7zz', '7za'))

with desktop(qa, '3200x2000') as desktop_env:
    def environment(data, payload=files):
        return desktop_env | {'XDG_DATA_HOME': str(data), 'WINEPREFIX': str(data / 'wecom/prefix'),
                              'WECOM_PREFIX': str(data / 'wecom/prefix'),
                              'PATH': str(commands),
                              'WINESERVER': str(payload / 'wine/bin/wineserver'), 'WINEDEBUG': '-all'}

    def stop(data):
        for option in ('-k', '-w'):
            subprocess.run([str(files / 'wine/bin/wineserver'), option], env=environment(data),
                           check=True, timeout=15)

    def launch(phase, data, expected_meeting_dpi=None):
        env = environment(data)
        prefix = data / 'wecom/prefix'
        with (qa / (phase + '.log')).open('w') as log:
            process = subprocess.Popen([str(files / 'start.sh')], env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 60
            driver = (files / 'wine/lib/wine/x86_64-unix/winex11.so').resolve(strict=True)
            while True:
                tree = subprocess.check_output(['xwininfo', '-root', '-tree'], env=env, text=True)
                mappings = None
                if any(title in tree for title in ('企业微信', 'WeCom')):
                    for app_proc in applications(prefix):
                        try:
                            loaded = (app_proc / 'maps').read_text()
                        except (FileNotFoundError, ProcessLookupError):
                            continue
                        if str(prefix / app) in loaded and str(driver) in loaded and '/user32.dll\n' in loaded:
                            mappings = loaded
                            break
                if mappings:
                    break
                assert process.poll() in (None, 0), (phase, process.returncode)
                assert time.monotonic() < deadline, (phase, tree)
                time.sleep(0.2)
            assert digest(prefix / app) == expected
            assert (prefix / '.wecom-application').read_text().strip() == revision
            for name in ('scripts', 'configs'):
                assert not (prefix / 'wecom-compat' / name).exists(), (phase, name)
            runtime_modules = {target: digest(prefix / target) for target in prefix_modules}
            for target, source in prefix_modules.items():
                assert runtime_modules[target] == digest(files / source), (phase, target)
            for arch, folder in (('i386-windows', 'syswow64'), ('x86_64-windows', 'system32')):
                for module in ('ntdll.dll', 'kernel32.dll', 'kernelbase.dll', 'msctf.dll'):
                    assert digest(prefix / 'drive_c/windows' / folder / module) == digest(
                        files / 'wine/lib/wine' / arch / module), (phase, arch, module)
            xlib = (files / 'wine/lib/libX11.so.6').resolve(strict=True)
            assert str(xlib) in mappings, 'The client did not load packaged Xlib'
            loaded_pe = {}
            for name in ('user32.dll', 'ole32.dll'):
                paths = {line.split(None, 5)[5] for line in mappings.splitlines() if line.endswith('/' + name)}
                assert paths, (phase, 'No runtime mapping', name)
                assert all(digest(Path(path)) == runtime_modules['drive_c/windows/syswow64/' + name]
                           for path in paths)
                loaded_pe[name] = sorted(paths)
            query = subprocess.check_output([str(files / 'wine/bin/wine'), 'reg', 'query',
                                             r'HKCU\Software\Tencent\WXWork', '/v', 'Version', '/reg:32'],
                                            env=env, text=True, timeout=15)
            assert version in query
            # wineboot installs missing handlers, including on upgrade, without replacing a chosen application.
            for ext in ('docx', 'xlsx'):
                expected_class = 'WeComTest.Sheet' if ext == 'xlsx' and phase in ('upgrade', 'same-version') \
                    else 'Wine.OfficeDocument'
                association = subprocess.check_output([str(files / 'wine/bin/wine'), 'reg', 'query',
                                                       'HKCR\\.' + ext, '/ve', '/reg:32'],
                                                      env=env, text=True, timeout=15)
                assert expected_class in association, (phase, ext, association)
            query = subprocess.run([str(files / 'wine/bin/wine'), 'reg', 'query',
                                    r'HKCU\Software\Wine\AppDefaults\WXWork.exe\RichEdit',
                                    '/v', 'DuiLibIMEContext'], env=env, capture_output=True, timeout=15)
            assert query.returncode == 1, (phase, query.stdout, query.stderr)
            image_options = r'HKLM\Software\Microsoft\Windows NT\CurrentVersion\Image File Execution Options'
            for image, name, value in [('WeMail.exe', 'dpiAwareness', 1),
                                       ('FlutterPlugins.exe', 'dpiAwareness', 1),
                                       ('wwmapp.exe', 'wineInitialThreadDpiAwareness', 3)]:
                query = subprocess.check_output([str(files / 'wine/bin/wine'), 'reg', 'query',
                                                image_options + '\\' + image, '/v', name, '/reg:32'],
                                               env=env, text=True, timeout=15)
                assert f'0x{value:x}' in query, (phase, image, name, query)
            query = subprocess.run([str(files / 'wine/bin/wine'), 'reg', 'query',
                                    image_options + r'\wwmapp.exe', '/v', 'dpiAwareness', '/reg:32'],
                                   env=env, capture_output=True, timeout=15)
            if expected_meeting_dpi is None:
                assert query.returncode == 1, (phase, query.stdout, query.stderr)
            else:
                assert query.returncode == 0 and f'0x{expected_meeting_dpi:x}'.encode('ascii') in query.stdout, (phase, query.stdout, query.stderr)
            licensing = {}
            for bits, probe in licensing_probes.items():
                result = subprocess.run([str(files / 'wine/bin/wine'), str(probe)], env=env,
                                        capture_output=True, text=True, timeout=15)
                assert result.returncode == 0, (phase, bits, result.stdout, result.stderr)
                licensing[bits] = json.loads(result.stdout)
                assert licensing[bits]['loaded'] and licensing[bits]['failures'] == 0
            with recording(qa, desktop_env, phase) as capture:
                time.sleep(3)
                capture(qa / (phase + '.png'))
            report['phases'].append({'phase': phase, 'new_executable_loaded': True,
                                     'prefix_adapter_copy_removed': True,
                                     'registry_version': version, 'licensing': licensing,
                                     'prefix_pe_sha256': runtime_modules,
                                     'loaded_pe': loaded_pe,
                                     'screenshot': str(qa / (phase + '.png'))})
            (qa / ('phase-' + phase + '.json')).write_text(json.dumps(report['phases'][-1], ensure_ascii=False, indent=2) + '\n')
        finally:
            stop(data)
            process.wait(timeout=15)

    fresh = qa / 'fresh-data'
    launch('fresh', fresh)
    assert not os.path.samefile(fresh / 'wecom/prefix/user.reg', files / 'template/user.reg')
    # This completed, stopped prefix is not used by later upgrade phases.
    fresh_prefix = fresh / 'wecom/prefix'
    archive = qa / 'fresh-registry-evidence'
    archive.mkdir()
    for pattern in ('*.reg', '.wecom*', '.update-timestamp'):
        for path in fresh_prefix.glob(pattern):
            if path.is_file():
                shutil.copy2(path, archive / path.name)
    assert not applications(fresh_prefix)
    shutil.rmtree(fresh_prefix)
    report['fresh_prefix_reclaimed_after_archived_phase'] = True

    upgraded = qa / 'upgrade-data'
    prefix = upgraded / 'wecom/prefix'
    prefix.parent.mkdir(parents=True)
    subprocess.run(['cp', '-a', '--reflink=auto', '--no-preserve=links', str(old_template), str(prefix)],
                   check=True)
    subprocess.run(['python3', str(files / 'relocate-prefix.py'), str(prefix), os.environ['USER']], check=True)
    marker = prefix / '.wecom-application'
    old_revision = marker.read_text() if marker.exists() else None
    assert old_revision is None or old_revision.strip() != revision
    old_executable = digest(prefix / app)
    private = prefix / 'drive_c/users' / os.environ['USER'] / 'Documents/UpgradeCheck/private-data.bin'
    private.parent.mkdir(parents=True, exist_ok=True)
    private.write_bytes(b'account-data-preservation-check\0\xff\x01')
    private_digest = digest(private)
    env = environment(upgraded)
    old_env = environment(upgraded, old_files) | {'WECOM_LOG_DIR': str(qa / 'previous-launch')}
    # A previous package needs its own prefix setup before Wine sees a changed wine.inf.
    # Template-only fixtures must not run the current updater before the busy-prefix check.
    old_entry = old_files / ('start.sh' if args.old_files else 'launch.sh')
    with (qa / 'busy-client.log').open('w') as log:
        old_client = subprocess.Popen(['bash', str(old_entry)], env=old_env, stdout=log, stderr=log)
    try:
        deadline = time.monotonic() + 60
        while True:
            tree = subprocess.check_output(['xwininfo', '-root', '-tree'], env=env, text=True)
            if any(title in tree for title in ('企业微信', 'WeCom')):
                break
            assert old_client.poll() is None and time.monotonic() < deadline, ('previous launch', tree)
            time.sleep(0.2)
        assert old_client.poll() is None
        driver = str((old_files / 'wine/lib/wine/x86_64-unix/winex11.so').resolve(strict=True))
        old_app = next(entry for entry in applications(prefix) if driver in (entry / 'maps').read_text())
        old_mappings = (old_app / 'maps').read_text()
        busy = subprocess.run([str(files / 'start.sh')], env=env, capture_output=True, timeout=12)
        assert busy.returncode == 1, (busy.returncode, busy.stderr)
        assert '关闭正在运行的企业微信后重新打开' in busy.stderr.decode(), busy.stderr
        assert old_client.poll() is None, 'The running client was interrupted'
        current_mappings = (old_app / 'maps').read_text()
        assert [line for line in current_mappings.splitlines() if driver in line] == [
            line for line in old_mappings.splitlines() if driver in line]
        assert digest(prefix / app) == old_executable
        assert digest(private) == private_digest
        assert (marker.read_text() if marker.exists() else None) == old_revision
        report['busy_prefix_unchanged'] = True
        report['running_client_continued'] = True
        report['previous_package_restart_required'] = True
        subprocess.run([str(old_files / 'wine/bin/wine'), 'taskkill.exe', '/im', 'WXWork.exe'],
                       env=old_env, check=True, stdout=subprocess.DEVNULL, timeout=15)
        deadline = time.monotonic() + 15
        while applications(prefix):
            assert time.monotonic() < deadline, 'The normal close request did not end WeCom'
            time.sleep(.1)
        background = subprocess.run(['timeout', '3', str(old_files / 'wine/bin/wineserver'), '-w'], env=old_env)
        assert background.returncode == 124, 'The regression requires the remaining Wine desktop'
        report['normal_exit_left_background'] = True
    finally:
        if not report.get('normal_exit_left_background'):
            stop(upgraded)
            old_client.wait(timeout=15)

    # Populate the removed adapter setting and the old meeting value in the idle upgrade fixture.
    image_options = r'HKLM\Software\Microsoft\Windows NT\CurrentVersion\Image File Execution Options'
    for key, name, value in [(r'HKCU\Software\Wine\AppDefaults\WXWork.exe\RichEdit', 'DuiLibIMEContext', 1),
                              (image_options + r'\wwmapp.exe', 'dpiAwareness', 0)]:
        subprocess.run([str(old_files / 'wine/bin/wine'), 'reg', 'add', key, '/v', name,
                        '/t', 'REG_DWORD', '/d', str(value), '/f', '/reg:32'],
                       env=old_env, check=True, capture_output=True, timeout=15)
    subprocess.run([str(old_files / 'wine/bin/wine'), 'reg', 'add', r'HKCR\.xlsx', '/ve',
                    '/d', 'WeComTest.Sheet', '/f', '/reg:32'], env=old_env, check=True, capture_output=True, timeout=15)
    obsolete = prefix / 'wecom-compat/scripts/launch-wecom.sh'
    obsolete.write_text('#!/bin/sh\nexit 99\n')
    guard = prefix / 'wecom-compat/.startup-prepare.lock'
    guard.touch()
    guard_inode = guard.stat().st_ino
    launch('upgrade', upgraded)
    old_client.wait(timeout=15)
    assert guard.stat().st_ino == guard_inode
    assert digest(private) == private_digest
    report['startup_guard_preserved'] = True
    report['old_adapter_and_zero_meeting_dpi_removed'] = True
    subprocess.run([str(files / 'wine/bin/wine'), 'reg', 'add', image_options + r'\wwmapp.exe',
                    '/v', 'dpiAwareness', '/t', 'REG_DWORD', '/d', '2', '/f', '/reg:32'],
                   env=env, check=True, capture_output=True, timeout=15)
    # A second start must keep the already deployed application rather than copy it again.
    os.utime(prefix / app, ns=(1600000000000000000, 1600000000000000000))
    for target in prefix_modules:
        if Path(target).name == 'combase.dll':
            stale = (prefix / target).with_suffix('.stale')
            stale.write_bytes(b'incorrect binary with the current revision')
            os.replace(stale, prefix / target)
    for target in prefix_modules:
        if Path(target).name in ('slwga.dll', 'user32.dll', 'msftedit.dll', 'ole32.dll', 'gdiplus.dll'):
            (prefix / target).unlink()
    launch('same-version', upgraded, expected_meeting_dpi=2)
    report['nonzero_meeting_dpi_preserved'] = True
    assert (prefix / app).stat().st_mtime_ns == 1600000000000000000
    assert digest(private) == private_digest
    report['private_data_preserved'] = True
    report['same_version_not_recopied'] = True
    report['same_version_stale_combase_repaired'] = True
    report['same_version_missing_licensing_repaired'] = True
    report['same_version_missing_user32_repaired'] = True
    report['same_version_missing_msftedit_repaired'] = True
    report['same_version_missing_ole32_repaired'] = True
    report['same_version_missing_gdiplus_repaired'] = True
    personal_registry = prefix / 'user.reg'
    extra_registry = '\n[Software\\\\WeComUpgradeProbe]\n"Sentinel"="preserve"\n'
    with personal_registry.open('a') as registry:
        registry.write(extra_registry)
    (prefix / 'system.reg').unlink()
    launch('recovered', upgraded)
    assert (prefix / 'system.reg').is_file() and not (prefix / 'prefix').exists()
    assert '"Sentinel"="preserve"' in personal_registry.read_text()
    assert digest(private) == private_digest
    assert (prefix / app).stat().st_mtime_ns == 1600000000000000000
    report['system_registry_recovered'] = True
    report['first_start_without_7z_7zz_7za'] = True

assert all(digest(files / 'template' / name) == value for name, value in original.items())
report['template_unchanged'] = True
report['passed'] = True
(qa / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(report, ensure_ascii=False))
