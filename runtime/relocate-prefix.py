#!/usr/bin/env python3
"""Relocate the account-free template and restore missing files in an idle prefix."""
import argparse
import os
from pathlib import Path
import re
import shutil
import tempfile


def relocate(prefix, username, source_name='wecom', restore_to=None):
    for name in (source_name, username):
        if not name or name in ('.', '..') or any(character in name for character in '/\\\n\r"'):
            raise ValueError('Invalid profile name')
    profile = prefix / 'drive_c/users' / source_name
    escaped = re.escape(source_name)
    profile_path = re.compile(r'(C:\\\\users\\\\)' + escaped + r'(?=\\\\|["\]]|$)', re.IGNORECASE | re.MULTILINE)
    profile_fields = re.compile(r'^("(?:USERNAME|RegisteredOwner)"=")' + escaped + r'"$', re.MULTILINE)

    def write_registry(source, dest):
        text = profile_path.sub(lambda match: match[1] + username, source.read_text())
        if source.name == 'user.reg':
            # A restart before configuration must not mistake the template DPI for a user preference.
            sections = re.split(r'(?=^\[)', text, flags=re.MULTILINE)
            for index, section in enumerate(sections):
                if section.lower().startswith((r'[control panel\\desktop]', r'[software\\wine\\fonts]')):
                    sections[index] = re.sub(r'(?im)^"LogPixels"=dword:[0-9a-f]+$\n?', '', section)
            text = ''.join(sections)
        dest.write_text(profile_fields.sub(lambda match: match[1] + username + '"', text))

    # Publish system.reg last. An interrupted recovery can resume on the next launch.
    registries = ('user.reg', 'userdef.reg', 'system.reg')
    if restore_to is None:
        if username != source_name:
            profile.rename(profile.with_name(username))
        for name in registries:
            path = prefix / name
            temporary = path.with_suffix('.new')
            write_registry(path, temporary)
            os.replace(temporary, path)
        return

    metadata = ('wecom-compat', '.wecom-application', '.wecom-application.sha256', '.wecom-display-fonts.json')

    def restore_missing(source, target, temporary):
        for entry in source.iterdir():
            if source == prefix and entry.name in registries + metadata:
                continue
            path = target / (username if entry == profile else entry.name)
            if path.is_symlink():
                continue
            if not entry.is_symlink() and entry.is_dir():
                path.mkdir(mode=entry.stat().st_mode & 0o777, exist_ok=True)
                restore_missing(entry, path, temporary)
            elif not path.exists():
                # Copy only missing files. Never hard-link writable user data to the installed package.
                shutil.copy2(entry, temporary, follow_symlinks=False)
                os.link(temporary, path, follow_symlinks=False)
                temporary.unlink()

    with tempfile.TemporaryDirectory(dir=restore_to, prefix='setup.') as staging:
        temporary = Path(staging) / 'item'
        restore_missing(prefix, restore_to, temporary)
        if not (restore_to / 'user.reg').exists():
            (restore_to / '.wecom-display-fonts.json').unlink(missing_ok=True)
        for name in registries:
            path = restore_to / name
            if not path.exists():
                write_registry(prefix / name, temporary)
                os.link(temporary, path)
                temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('username')
    parser.add_argument('--from-profile', default='wecom', help='Profile name in the input template')
    parser.add_argument('--restore-to', type=Path, help='Restore missing files from a read-only template')
    args = parser.parse_args()
    relocate(args.prefix, args.username, args.from_profile, args.restore_to)


if __name__ == '__main__':
    main()
