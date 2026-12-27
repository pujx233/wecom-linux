#!/usr/bin/env python3
"""Package a verified, never-logged-in WeCom template and its private Wine runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

LAUNCHER_FILES = ('launch.sh', 'start.sh', 'relocate-prefix.py', 'configure-prefix.py', 'prefix-state.py',
                  'patch-wemail.py')


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--baseline', type=Path)
    source.add_argument('--base-package', type=Path)
    parser.add_argument('--baseline-manifest', type=Path)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--helpers', type=Path, help='Include optional standalone font tool')
    parser.add_argument('--wine-source', required=True, type=Path)
    parser.add_argument('--private-source', required=True, type=Path, help='Private Wine dependency archives')
    parser.add_argument('--xlib-source', required=True, type=Path, help='Exact private libX11 source bundle')
    parser.add_argument('--installer', required=True, type=Path)
    parser.add_argument('--archiver', default='7zz', help='Modern 7-Zip executable used to extract the installer')
    parser.add_argument('--stage', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--stage-only', action='store_true')
    args = parser.parse_args()
    if args.baseline and not args.baseline_manifest:
        parser.error('--baseline requires --baseline-manifest')
    return args


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(data)
    return result.hexdigest()


def digest_runtime(root):
    result = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            entry = [relative, 'link', os.readlink(path)]
        elif path.is_file():
            entry = [relative, 'file', stat.S_IMODE(path.stat().st_mode), digest(path)]
        else:
            continue
        result.update((json.dumps(entry, ensure_ascii=True) + '\n').encode())
    return result.hexdigest()


def source_tree(source, directory):
    # Hash the archive bytes, including the CRLF data files under ws2_32.
    index = directory / 'index.git'
    # Git 2.25 only supports SHA-1 and predates --object-format.
    subprocess.run(['git', 'init', '-q', '--bare', index], check=True,
                   env={**os.environ, 'GIT_DEFAULT_HASH': 'sha1'})
    git = ['git', '-c', 'core.autocrlf=false', f'--git-dir={index}', f'--work-tree={source}']
    subprocess.run([*git, 'add', '--force', '--all', '--', '.'], cwd=source, check=True)
    return subprocess.check_output([*git, 'write-tree'], cwd=source, text=True).strip()


def digest_launcher(files):
    names = (*LAUNCHER_FILES, 'application-version', 'wine-version', 'wine-runtime-id', 'wine-prefix-files.json')
    paths = [files / name for name in names]
    compat = files / 'template/wecom-compat'
    paths.extend(p for p in compat.rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    entries = [(str(p.relative_to(files)), digest(p)) for p in sorted(paths)]
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def packaged_validation(spec, packaged, runtime_sha256, launcher_sha256):
    # A previous DEB cannot attest to the archive being assembled, even at the same version.
    return {'package_version': spec['package_version'], 'release_ready': False, 'all_passed': False,
            'source': {'upstream_commit': spec['source_bundle']['upstream_commit'],
                       'tree': spec['source_bundle']['patched_tree'],
                       'cumulative_patch_sha256': spec['wine_patch_sha256']},
            'regression_status': 'not_run', 'runtime_sha256': packaged, 'wine_runtime_sha256': runtime_sha256,
            'launcher_sha256': launcher_sha256}


def overlay(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.packaging')
    shutil.copy2(source, temporary)
    os.replace(temporary, target)


def require(valid, message):
    if not valid:
        raise ValueError(message)


def verify_hash(path, expected):
    require(digest(path) == expected, f'SHA256 mismatch: {path}')


def prefix_components(components):
    folders = {'x86_64-windows': 'system32', 'i386-windows': 'syswow64'}
    targets = {}
    for source in components.values():
        path = Path(source)
        if path.parent.name not in folders:
            continue
        target = Path('drive_c/windows') / folders[path.parent.name] / path.name
        targets[str(target)] = source
    # Wine starts the 64-bit Explorer from both paths in this prefix.
    explorer = 'drive_c/windows/system32/explorer.exe'
    targets['drive_c/windows/explorer.exe'] = targets[explorer]
    return targets


def verify_wine_series(archive, patch_path, bundle, work_dir):
    root = patch_path.parent
    require((root / 'base-revision').read_text().strip() == bundle['upstream_commit'], 'Wrong Wine revision')
    verify_hash(archive, bundle['sha256'])
    patch = patch_path.read_bytes()
    require(hashlib.sha256(patch).hexdigest() == bundle['patch_sha256'], f'Wrong Wine patch: {patch_path}')
    # A cached runtime can still match the release manifest after an edit to the ordered patches.
    replay = json.loads(subprocess.check_output([sys.executable, root / 'export-series.py',
                        '--archive', archive, '--work-dir', work_dir, '--check', patch_path]))
    require(replay['tree'] == bundle['patched_tree'], 'Wine series differs from the release tree')
    return patch


def verify_inputs(args, spec, patch_path):
    require(not args.stage.exists(), f'Use a new staging directory: {args.stage}')
    hashes = set(spec['artifacts_sha256']) - {'libcef.dll'}
    require(hashes == set(spec['wine_components']), 'Wine component and SHA256 manifest keys differ')
    bundle = spec['source_bundle']
    build = json.loads((args.runtime / 'wecom-build.json').read_text())
    require(all(build[key] == bundle[key] for key in ('upstream_commit', 'patched_tree', 'patch_sha256'))
            and build['build'] == spec['wine_build'] and build['wine_version'] == spec['wine_version'],
            'Wine runtime source and release manifest differ')
    require(spec['wine_patch_sha256'] == bundle['patch_sha256'], 'Inconsistent Wine patch hashes')
    verify_hash(args.xlib_source, spec['xlib_source_bundle']['sha256'])
    verify_hash(args.installer, spec['installer_sha256'])
    require(digest_runtime(args.runtime) == spec['wine_runtime_sha256'],
            'Complete Wine runtime differs from the release manifest')
    args.stage.parent.mkdir(parents=True, exist_ok=True)
    return verify_wine_series(args.wine_source, patch_path, bundle, args.stage.parent)


def load_base(args, spec, extracted):
    if args.base_package:
        require(digest(args.base_package) in spec['base_package_sha256'],
                f'Unsupported base package: {args.base_package}')
        subprocess.run(['dpkg-deb', '--extract', str(args.base_package), str(extracted)], check=True)
        base_files = extracted / 'opt/apps/com.qq.wecom.spark/files'
        template_source = base_files / 'template'
        icon_source = extracted / 'usr/share/icons/hicolor/scalable/apps/com.qq.wecom.spark.svg'
        print('Verified the published package containing the prelogin template', flush=True)
        return template_source, icon_source, base_files
    baseline = json.loads(args.baseline_manifest.read_text())
    require(baseline['all_archive_bytes_and_base_files_match'] is True,
            f'Baseline has not been verified: {args.baseline_manifest}')
    require(baseline['archive_sha256'] == spec['prelogin_archive_sha256'], 'Unsupported prelogin baseline archive')
    paths = {str(path.relative_to(args.baseline)) for path in args.baseline.rglob('*')}
    require(paths == set(baseline['manifest']), f'Baseline file list does not match: {args.baseline}')
    hash_cache = {}
    for name, entry in baseline['manifest'].items():
        path = args.baseline / name
        info = path.lstat()
        if entry['type'] == 'file':
            require(stat.S_ISREG(info.st_mode) and info.st_size == entry['size'], f'Invalid baseline file: {path}')
            key = (info.st_dev, info.st_ino, info.st_mtime_ns)
            if key not in hash_cache:
                hash_cache[key] = digest(path)
            require(hash_cache[key] == entry['sha256'], f'Baseline file SHA256 mismatch: {path}')
        elif entry['type'] == 'symlink':
            require(path.is_symlink() and os.readlink(path) == entry['target'], f'Invalid baseline symlink: {path}')
        else:
            require(stat.S_ISDIR(info.st_mode), f'Invalid baseline directory: {path}')
    template_source = args.baseline / 'prefix'
    icon_source = args.baseline / 'wecom.svg'
    print('Verified the immutable prelogin baseline', flush=True)
    return template_source, icon_source, None


def install_application(args, repo, spec, template):
    application = template / 'drive_c/Program Files (x86)/WXWork'
    with tempfile.TemporaryDirectory(prefix='wecom-installer-', dir=args.stage.parent) as temporary:
        vendor = Path(temporary)
        subprocess.run([args.archiver, 'x', '-y', '-o' + str(vendor), str(args.installer)], check=True)
        require((vendor / spec['wecom_version']).is_dir(),
                f"Installer is missing WeCom {spec['wecom_version']}")
        shutil.rmtree(application)
        shutil.copytree(vendor / '$PROGRAMFILES/WXWork', application)
        shutil.copytree(vendor / spec['wecom_version'], application / spec['wecom_version'])
        for name in ('WXWork.exe', 'Uninstall.exe'):
            overlay(vendor / name, application / name)
        versioned = application / spec['wecom_version']
        for archive, directory in (('wemeet.zip', 'WeMeet'), ('FlutterPlugins.zip', 'FlutterPlugins'),
                                   ('dict.zip', 'hotword'),
                                   ('wecomagent-runtime-python-windows-x86-3.10.zip', 'WeComAgent')):
            with zipfile.ZipFile(versioned / archive) as source:
                source.extractall(versioned / directory)
            if archive != 'wemeet.zip':
                (versioned / archive).unlink()
        overlay(versioned / 'WeComAgent/wecom-agent.exe', versioned / 'WeComAgent/wecom.exe')
        backup = Path('Tencent/WeMail/WeMailBak/Base')
        shutil.copytree(vendor / '$APPDATA' / backup,
                        template / 'drive_c/users/wecom/AppData/Roaming' / backup, dirs_exist_ok=True)
        subprocess.run([sys.executable, str(repo / 'runtime/patch-wemail.py'), '--bundled', str(versioned / 'wemail')],
                       check=True)
    return application


def prepare_template(args, repo, spec, files, template, application):
    settings = (template / 'user.reg').read_text().split(r'[Software\\Tencent\\WXWork]', 1)[1].split('\n\n', 1)[0]
    previous = next(line.split('"')[3] for line in settings.splitlines() if line.startswith('"Version"='))
    for name in ('user.reg', 'system.reg'):
        path = template / name
        text = path.read_text()
        path.write_text(text.replace(previous, spec['wecom_version']))
    for path in list(template.rglob('*')):
        if path.is_symlink():
            target = os.readlink(path)
            if '/home/' in target or (path.parent == template / 'dosdevices' and path.name.startswith('com')):
                path.unlink()
        elif path.is_file() and path.suffix.lower() in ('.log', '.dmp', '.mdmp', '.lock', '.pyc'):
            path.unlink()
    compat = template / 'wecom-compat'
    shutil.rmtree(compat)
    for source, target in (('compat', 'scripts'), ('configs', 'configs')):
        shutil.copytree(repo / 'runtime' / source, compat / target, symlinks=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'gnome-*', '*.exe', '*.so'))
    for name, sha256 in spec['helpers_sha256'].items() if args.helpers else ():
        source = Path(name).with_suffix('.c')
        overlay(repo / 'helpers' / source, compat / 'scripts' / source)
        verify_hash(args.helpers / name, sha256)
        overlay(args.helpers / name, compat / 'scripts' / name)
    cef = application / spec['wecom_version'] / 'compatible_web/libcef.dll'
    if digest(cef) != spec['artifacts_sha256']['libcef.dll']:
        temporary = cef.with_suffix('.packaging')
        subprocess.run([sys.executable, str(repo / 'patches/cef/patch-cef-x86.py'), '--source', str(cef),
                        '--output', str(temporary)], check=True)
        os.replace(temporary, cef)
    verify_hash(cef, spec['artifacts_sha256']['libcef.dll'])
    for name, relative in spec['wine_components'].items():
        verify_hash(files / relative, spec['artifacts_sha256'][name])


def strip_runtime(files, template, base_files):
    # Strip only Wine's PE debug data. Keep the prepared vendor files byte-for-byte at this stage.
    staging_root = files.resolve()
    original_wine_files = {}
    for directory in ('x86_64-windows', 'i386-windows'):
        for path in (files / 'wine/lib/wine' / directory).iterdir():
            if not path.is_file() or path.suffix == '.a':
                continue
            require(path.resolve().is_relative_to(staging_root),
                    f'Wine PE file leaves the package staging tree: {path}')
            # Wine also installs drivers, control panels, type libraries and themes in the template.
            original_wine_files[digest(path)] = path
            if base_files:
                old = base_files / path.relative_to(files)
                if old.is_file():
                    original_wine_files[digest(old)] = path
            if path.suffix.lower() not in ('.dll', '.exe'):
                continue
            temporary = path.with_suffix(path.suffix + '.stripped')
            subprocess.run(['objcopy', '--strip-debug', '--preserve-dates', str(path), str(temporary)], check=True)
            before, after = path.read_bytes(), temporary.read_bytes()
            pe_header = struct.unpack_from('<I', before, 60)[0]
            require(before[pe_header + 8:pe_header + 12] == after[pe_header + 8:pe_header + 12],
                    f'Stripping changed the PE timestamp: {path}')
            loaded = []
            for data in (before, after):
                pe = struct.unpack_from('<I', data, 60)[0]
                count = struct.unpack_from('<H', data, pe + 6)[0]
                optional = struct.unpack_from('<H', data, pe + 20)[0]
                sections = []
                for index in range(count):
                    offset = pe + 24 + optional + index * 40
                    name, size, address, raw, pointer = struct.unpack_from('<8sIIII', data, offset)
                    # COFF long section names hold non-runtime DWARF data in this Wine build.
                    if not name.startswith((b'/', b'.debug')):
                        sections.append((name, address, size, data[pointer:pointer + raw]))
                loaded.append(sections)
            require(loaded[0] == loaded[1], f'Stripping changed a runtime section: {path}')
            os.replace(temporary, path)
    for path in template.rglob('*'):
        if not path.is_symlink() and path.is_file():
            replacement = original_wine_files.get(digest(path))
            if replacement:
                path.unlink()
                os.link(replacement, path)


def deduplicate(files):
    # Share identical bytes in the archive, without replacing files by external symlinks.
    by_size = {}
    for path in files.rglob('*'):
        if path.is_file() and not path.is_symlink():
            by_size.setdefault(path.stat().st_size, []).append(path)
    for paths in by_size.values():
        if len(paths) < 2:
            continue
        by_hash = {}
        for path in paths:
            value = (digest(path), stat.S_IMODE(path.stat().st_mode))
            if value in by_hash and not os.path.samefile(path, by_hash[value]):
                path.unlink()
                os.link(by_hash[value], path)
            else:
                by_hash[value] = path


def normalize_modes(root):
    root.chmod(0o755)
    for path in root.rglob('*'):
        if not path.is_symlink():
            mode = 0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644
            path.chmod(mode)


def render_tray_icons(application, target, spec):
    """Render WeCom's own small-size symbol at panel resolution during packaging."""
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf

    icon = spec['tray_icon']
    require(icon['version'] == spec['wecom_version'], 'Tray frame belongs to a different WeCom version')
    frame = icon['frame']
    require(re.fullmatch(r'[1-9][0-9]*x[1-9][0-9]*-[0-9a-f]{8}', frame), 'Invalid tray frame identifier')
    symbol = application / spec['wecom_version'] / icon['symbol']
    verify_hash(symbol, icon['symbol_sha256'])
    target.mkdir()
    for size in (16, 20, 24, 28, 32, 48, 64):
        image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(symbol), size, size, True)
        rgba = image.get_pixels()
        require(image.get_has_alpha() and len(rgba) == size * size * 4, f'Invalid tray icon: {symbol}')
        argb = bytearray(len(rgba))
        for channel in range(4):
            argb[(channel + 1) % 4::4] = rgba[channel::4]
        (target / f'{frame}-{size}.argb').write_bytes(argb)


def write_template_metadata(spec, files, template, application):
    # Wine, application and font digests include the installed file modes.
    render_tray_icons(application, template / 'wecom-compat/tray', spec)
    normalize_modes(files)
    (template / '.wecom-application').write_text(spec['package_version'] + '\n')
    # The launcher updates exactly these two directories together.
    configs = template / 'wecom-compat/configs'
    mail = template / 'drive_c/users/wecom/AppData/Roaming/Tencent/WeMail/WeMailBak/Base'
    content = digest_runtime(application) + ' ' + digest_runtime(mail) + '\n'
    (configs / 'application.sha256').write_text(content)
    (template / '.wecom-application.sha256').write_text(spec['package_version'] + ' ' + content)
    (configs / 'fonts.sha256').write_text(digest_runtime(template / 'drive_c/windows/Fonts') + '\n')


def write_metadata(args, repo, spec, files, template, application, icon_source, wine_patch):
    write_template_metadata(spec, files, template, application)
    packaged = {name: digest(files / relative) for name, relative in spec['wine_components'].items()}
    runtime_sha256 = digest_runtime(files / 'wine')
    print('Wine PE runtime sections preserved; identical files deduplicated', flush=True)
    for name in LAUNCHER_FILES:
        overlay(repo / 'runtime' / name, files / name)
        (files / name).chmod(0o755)
    (files / 'application-version').write_text(spec['wecom_version'] + ' ' + spec['package_version'] + '\n')
    (files / 'wine-version').write_text(spec['wine_version'] + '\n')
    (files / 'wine-runtime-id').write_text(runtime_sha256 + '\n')
    doc = args.stage / 'usr/share/doc/com.qq.wecom.spark'
    doc.mkdir(parents=True)
    bundle = spec['source_bundle']
    lock = repo / 'patches/wine/private.sha256'
    verify_hash(lock, spec['wine_build']['private_sources_sha256'])
    verify_hash(lock.with_name('xkbregistry-dtd.patch'), spec['wine_build']['xkbregistry_patch_sha256'])
    for line in lock.read_text().splitlines():
        sha256, name = line.split()
        verify_hash(args.private_source / name, sha256)
        overlay(args.private_source / name, doc / 'private' / name)
    overlay(args.wine_source, doc / bundle['filename'])
    overlay(args.xlib_source, doc / 'libX11-wecom-source.tar.zst')
    (doc / 'README.md').write_text('Wine 源码、架构与构建入口见 [Wine 补丁说明](adapter/patches/wine/README.md)。\n')
    (doc / 'build.sh').symlink_to('adapter/patches/wine/build.sh')
    overlay(repo / 'patches/wine/Dockerfile', doc / 'Dockerfile')
    changelog = (repo / 'CHANGELOG.md').read_text().replace('](docs/', '](adapter/docs/')
    (doc / 'CHANGELOG.md').write_text(changelog)
    for name in ('design-notes.md', 'window-management-refactor.md', 'issue-review.md', 'wine-validation.md'):
        (doc / name).write_text((repo / 'docs' / name).read_text().replace('](../', '](adapter/'))
    (doc / bundle['patch_filename']).write_bytes(wine_patch)
    overlay(repo / 'packaging/release.json', doc / 'release.json')
    launcher_sha256 = digest_launcher(files)
    validation = packaged_validation(spec, packaged, runtime_sha256, launcher_sha256)
    (doc / 'validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2) + '\n')
    overlay(repo / 'tests/gdiplus-render-check.cpp', doc / 'tests/gdiplus-render-check.cpp')
    (doc / 'packaged-runtime.json').write_text(json.dumps({
        'artifacts_sha256': packaged, 'wine_pe_debug_removed': True,
        'patched_tree': bundle['patched_tree'],
        'wine_runtime_sha256': runtime_sha256, 'launcher_sha256': launcher_sha256,
        'wemail_application_sha256': {relative: digest(application / spec['wecom_version'] / 'wemail' / relative)
                                      for relative in ('WeMail.exe', 'platforms/qwindows.dll')},
        'non_debug_pe_sections_byte_identical': True, 'vendor_files_stripped': False,
        'archive_identical_file_hardlinks': True,
    }, indent=2) + '\n')
    overlay(repo / 'THIRD-PARTY.md', doc / 'copyright')
    overlay(repo / 'licenses/Wine-COPYING.LIB', doc / 'Wine-COPYING.LIB')
    overlay(repo / 'licenses/libX11-COPYING', doc / 'libX11-COPYING')
    (doc / 'README.zh-CN.md').write_text('安装、升级和已知问题见[项目说明](adapter/README.md)。\n')
    adapter = doc / 'adapter'
    for directory in ('runtime', 'helpers', 'patches', 'packaging', 'tests', 'docs', 'licenses'):
        shutil.copytree(repo / directory, adapter / directory, symlinks=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', bundle['patch_filename']))
    overlay(doc / bundle['patch_filename'], adapter / 'patches/wine' / bundle['patch_filename'])
    for name in ('packaged-runtime.json', 'validation.json'):
        overlay(doc / name, adapter / 'packaging' / name)
    for name in ('README.md', 'UBUNTU.md', 'THIRD-PARTY.md', 'CHANGELOG.md', 'AGENTS.md'):
        overlay(repo / name, adapter / name)
    overlay(repo / 'runtime/com.qq.wecom.spark.desktop',
            args.stage / 'usr/share/applications/com.qq.wecom.spark.desktop')
    overlay(icon_source, args.stage / 'usr/share/icons/hicolor/scalable/apps/com.qq.wecom.spark.svg')


def write_control(stage, files, spec):
    inodes = {}
    for path in stage.rglob('*'):
        if path.is_file() and not path.is_symlink():
            info = path.stat()
            inodes[(info.st_dev, info.st_ino)] = (info.st_size + 1023) // 1024
    installed = sum(inodes.values())
    # Use the shipped ELF symbol requirements, not the build host's libc package version.
    glibc_versions = set()
    for path in files.rglob('*'):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open('rb') as stream:
            if stream.read(4) != b'\x7fELF':
                continue
        versions = subprocess.check_output(['readelf', '--version-info', '--wide', str(path)], text=True)
        glibc_versions.update(tuple(map(int, version.split('.')))
                              for version in re.findall(r'GLIBC_(\d[\d.]*)', versions))
    glibc_minimum = '.'.join(map(str, max(glibc_versions)))
    control = stage / 'DEBIAN/control'
    control.parent.mkdir()
    control.write_text(f'''Package: com.qq.wecom.spark
Version: {spec['package_version']}
Architecture: amd64
Maintainer: pujx233 <pujx0415@qq.com>
Section: non-free/net
Priority: optional
Installed-Size: {installed}
Depends: bash, coreutils, util-linux, python3 (>= 3.8), xdg-utils, file, libglib2.0-bin, xdg-desktop-portal,
 xdg-desktop-portal-gtk | xdg-desktop-portal-gnome | xdg-desktop-portal-kde | xdg-desktop-portal-lxqt,
 libc6 (>= {glibc_minimum}), libgcc-s1 (>= 3.0), libx11-6,
 libxext6, libfreetype6, libfontconfig1, libdbus-1-3, libxrandr2, libxrender1,
 libxcursor1, libxi6, libxfixes3, libxcomposite1, libxinerama1,
 libgnutls30t64 | libgnutls30, ca-certificates,
 libpulse0 (>= 0.99.1) | libasound2t64 (>= 1.0.16) | libasound2 (>= 1.0.16)
Recommends: xwayland, python3-gi, fonts-noto-cjk, libgl1, libegl1, libvulkan1,
 libudev1 (>= 183), libusb-1.0-0 (>= 2:1.0.21), libv4l-0, libcups2t64 | libcups2,
 libkrb5-3 (>= 1.8+dfsg), libgssapi-krb5-2 (>= 1.17),
 libglib2.0-0t64 (>= 2.80) | libglib2.0-0 (>= 2.64),
 libgstreamer1.0-0 (>= 1.14), libgstreamer-plugins-base1.0-0 (>= 1.16),
 gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-libav,
 gir1.2-gstreamer-1.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-pipewire
Suggests: libsane1, libgphoto2-6, libgphoto2-port12, libpcsclite1,
 ocl-icd-libopencl1 | libopencl1,
 libnetapi1, libodbc2 | libodbc1, libsdl2-2.0-0
Homepage: https://github.com/pujx233/wecom-linux
Description: 企业微信
 企业微信 {spec['wecom_version']}，非官方 Linux 适配版，内置独立的 Wine {spec['wine_version']} 运行环境。
 支持 X11 和 Wayland（通过 XWayland），无需另装 Wine。
 可使用系统中文输入法、文件选择器和文件管理器，在企业微信和其他应用之间复制图片和文件。
 首次启动时为当前用户创建独立的数据目录，升级时保留原有账号和聊天记录。
''')
    subprocess.run(['desktop-file-validate', str(stage / 'usr/share/applications/com.qq.wecom.spark.desktop')],
                   check=True)
    # The archive installs as root; every user must be able to copy the prelogin template.
    normalize_modes(stage)


def finish_package(args):
    if args.stage_only:
        print(json.dumps({'stage': str(args.stage), 'prepared': True}), flush=True)
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['dpkg-deb', '--root-owner-group', '-Zzstd', '-z6', '--threads-max=4',
                    '--build', str(args.stage), str(args.output)], check=True)
    print(json.dumps({'package': args.output.name, 'sha256': digest(args.output),
                      'bytes': args.output.stat().st_size}, ensure_ascii=False), flush=True)


def main():
    args = parse_args()
    repo = Path(__file__).resolve().parents[1]
    spec = json.loads((repo / 'packaging/release.json').read_text())
    wine_patch = verify_inputs(args, spec, repo / 'patches/wine' / spec['source_bundle']['patch_filename'])
    components = prefix_components(spec['wine_components'])

    files = args.stage / 'opt/apps/com.qq.wecom.spark/files'
    template = files / 'template'
    with tempfile.TemporaryDirectory(prefix='wecom-prelogin-', dir=args.stage.parent) as extracted:
        template_source, icon_source, base_files = load_base(args, spec, Path(extracted))
        files.mkdir(parents=True)
        shutil.copytree(template_source, template, symlinks=True)
        shutil.copytree(args.runtime, files / 'wine', symlinks=True)
        if args.baseline:
            users = [path.name for path in (template / 'drive_c/users').iterdir()
                     if path.name != 'Public' and path.is_dir() and not path.is_symlink()]
            require(len(users) == 1, f'Expected one template profile in {args.baseline}: {users}')
            subprocess.run([sys.executable, str(repo / 'runtime/relocate-prefix.py'), str(template), 'wecom',
                            '--from-profile', users[0]], check=True)

        application = install_application(args, repo, spec, template)
        prepare_template(args, repo, spec, files, template, application)
        for target, source in components.items():
            overlay(files / source, template / target)
        strip_runtime(files, template, base_files)
        deduplicate(files)
        (files / 'wine-prefix-files.json').write_text(json.dumps(components, indent=2) + '\n')
        write_metadata(args, repo, spec, files, template, application, icon_source, wine_patch)

    write_control(args.stage, files, spec)
    finish_package(args)


if __name__ == '__main__':
    main()
