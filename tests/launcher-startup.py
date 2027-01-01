#!/usr/bin/env python3
"""Exercise launcher ordering and environment isolation without a desktop or user prefix."""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument('--files', type=Path, help='Exercise the scripts actually shipped in this package')
parser.add_argument('--clean-env', action='store_true', help='Run only launch cases with clean Wine settings')
args = parser.parse_args()
repo = args.repo.resolve(strict=True)
blocked = ('WINEARCH', 'WINELOADER', 'WINELOADERNOEXEC', 'WINEDLLPATH', 'WINESERVERSOCKET')
app = Path('drive_c/Program Files (x86)/WXWork/WXWork.exe')
backup = Path('AppData/Roaming/Tencent/WeMail/WeMailBak/Base')
report = []


def run_tests(root):
    os.environ['TMPDIR'] = str(root)
    files = root / 'package'
    scripts = files / 'template/wecom-compat/scripts'
    scripts.mkdir(parents=True)
    installed = args.files.resolve(strict=True) if args.files else None
    source_scripts = installed / 'template/wecom-compat/scripts' if installed else repo / 'runtime/compat'
    for name in ('launch-wecom.sh', 'prepare-startup.py', 'prefix_processes.py',
                 'prefix_settings.py', 'device_registry.py', 'select-locale.py'):
        shutil.copy2(source_scripts / name, scripts / name)
    (scripts / 'prepare-startup.py').rename(scripts / 'prepare-startup-real.py')
    (scripts / 'prepare-startup.py').write_text("import json, os, pathlib, runpy, sys\n"
        "with open(os.environ['TEST_PREPARES'], 'a') as output: output.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "runpy.run_path(str(pathlib.Path(__file__).with_name('prepare-startup-real.py')), run_name='__main__')\n")
    (scripts / 'ibus-xim.py').write_text("import os, sys\nos.environ['TEST_XIM_LAUNCH'] = '1'\n"
                                         "os.execvp(sys.argv[1], sys.argv[1:])\n")
    # The panel runs at 200% while the client below uses WECOM_DPI=96.
    (scripts / 'display_geometry.py').write_text('print(192)\n')
    (scripts.parent / 'configs').mkdir()
    (scripts.parent / 'configs/dll-overrides.txt').write_text('')
    for name in ('fonts-install.reg', 'fonts-replacements.reg'):
        (scripts.parent / 'configs' / name).write_text('REGEDIT4\n')
    (scripts.parent / 'configs/application.sha256').write_text('test-app test-mail\n')
    (scripts.parent / 'configs/fonts.sha256').write_text('test-fonts\n')
    fonts = files / 'template/drive_c/windows/Fonts'
    fonts.mkdir(parents=True)
    (fonts / 'test.ttf').write_bytes(b'test font')
    source = installed if installed else repo / 'runtime'
    for name in ('launch.sh', 'start.sh', 'configure-prefix.py', 'prefix-state.py', 'relocate-prefix.py',
                 'patch-wemail.py'):
        shutil.copy2(source / name, files / name)
    for name in ('system.reg', 'user.reg', 'userdef.reg'):
        (files / 'template' / name).write_text('"USERNAME"="wecom"\n')
    (files / 'template/.wecom-application').write_text('test-revision\n')
    (files / 'template/.wecom-application.sha256').write_text('test-revision test-app test-mail\n')
    manifest = files / 'wine-prefix-files.json'
    package = runpy.run_path(str(repo / 'packaging/package.py'))
    spec = json.loads((repo / 'packaging/release.json').read_text())
    if installed:
        shutil.copy2(installed / manifest.name, manifest)
    else:
        manifest.write_text(json.dumps(package['prefix_components'](spec['wine_components'])))
    for source in set(json.loads(manifest.read_text()).values()):
        path = files / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'test runtime')
    (files / 'wine/bin').mkdir(parents=True)
    (files / 'application-version').write_text('5.0.test test-revision\n')
    (files / 'wine-version').write_text('12.0-rc2\n')
    (files / 'wine-runtime-id').write_text('test-runtime\n')
    (files / 'template' / app).parent.mkdir(parents=True)
    (files / 'template' / app).write_bytes(b'new application')
    (files / 'template/drive_c/users/wecom' / backup).mkdir(parents=True)
    (files / 'template/drive_c/users/wecom' / backup / 'base.ini').write_text('new')

    def check_template_digests():
        stage = root / 'template-modes'
        staged = stage / 'files'
        shutil.copytree(files, staged)
        template = staged / 'template'
        application = (template / app).parent
        mail = template / 'drive_c/users/wecom' / backup
        fonts = template / 'drive_c/windows/Fonts'
        symbol = application / spec['wecom_version'] / spec['tray_icon']['symbol']
        symbol.parent.mkdir(parents=True)
        symbol.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
                          '<rect width="8" height="16" fill="#336699"/></svg>')
        # A build with umask 002 must describe the same installed files as one with umask 022.
        for path in (template / app, mail / 'base.ini', fonts / 'test.ttf'):
            path.chmod(0o664)
        tray = dict(spec['tray_icon'], frame='32x32-1234abcd', symbol_sha256=package['digest'](symbol))
        for invalid in (dict(tray, version='other'), dict(tray, symbol_sha256='0' * 64), dict(tray, frame='../x')):
            try:
                package['render_tray_icons'](application, template / 'bad', dict(spec, tray_icon=invalid))
            except ValueError:
                assert not (template / 'bad').exists()
            else:
                raise AssertionError('Accepted invalid tray specification')
        package['write_template_metadata'](dict(spec, tray_icon=tray), staged, template, application)
        package['normalize_modes'](stage)
        for size in (16, 20, 24, 28, 32, 48, 64):
            rendered = template / f'wecom-compat/tray/32x32-1234abcd-{size}.argb'
            row = bytes.fromhex('ff336699') * (size // 2) + bytes(2 * size)
            assert rendered.read_bytes() == row * size
        configs = template / 'wecom-compat/configs'
        digest = package['digest_runtime']
        expected = [digest(application), digest(mail), digest(fonts)]
        actual = (configs / 'application.sha256').read_text().split() + (configs / 'fonts.sha256').read_text().split()
        assert actual == expected, (actual, expected)
        recorded = (template / '.wecom-application.sha256').read_text().split()
        assert recorded == [spec['package_version'], *expected[:2]], recorded
        report.append({'case': stage.name, 'passed': True})

    for name in ('wine', 'wineserver'):
        executable = files / 'wine/bin' / name
        executable.write_text('''#!/usr/bin/env python3
import fcntl, json, os, pathlib, sys
prefix = pathlib.Path(os.environ['WINEPREFIX'])
blocked = ('WINEARCH', 'WINELOADER', 'WINELOADERNOEXEC', 'WINEDLLPATH', 'WINESERVERSOCKET')
dirty = {key: os.environ[key] for key in blocked if key in os.environ}
assert not dirty, dirty
assert not pathlib.Path('/proc/self/fd/9').exists(), ('inherited setup.lock', sys.argv)
if os.environ.get('TEST_SETUP_LOCK') and sys.argv[1:2] == ['explorer.exe']:
    with (prefix.parent / 'setup.lock').open() as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise AssertionError('setup.lock released before Explorer started WeCom')
registry_import = None
if sys.argv[1:3] == ['reg', 'import']:
    raw = pathlib.Path(sys.argv[3]).read_bytes()
    if raw.startswith(b'\\xff\\xfe'): registry_import = raw.decode('utf-16')
with open(os.environ['TEST_CALLS'], 'a') as output:
    output.write(json.dumps({'program': pathlib.Path(sys.argv[0]).name, 'args': sys.argv[1:],
                            'cef_cache': os.environ.get('WECOM_SHARED_CEF_IMAGE'),
                            'pe_cache': os.environ.get('WECOM_SHARED_PE_IMAGE'),
                            'dll_overrides': os.environ.get('WINEDLLOVERRIDES'),
                            'registry_import': registry_import,
                            'startup_prepared': os.environ.get('WECOM_STARTUP_PREPARED'),
                            'private_xim': os.environ.get('TEST_XIM_LAUNCH'),
                            'tray_dpi': os.environ.get('WINE_X11_GNOME_TRAY_DPI'),
                            'tray_icons': os.environ.get('WINE_X11_TRAY_ICONS'),
                            'frame': os.environ.get('WINE_X11_OWNED_FRAME'),
                            'preload': os.environ.get('LD_PRELOAD'),
                            'locale': {key: os.environ.get(key) for key in
                                       ('LANG', 'LC_CTYPE', 'LC_MESSAGES', 'LC_ALL')},
                            'lock_exists': (prefix / 'drive_c/ProgramData/boost_interprocess/test/'
                                            'WXWORK-TBS-HELPER-LOCK').exists()}) + '\\n')
if pathlib.Path(sys.argv[0]).name == 'wineserver' and os.environ.get('TEST_SERVER_ERROR'):
    sys.exit(int(os.environ['TEST_SERVER_ERROR']))
if sys.argv[1:3] == ['reg', 'import'] and os.environ.get('TEST_CONFIGURE_ERROR'):
    sys.exit(38)
if sys.argv[1:3] == ['reg', 'add'] and os.environ.get('TEST_ADD_ERROR'):
    sys.exit(38)
if pathlib.Path(sys.argv[0]).name == 'wineserver' and os.environ.get('TEST_BUSY') == '1':
    stopped = prefix / '.mock-server-stopped'
    if sys.argv[1:] == ['-k']:
        import signal
        os.kill(int(os.environ['TEST_SERVICE_PID']), signal.SIGTERM)
        stopped.touch()
    elif not stopped.exists():
        sys.exit(124)
''')
        executable.chmod(0o755)

    # prepare-startup intentionally recognizes executable identity, not argv alone.
    server = root / 'busy-server/wine'
    server.parent.mkdir()
    subprocess.run(['cc', '-x', 'c', '-', '-o', str(server)],
                   input='#include <unistd.h>\nint main(void) { sleep(30); }\n', text=True, check=True)

    check_launches(root, files, scripts, fonts, server)
    if not args.clean_env:
        check_template_digests()
        check_upgrades(root, files, manifest)
        check_prefix_state(root, files, scripts, server)


def check_launches(root, files, scripts, fonts, server):
    base_env = {key: value for key, value in os.environ.items() if key not in blocked}
    for key in ('WECOM_SHARED_CEF_IMAGE', 'WECOM_SHARED_PE_IMAGE', 'WECOM_CEF_IME_FIX', 'WECOM_IME_FIX',
                'WINE_X11_OWNED_FRAME', 'LD_PRELOAD', 'WECOM_IBUS_XIM_HELPER', 'WECOM_WINE_INITIAL_THREAD_DPI',
                'WECOM_STARTUP_PREPARED', 'WECOM_REUSE_DESKTOP', 'TEST_SERVER_ERROR', 'TEST_CONFIGURE_ERROR'):
        base_env.pop(key, None)
    base_env.update(DISPLAY=':100', XDG_SESSION_TYPE='wayland', XDG_CURRENT_DESKTOP='ubuntu:GNOME',
                    XMODIFIERS='@im=ibus', WECOM_DPI='96', WECOM_WINE_BIN=str(files / 'wine/bin/wine'),
                    WECOM_WINESERVER=str(files / 'wine/bin/wineserver'))
    if not args.clean_env:
        base_env.update({key: 'inherited-invalid-value' for key in blocked})
        base_env.update(WINE_X11_GNOME_TRAY_DPI='144', WINE_X11_TRAY_ICONS='/old/tray')
    empty_locales = root / 'empty-locales'
    empty_locales.mkdir()

    def prefix_snapshot(prefix):
        return {path.relative_to(prefix): path.lstat().st_ctime_ns for path in prefix.rglob('*')}

    def run_case(name, mode, *, env=None, client=None, background=None, linked_prefix=False, incomplete=False,
                 bare_prefix=False, old_package=False, invalid_settings=None, meeting_dpi=None, old_rich=None,
                 configured=False, font_state_current=False, missing_private=None):
        busy = client is not None
        data = root / name
        prefix = data / 'wecom/prefix'
        (prefix / app).parent.mkdir(parents=True)
        (prefix / app).write_bytes(b'old application')
        if not incomplete:
            (prefix / 'system.reg').touch()
        if busy and not old_package:
            (prefix / '.wecom-application').write_text('test-revision\n')
        (prefix / 'user.reg').write_text('[Control Panel\\\\Desktop]\n"LogPixels"=dword:00000060\n\n'
                                         '[Software\\\\Wine\\\\Fonts]\n"LogPixels"=dword:00000060\n')
        for directory in ('system32', 'syswow64'):
            (prefix / 'drive_c/windows' / directory).mkdir(parents=True)
        if not bare_prefix:
            (prefix / 'wecom-compat').mkdir()
            (prefix / 'drive_c/users' / os.environ['USER'] / backup).mkdir(parents=True)
        profile = prefix / 'drive_c/users' / os.environ['USER']
        if incomplete:
            (profile / 'account-data').write_bytes(b'preserve existing files')
        lock = prefix / 'drive_c/ProgramData/boost_interprocess/test/WXWORK-TBS-HELPER-LOCK'
        lock.parent.mkdir(parents=True)
        original = b'\x01' + bytes(11)
        lock.write_bytes(original)
        if linked_prefix:
            account = data / 'account'
            prefix.rename(account)
            prefix.symlink_to(account, target_is_directory=True)
        calls = data / 'calls.jsonl'
        env = base_env | (env or {})
        env.update(WECOM_PREFIX=str(prefix), WINEPREFIX=str(prefix), XDG_DATA_HOME=str(data),
                   XDG_RUNTIME_DIR=str(data), TEST_CALLS=str(calls), TEST_PREPARES=str(data / 'prepares.jsonl'))

        def setting(path, key, value_name, value):
            section = key.replace('\\', '\\\\')
            with path.open('a') as output:
                output.write('\n[' + section + ']\n"' + value_name + '"=dword:' + f'{value:08x}' + '\n')
        image_options = r'Software\Microsoft\Windows NT\CurrentVersion\Image File Execution Options'
        if meeting_dpi is not None:
            setting(prefix / 'system.reg', image_options + r'\wwmapp.exe', 'dpiAwareness', meeting_dpi)
        if old_rich is not None:
            setting(prefix / 'user.reg', r'Software\Wine\AppDefaults\WXWork.exe\RichEdit', 'DuiLibIMEContext', old_rich)
        if configured:
            setting(prefix / 'user.reg', r'Software\Wine\X11 Driver', 'TrackDesktopDpi', 0)
            for image, key, value in [('WeMail.exe', 'dpiAwareness', 1), ('FlutterPlugins.exe', 'dpiAwareness', 1),
                                      ('wwmapp.exe', 'wineInitialThreadDpiAwareness', 3)]:
                setting(prefix / 'system.reg', image_options + '\\' + image, key, value)
        stamp_path = prefix / '.wecom-display-fonts.json'
        if invalid_settings is not None:
            stamp_path.write_bytes(invalid_settings)
        elif busy and not old_package:
            stamp_path.write_text('{"runtime":"test-runtime"}')
        elif configured or font_state_current:
            language = subprocess.check_output(['python3', str(scripts / 'select-locale.py')], env=env, text=True).strip()
            revision = hashlib.sha256(b'test-fonts\nREGEDIT4\nREGEDIT4\n').hexdigest()
            destination = prefix / 'drive_c/windows/Fonts'
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fonts / 'test.ttf', destination / 'test.ttf')
            stamp_path.write_text(json.dumps({'dpi':96, 'manual':True, 'fonts':revision, 'locale':language,
                                              'runtime':'test-runtime'}))
        original_stamp = stamp_path.read_bytes() if stamp_path.exists() else None
        original_user_registry = (prefix / 'user.reg').read_bytes()
        if missing_private:
            env.pop(missing_private)
        old_file = (prefix / app).open('rb')
        old_mapping = mmap.mmap(old_file.fileno(), 0, access=mmap.ACCESS_READ)
        running = None
        if client or background:
            running = subprocess.Popen([client or background], executable=str(server), env=env)
            env['TEST_BUSY'] = '1'
            if background:
                env['TEST_SERVICE_PID'] = str(running.pid)
        try:
            if mode == 'direct':
                command = scripts / 'launch-wecom.sh'
            else:
                command = files / ('start.sh' if mode == 'upgrade' else 'launch.sh')
            active_prefix = mode == 'upgrade' and busy
            reuse_desktop = active_prefix and client == 'WXWork.exe'
            if active_prefix:
                before = prefix_snapshot(prefix)
            result = subprocess.run(['bash', str(command)], env=env, capture_output=True, timeout=10)
            if active_prefix:
                assert prefix_snapshot(prefix) == before, (name, 'activation changed the running prefix')
            server_error = int(env.get('TEST_SERVER_ERROR', 0))
            configure_error = env.get('TEST_CONFIGURE_ERROR')
            expected = server_error or (1 if missing_private else 0)
            if incomplete and busy:
                expected = 124
            elif busy and invalid_settings is not None:
                expected = 2
            elif (busy and old_package) or configure_error:
                expected = 1
            assert result.returncode == expected, (name, result.returncode, result.stderr,
                                                   (files / 'logs/launch.log').read_text()
                                                   if (files / 'logs/launch.log').exists() else '')
            events = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
            prepares = data / 'prepares.jsonl'
            prepare_count = len(prepares.read_text().splitlines()) if prepares.exists() else 0
            skip_prepare = missing_private or server_error or active_prefix
            assert prepare_count == int(not skip_prepare), (name, prepare_count)
            if missing_private:
                assert not events and missing_private.encode() in result.stderr, (name, events, result.stderr)
                report.append({'case':name,'passed':True,'exit_code':result.returncode,'prepare_count':0})
                return
            if mode != 'direct':
                assert all(event['cef_cache'] == env.get('WECOM_SHARED_CEF_IMAGE', '1') for event in events), events
                assert all(event['pe_cache'] == env.get('WECOM_SHARED_PE_IMAGE', '1') for event in events), events
            wine = [event for event in events if event['program'] == 'wine']
            boots = [event for event in wine if event['args'][0] == 'wineboot']
            assert len(boots) == int(incomplete and not busy and not server_error), events
            if boots:
                assert boots[0]['args'] == ['wineboot', '--init'], boots
                assert boots[0]['dll_overrides'] == 'mscoree,mshtml,winemenubuilder=', boots
                assert not boots[0]['lock_exists'], boots
                assert wine[0] == boots[0], wine
            wine = [event for event in wine if event['args'][0] != 'wineboot']
            launches = [event for event in wine if event['args'][0] != 'reg']
            assert len(launches) == (0 if expected else 1), events
            if configure_error:
                assert wine and not launches, events
                assert not (prefix / '.wecom-application').exists(), name
                if original_stamp:
                    expected_stamp = json.loads(original_stamp)
                    del expected_stamp['runtime']  # Missing private modules had to be replaced.
                    assert json.loads(stamp_path.read_bytes()) == expected_stamp, name
                else:
                    assert not stamp_path.exists(), name
                assert (prefix / app).read_bytes() == b'old application', name
                report.append({'case': name, 'passed': True, 'exit_code': result.returncode})
                return
            if busy and (old_package or invalid_settings is not None):
                assert not wine and running.poll() is None, name
                assert (prefix / app).read_bytes() == b'old application', name
                assert lock.read_bytes() == original, name
                report.append({'case': name, 'passed': True, 'exit_code': result.returncode})
                return
            if launches:
                launch = launches[0]
                language = launch['locale']
                assert language['LANG'] == language['LC_CTYPE'] == language['LC_MESSAGES'], language
                assert language['LC_ALL'] is None, language
                if env.get('LOCPATH') == str(empty_locales):
                    assert language['LC_CTYPE'] == 'C.UTF-8', language
                assert all(event['locale'] == language for event in wine), events
                locale_env = env.copy()
                locale_env.pop('LC_ALL', None)
                locale_env.update({key: value for key, value in language.items() if value is not None})
                assert subprocess.check_output(['locale', 'charmap'], env=locale_env).strip() == b'UTF-8', language
                if mode == 'upgrade' and not busy:
                    stamp = json.loads((prefix / '.wecom-display-fonts.json').read_text())
                    assert stamp['locale'] == language['LC_CTYPE'], stamp
                gnome = env['XDG_SESSION_TYPE'] == 'wayland' and 'GNOME' in env['XDG_CURRENT_DESKTOP'].split(':')
                named = (mode != 'direct' and gnome and env['XMODIFIERS'] == '@im=ibus'
                         and os.access('/usr/libexec/ibus-x11', os.X_OK))
                assert bool(launch['private_xim']) == named, (name, launch)
                assert all(not event['private_xim'] for event in events if event is not launch), (name, events)
                native_ime = env.get('WECOM_CEF_IME_FIX', '1') == '1'
                feature = '--disable-features=TSFImeSupport'
                if mode == 'direct':
                    assert launch['frame'] == env.get('WINE_X11_OWNED_FRAME'), (name, launch)
                else:
                    assert launch['frame'] == '1', (name, launch)
                    assert launch['tray_dpi'] == ('192' if gnome else None), (name, launch)
                    assert launch['tray_icons'] == (str(scripts.parent / 'tray') if gnome else None), (name, launch)
                if reuse_desktop:
                    assert launch['args'][0] == str(prefix.resolve() / app), (name, launch)
                else:
                    assert launch['args'][:2] == ['explorer.exe', '/desktop'], (name, launch)
                assert launch['args'].count(feature) == int(native_ime), (name, launch)
                if native_ime:
                    assert launch['args'][-1] == feature, (name, launch)
                assert launch['preload'] is None, (name, launch)
                if mode == 'upgrade':
                    assert launch['startup_prepared'] == '1', (name, launch)
            assert old_mapping[:] == b'old application', (name, 'updated an existing file mapping')
            if incomplete:
                assert (prefix / 'user.reg').read_bytes() == original_user_registry
                assert (profile / 'account-data').read_bytes() == b'preserve existing files'
                assert not (prefix / 'prefix').exists()
                if busy:
                    assert not wine and not (prefix / 'system.reg').exists()
                    report.append({'case': name, 'passed': True, 'exit_code': result.returncode})
                    return
                assert (prefix / 'system.reg').read_text() == f'"USERNAME"="{os.environ["USER"]}"\n'
                assert (prefix / 'userdef.reg').is_file()
            if server_error:
                assert not wine and (prefix / app).read_bytes() == b'old application', name
                report.append({'case': name, 'passed': True, 'exit_code': result.returncode})
                return
            if busy:
                assert lock.read_bytes() == original, name
                assert not list(prefix.glob('setup-backups/startup-lock-*')), name
                if mode == 'upgrade':
                    assert len(wine) == 1 and (prefix / app).read_bytes() == b'old application', name
                    assert (prefix / '.wecom-application').read_text().strip() == 'test-revision', name
                    assert running.poll() is None, name
            else:
                assert not lock.exists(), (name, events)
                saved = list(prefix.glob('setup-backups/startup-lock-*/WXWORK-TBS-HELPER-LOCK'))
                assert len(saved) == 1 and saved[0].read_bytes() == original, name
                assert all(not event['lock_exists'] for event in wine), (name, events)
                if mode == 'upgrade':
                    assert (prefix / app).read_bytes() == b'new application', name
                    assert (prefix / '.wecom-application').read_text().strip() == 'test-revision', name
                    assert (profile / backup / 'base.ini').read_text() == 'new', name
            registry = [event for event in wine if event['args'][0] == 'reg']
            batches = [event['registry_import'] for event in registry if event['registry_import'] is not None]
            if mode != 'upgrade' or busy:
                assert not registry, events
            else:
                assert len(batches) == int(not configured), (name, batches)
                if batches:
                    batch = batches[0]
                    image_key = 'HKEY_LOCAL_MACHINE\\' + image_options
                    assert 'Wow6432Node' not in batch, (name, batch)
                    for image, value_name, value in [('WeMail.exe', 'dpiAwareness', 1),
                                                      ('FlutterPlugins.exe', 'dpiAwareness', 1),
                                                      ('wwmapp.exe', 'wineInitialThreadDpiAwareness', 3)]:
                        expected_value = f'[{image_key}\\{image}]\n"{value_name}"=dword:{value:08x}'
                        assert expected_value in batch, (name, expected_value, batch)
                    assert ('"dpiAwareness"=-' in batch) == (meeting_dpi == 0), (name, batch)
                    assert ('"DuiLibIMEContext"=-' in batch) == (old_rich is not None), (name, batch)
                imports = [event for event in registry if event['args'][1] == 'import']
                assert len(imports) == (0 if configured else 1 if font_state_current else 3), (name, imports)
                assert wine[:len(registry)] == registry, events
            report.append({'case': name, 'passed': True, 'wine_calls': len(wine), 'wineboot_calls': len(boots),
                           'configuration_batches': len(batches), 'prepare_count': prepare_count,
                           'exit_code': result.returncode,
                           'locale': launches[0]['locale'] if launches else None})
        finally:
            old_mapping.close()
            old_file.close()
            if running:
                running.terminate()
                running.wait(timeout=5)

    run_case('ubuntu-idle', 'ubuntu')
    run_case('ubuntu-fcitx', 'ubuntu', env={'XMODIFIERS': '@im=fcitx'})
    run_case('ubuntu-x11', 'ubuntu', env={'XDG_SESSION_TYPE': 'x11'})
    run_case('kde-wayland', 'ubuntu', env={'XDG_CURRENT_DESKTOP': 'KDE'})
    run_case('ubuntu-busy', 'ubuntu', client='WXWork.exe')
    run_case('upgrade-idle', 'upgrade')
    run_case('upgrade-package-busy', 'upgrade', client='WXWork.exe', old_package=True)
    run_case('upgrade-busy-truncated-settings', 'upgrade', client='WXWork.exe', invalid_settings=b'{"runtime":')
    run_case('upgrade-busy-invalid-settings', 'upgrade', client='WeMail.exe', invalid_settings=b'[]')
    run_case('repair-idle-settings', 'upgrade', invalid_settings=b'{"runtime":')
    run_case('upgrade-same-version-different-runtime', 'upgrade', client='WXWork.exe',
             invalid_settings=b'{"runtime":"other-runtime"}')
    import_error = {'TEST_CONFIGURE_ERROR': '1'}
    run_case('upgrade-configuration-failure', 'upgrade', env=import_error)
    run_case('upgrade-batch-import-failure', 'upgrade', env=import_error, font_state_current=True)
    run_case('upgrade-prefix-without-compat-or-mail', 'upgrade', bare_prefix=True)
    run_case('upgrade-cef-cache-disabled', 'upgrade', env={'WECOM_SHARED_CEF_IMAGE': '0'})
    run_case('upgrade-pe-cache-disabled', 'upgrade', env={'WECOM_SHARED_PE_IMAGE': '0'})
    run_case('upgrade-busy', 'upgrade', client='WXWork.exe')
    run_case('upgrade-other-client', 'upgrade', client='WeMail.exe')
    run_case('upgrade-background', 'upgrade', background=r'C:\windows\system32\explorer.exe')
    run_case('upgrade-previous-package-helper', 'upgrade', background='titlebar-managed.exe')
    run_case('upgrade-busy-linked-prefix', 'upgrade', client='WXWork.exe', linked_prefix=True)
    run_case('incomplete-prefix', 'upgrade', incomplete=True)
    run_case('incomplete-linked-prefix', 'upgrade', incomplete=True, linked_prefix=True)
    run_case('incomplete-busy-prefix', 'upgrade', incomplete=True, client='WXWork.exe')
    run_case('upgrade-server-error', 'upgrade', env={'TEST_SERVER_ERROR': '2'})
    run_case('direct-idle', 'direct')
    invalid_locale = {'LC_ALL': 'wecom-test-unavailable.UTF-8'}
    run_case('upgrade-invalid-locale', 'upgrade', env=invalid_locale)
    run_case('direct-invalid-locale', 'direct', env=invalid_locale)
    missing_locale = {'LOCPATH': str(empty_locales)}
    run_case('upgrade-no-chinese-locale', 'upgrade', env=missing_locale)
    run_case('direct-no-chinese-locale', 'direct', env=missing_locale)
    run_case('ubuntu-cef-ime-disabled', 'ubuntu', env={'WECOM_CEF_IME_FIX': '0'})
    run_case('direct-cef-ime-opt-in', 'direct', env={'WECOM_CEF_IME_FIX': '1'})
    run_case('direct-frame-cef-ime-opt-in', 'direct', env={'WECOM_CEF_IME_FIX': '1', 'WINE_X11_OWNED_FRAME': '1'})
    run_case('upgrade-legacy-meeting-dpi', 'upgrade', meeting_dpi=0)
    run_case('upgrade-configured-meeting-dpi', 'upgrade', meeting_dpi=2)
    run_case('upgrade-old-rich-edit-on', 'upgrade', old_rich=1)
    run_case('upgrade-old-rich-edit-off', 'upgrade', old_rich=0)
    run_case('upgrade-already-configured', 'upgrade', configured=True)
    run_case('direct-missing-private-wine', 'direct', missing_private='WECOM_WINE_BIN')
    run_case('direct-missing-private-server', 'direct', missing_private='WECOM_WINESERVER')


def check_upgrades(root, files, manifest):
    modules = json.loads(manifest.read_text())
    first, second = list(dict.fromkeys(modules.values()))[:2]
    first_target = next(t for t, src in modules.items() if src == first)
    replacement = root / 'replacement'
    shutil.copytree(files, replacement)
    (replacement / 'template/wecom-compat/configs/application.sha256').write_text('new-app test-mail\n')
    (replacement / 'application-version').write_text('5.0.test changed-revision\n')
    (replacement / 'wine-runtime-id').write_text('replacement-runtime\n')
    (replacement / 'template' / app).write_bytes(b'changed application')
    (replacement / first).write_bytes(b'changed runtime')

    def interrupted_update(failure, retry):
        name = 'upgrade-' + failure + ('-retry' if retry else '-rollback')
        data = root / name
        prefix = data / 'wecom/prefix'
        shutil.copytree(files / 'template', prefix)
        (prefix / 'user.reg').write_text('[Control Panel\\\\Desktop]\n"LogPixels"=dword:00000090\n')
        env = os.environ | dict(XDG_DATA_HOME=str(data), TEST_CALLS=str(data / 'calls'),
                                TEST_PREPARES=str(data / 'prepares'))
        env.pop('WECOM_DPI', None)

        def launch(package, **options):
            return subprocess.run(['bash', package / 'start.sh'], env=env | options, capture_output=True, timeout=12)

        initial = launch(files, TEST_SETUP_LOCK='1')
        assert initial.returncode == 0, initial.stderr
        marker = prefix / '.wecom-application'
        settings = prefix / '.wecom-display-fonts.json'
        if failure == 'reg-add':
            failed = launch(replacement, TEST_ADD_ERROR='1')
            assert failed.returncode == 38 and not marker.exists(), failed.stderr
            assert (prefix / app).read_bytes() == b'changed application'
        else:
            (replacement / second).unlink()
            failed = launch(replacement)
            assert failed.returncode and b'FileNotFoundError' in failed.stderr, failed.stderr
            shutil.copy2(files / second, replacement / second)
        assert (prefix / first_target).read_bytes() == b'changed runtime'
        stamp = json.loads(settings.read_text())
        assert 'runtime' not in stamp and stamp['manual'] and stamp['dpi'] == 144, stamp
        selected = replacement if retry else files
        recovered = launch(selected)
        assert recovered.returncode == 0, recovered.stderr
        assert (prefix / app).read_bytes() == (selected / 'template' / app).read_bytes()
        assert (prefix / first_target).read_bytes() == (selected / first).read_bytes()
        revision = (selected / 'application-version').read_text().strip()
        assert marker.read_text().strip() == revision.split()[1]
        assert json.loads(settings.read_text())['runtime'] == (selected / 'wine-runtime-id').read_text().strip()
        report.append({'case': name, 'passed': True})

    def runtime_only_upgrade():
        data = root / 'wine-only-upgrade'
        prefix = data / 'wecom/prefix'
        # Let start.sh relocate the template profile just as it does for a new user.
        env = os.environ | dict(XDG_DATA_HOME=str(data), TEST_CALLS=str(data / 'calls'),
                                TEST_PREPARES=str(data / 'prepares'), WECOM_DPI='96')
        subprocess.run(['bash', files / 'start.sh'], env=env, check=True, capture_output=True, timeout=12)
        # The fake reg.exe records imports without writing them back to the prefix.
        (prefix / 'user.reg').write_text('[Control Panel\\\\Desktop]\n"LogPixels"=dword:00000060\n')
        stamp = prefix / '.wecom-display-fonts.json'
        committed = stamp.stat()
        pending = stamp.with_suffix('.new')
        pending.write_text('{"dpi": 144}\n')
        subprocess.run(['bash', files / 'start.sh'], env=env, check=True, capture_output=True, timeout=12)
        assert not pending.exists() and os.path.samestat(committed, stamp.stat())
        assert committed.st_ctime_ns == stamp.stat().st_ctime_ns and json.loads(stamp.read_text())['dpi'] == 96
        report.append({'case': 'unchanged-settings-after-interruption', 'passed': True})

        update = root / 'runtime-only'
        shutil.copytree(files, update)
        (update / 'application-version').write_text('5.0.test another-revision\n')
        (update / 'wine-runtime-id').write_text('another-runtime\n')
        (update / first).write_bytes(b'new module')
        paths = [prefix / app, prefix / 'drive_c/windows/Fonts/test.ttf',
                 prefix / 'drive_c/users' / os.environ['USER'] / backup / 'base.ini']
        before = [p.stat().st_ctime_ns for p in paths]
        subprocess.run(['bash', update / 'start.sh'], env=env, check=True, capture_output=True, timeout=12)
        assert (prefix / first_target).read_bytes() == b'new module'
        assert (prefix / '.wecom-application').read_text().strip() == 'another-revision'
        digest = prefix / '.wecom-application.sha256'
        expected = 'another-revision test-app test-mail\n'
        assert digest.read_text() == expected
        assert [p.stat().st_ctime_ns for p in paths] == before
        report.append({'case': data.name, 'passed': True})

        # Reuse needs both the executable and the matching content digest.
        for name, path in (('application', paths[0]), ('digest', digest)):
            paths[0].write_bytes(b'old application')
            path.unlink()
            subprocess.run(['bash', update / 'start.sh'], env=env, check=True, capture_output=True, timeout=12)
            assert paths[0].read_bytes() == b'new application' and digest.read_text() == expected
            report.append({'case': 'same-revision-missing-' + name, 'passed': True})

        # A pre-digest launcher overwrites the files and release marker but leaves the new digest behind.
        marker = prefix / '.wecom-application'
        marker.write_text('5.0.13.6005-5\n')
        paths[0].write_bytes(b'old application')
        paths[2].write_bytes(b'old mail')
        calls = data / 'calls'
        calls.write_text('')
        subprocess.run(['bash', update / 'start.sh'], env=env, check=True, capture_output=True, timeout=12)
        assert paths[0].read_bytes() == b'new application' and paths[2].read_text() == 'new'
        assert marker.read_text().strip() == 'another-revision'
        commands = [json.loads(line)['args'] for line in calls.read_text().splitlines()]
        settings = {cmd[4]: cmd[8] for cmd in commands if cmd[:2] == ['reg', 'add']}
        assert settings == {'Version': '5.0.test', 'WeMeetDir': r'C:\Program Files (x86)\WXWork\5.0.test\WeMeet'}
        report.append({'case': 'upgrade-after-legacy-downgrade', 'passed': True})

        # Optional updater disabling uses a dedicated suffix and survives application resync.
        app_dir = prefix / app.parent
        upgrader = app_dir / 'WXWorkUpgrader/WXWorkUpgrader.exe'
        tpl_upgrader = update / 'template' / app.parent / 'WXWorkUpgrader/WXWorkUpgrader.exe'
        tpl_upgrader.parent.mkdir(parents=True, exist_ok=True)
        tpl_upgrader.write_bytes(b'packaged-upgrader')
        user_disabled = app_dir / 'custom.exe.disabled'
        user_disabled.write_bytes(b'user-managed')
        upgrader.parent.mkdir(parents=True, exist_ok=True)
        upgrader.write_bytes(b'old-upgrader')
        (update / 'application-version').write_text('5.0.test updater-revision\n')
        (update / 'template/wecom-compat/configs/application.sha256').write_text('test-app-v2 test-mail\n')
        prepares = data / 'prepares'
        prepares.write_text('')
        subprocess.run(['bash', update / 'start.sh'],
                       env=env | {'WECOM_DISABLE_UPDATER': '1', 'WECOM_PRUNE_DUMPS': '0'},
                       check=True, capture_output=True, timeout=12)
        assert not upgrader.exists()
        assert (upgrader.with_name('WXWorkUpgrader.exe.wecom-disabled')).read_bytes() == b'packaged-upgrader'
        assert user_disabled.read_bytes() == b'user-managed'
        prepare_args = json.loads(prepares.read_text().splitlines()[-1])
        assert '--prune-dumps' not in prepare_args
        subprocess.run(['bash', update / 'start.sh'],
                       env=env | {'WECOM_DISABLE_UPDATER': '0'},
                       check=True, capture_output=True, timeout=12)
        assert upgrader.read_bytes() == b'packaged-upgrader'
        assert not upgrader.with_name('WXWorkUpgrader.exe.wecom-disabled').exists()
        prepare_args = json.loads(prepares.read_text().splitlines()[-1])
        assert '--prune-dumps' in prepare_args
        report.append({'case': 'optional-updater-disable-and-dump-flag', 'passed': True})

    runtime_only_upgrade()
    for failure in ('reg-add', 'second-dll'):
        for retry in (False, True):
            interrupted_update(failure, retry)


def check_prefix_state(root, files, scripts, server):
    sys.path.insert(0, str(scripts))
    from prefix_processes import State, prefix_state, wait_idle

    actions = runpy.run_path(str(files / 'prefix-state.py'))
    # The final client can exit between the busy check and reading the activation markers.
    startup = actions['startup_state']
    closing = root / 'closing'
    closing.mkdir()
    for revision, runtime in (('test-revision', 'test-runtime'), ('old', 'test-runtime'), ('test-revision', 'old')):
        (closing / '.wecom-application').write_text(revision)
        (closing / '.wecom-display-fonts.json').write_text(json.dumps({'runtime': runtime}))
        for remaining in (State.IDLE, State.SERVICES):
            wait = Mock(side_effect=[124, 0])
            with patch.dict(startup.__globals__, prefix_state=lambda prefix: remaining, wait_idle=wait):
                assert startup(closing, 'test-revision') == State.IDLE
                assert wait.call_count == 2
            report.append({'case': f'client-exited-{revision}-{runtime}-{remaining.name.lower()}', 'passed': True})

    # Explorer can keep running after a failed CreateProcess or an early WXWork exit.
    launch = actions['launch']
    for state in (State.WECOM, State.SERVICES, State.APPLICATION, State.UNKNOWN):
        with patch.dict(launch.__globals__, HANDOFF_TIMEOUT=0, prefix_state=lambda prefix: state), \
                patch.object(subprocess, 'Popen') as spawn, patch.object(os, 'close') as close:
            child = spawn.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired('explorer.exe', 0.1), 0]
            assert launch(root) == (0 if state == State.WECOM else 2), state
            close.assert_called_once_with(9)
            assert child.wait.call_count == (2 if state == State.WECOM else 1), state
            child.terminate.assert_not_called()
            child.kill.assert_not_called()
        report.append({'case': 'explorer-handoff-' + state.name.lower(), 'passed': True})

    # Simulate a successful registry import followed by failure before the application marker is committed.
    configure = runpy.run_path(str(files / 'configure-prefix.py'))['configure']
    for actual, expected, manual in ((144, 96, False), (120, 120, True)):
        data = root / f'interrupted-dpi-{actual}'
        prefix = data / 'wecom/prefix'
        shutil.copytree(files / 'template', prefix)
        stamp = prefix / '.wecom-display-fonts.json'
        stamp.write_text(json.dumps({'dpi': 96, 'manual': False}))

        def set_current_dpi(value):
            (prefix / 'user.reg').write_text(f'[Control Panel\\\\Desktop]\n"LogPixels"=dword:{value:08x}\n')

        with patch.dict(os.environ, TEST_CALLS=str(data / 'calls')), patch('builtins.print'):
            os.environ.pop('WECOM_DPI', None)
            set_current_dpi(96)
            with patch.dict(configure.__globals__, desktop_dpi=lambda: 144):
                configure(files, prefix, idle_checked=True, stage_settings=True)
            assert json.loads(stamp.read_text())['pending_dpi'] == 144
            set_current_dpi(actual)
            with patch.dict(configure.__globals__, desktop_dpi=lambda: 96):
                configure(files, prefix, idle_checked=True)
        settings = json.loads(stamp.read_text())
        assert settings['dpi'] == expected and settings['manual'] == manual and 'pending_dpi' not in settings
        report.append({'case': data.name, 'passed': True})

    # Interrupt setup after publishing the registries, then restart without a DPI override.
    data = root / 'restore-both-registries'
    prefix = data / 'wecom/prefix'
    prefix.mkdir(parents=True)
    stamp = prefix / '.wecom-display-fonts.json'
    stamp.write_text(json.dumps({'dpi': 120, 'manual': False}))
    template = data / 'staged'
    shutil.copytree(files / 'template', template)
    other = '[Other]\n"LogPixels"=dword:00000070\n'
    template_reg = ('[Control Panel\\\\Desktop] 1234\n#time=1\n"LogPixels"=dword:000000c0\n'
                    '[Software\\\\Wine\\\\Fonts]\n"LogPixels"=dword:000000c0\n' + other)
    (template / 'user.reg').write_text(template_reg)
    relocate = [sys.executable, files / 'relocate-prefix.py']
    restore = [*relocate, template, os.environ['USER'], '--restore-to', prefix]
    subprocess.run(restore, check=True)
    assert not stamp.exists()
    assert (template / 'drive_c/users/wecom').is_dir() and not (prefix / 'wecom-compat').exists()
    assert not (template / app).samefile(prefix / app)
    assert not (template / 'system.reg').samefile(prefix / 'system.reg')
    assert not (prefix / '.wecom-application').exists()
    assert (prefix / 'drive_c/users' / os.environ['USER'] / backup / 'base.ini').is_file()
    report.append({'case': 'restored-files-independent-of-template', 'passed': True})
    assert (template / 'user.reg').read_text() == template_reg
    fresh = data / 'fresh'
    shutil.copytree(template, fresh)
    subprocess.run([*relocate, fresh, os.environ['USER']], check=True)
    with patch.dict(os.environ, TEST_CALLS=str(data / 'calls')), patch('builtins.print'):
        os.environ.pop('WECOM_DPI', None)
        for name, target, dpi in (('interrupted-first-launch', fresh, 96), (data.name, prefix, 120)):
            with patch.dict(configure.__globals__, desktop_dpi=lambda: dpi):
                configure(files, target, idle_checked=True)
            restored = json.loads((target / stamp.name).read_text())
            assert restored['dpi'] == dpi and not restored['manual'], restored
            assert other in (target / 'user.reg').read_text()
            report.append({'case': name, 'passed': True})

        # The same LogPixels in a user's existing registry is not evidence of automatic DPI.
        (prefix / 'user.reg').write_text(template_reg)
        for name, contents in (('missing', None), ('truncated', '{"dpi":'), ('invalid', '[]')):
            if contents is None:
                stamp.unlink()
                (prefix / 'system.reg').unlink()
                subprocess.run(restore, check=True)
                assert (prefix / 'user.reg').read_text() == template_reg
            else:
                stamp.write_text(contents)
            with patch.dict(configure.__globals__, desktop_dpi=lambda: 120):
                configure(files, prefix, idle_checked=True)
            restored = json.loads(stamp.read_text())
            assert restored['dpi'] == 192 and restored['manual'], restored
            report.append({'case': 'manual-192-' + name, 'passed': True})

    proc = root / 'proc'
    process = proc / '1234'
    process.mkdir(parents=True)
    (process / 'exe').symlink_to(root / 'wine64-preloader (deleted)')
    (process / 'comm').write_text('WXWork.exe\n')
    (process / 'environ').write_bytes(os.fsencode(f'WINEPREFIX={root}') + b'\0')
    (process / 'cmdline').write_bytes(b'WXWork.exe\0')
    assert prefix_state(root, proc) == State.WECOM
    assert prefix_state(files, proc) == State.IDLE
    with patch.object(subprocess, 'run') as waits:
        assert wait_idle(root, server, proc) == 124
        waits.assert_not_called()
    report.append({'case': 'running-client-no-server-wait', 'passed': True})
    with patch.object(Path, 'read_bytes', side_effect=PermissionError()), \
            patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 124)) as calls:
        assert wait_idle(root, server, proc) == 2
        assert [call.args[0][-1] for call in calls.call_args_list] == ['-w']
    report.append({'case': 'unreadable-wine-environment', 'passed': True})
    with patch.object(Path, 'read_bytes', side_effect=ProcessLookupError()):
        assert prefix_state(root, proc) == State.IDLE
    report.append({'case': 'client-exited-during-inspection', 'passed': True})
    prepare = runpy.run_path(str(scripts / 'prepare-startup-real.py'))['prepare']
    lock = root / 'drive_c/ProgramData/boost_interprocess/late/WXWORK-TBS-HELPER-LOCK'
    lock.parent.mkdir(parents=True)
    lock.write_bytes(bytes(12))
    try:
        prepare(root, proc, require_idle=True)
    except SystemExit as error:
        assert 'active' in str(error)
    else:
        raise AssertionError('Setup continued after a client appeared')
    assert lock.read_bytes() == bytes(12)
    report.append({'case': 'client-arrived-before-repair', 'passed': True})

    # Verify dump pruning stays strictly inside whitelisted AppData dump directories.
    dump_prefix = root / 'dump-prune'
    caton = dump_prefix / 'drive_c/users/tester/AppData/Roaming/Tencent/WXWork/Log/caton_dump3/WeMail'
    chat = dump_prefix / 'drive_c/users/tester/Documents/WXWork/12345'
    caton.mkdir(parents=True)
    chat.mkdir(parents=True)
    now = 1_800_000_000
    (chat / 'msg.db').write_bytes(b'chat')
    (chat / 'keep.dmp').write_bytes(b'chat-dump')
    (caton / 'notes.txt').write_bytes(b'notes')
    dumps = []
    for idx, (age_days, size) in enumerate(((1, 100), (2, 120), (3, 150), (10, 80)), start=1):
        path = caton / f'sample-{idx}.dmp'
        path.write_bytes(b'x' * size)
        stamp = now - age_days * 86400
        os.utime(path, (stamp, stamp))
        dumps.append(path)
    symlink_dump = caton / 'outside.dmp'
    symlink_dump.symlink_to(chat / 'keep.dmp')
    prune_dumps = runpy.run_path(str(scripts / 'prepare-startup-real.py'))['prune_dumps']
    removed, freed, kept = prune_dumps(dump_prefix, keep=3, max_days=7, max_bytes=250, now=now)
    assert (removed, freed, kept) == (2, 230, 2), (removed, freed, kept)
    assert dumps[0].exists() and dumps[1].exists()
    assert not dumps[2].exists() and not dumps[3].exists()
    assert (caton / 'notes.txt').exists() and (chat / 'msg.db').exists()
    assert (chat / 'keep.dmp').exists() and symlink_dump.is_symlink()
    report.append({'case': 'prune-dumps-whitelist-and-limits', 'passed': True})


qa = Path(os.environ.get('WECOM_QA_ROOT', repo / '.local-build/launcher-tests'))
qa.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='run-', dir=qa) as temporary:
    run_tests(Path(temporary))
print(json.dumps({'passed': True, 'host_desktop_used': False, 'cases': report}, indent=2))
