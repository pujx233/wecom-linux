#!/usr/bin/env python3
"""Relocate the account-free template and restore missing files in an idle prefix."""
import argparse
import os
from pathlib import Path
import re


def relocate(prefix, username, source_name='wecom'):
    for name in (source_name, username):
        if not name or name in ('.', '..') or any(character in name for character in '/\\\n\r"'):
            raise ValueError('Invalid profile name')
    profile = prefix / 'drive_c/users' / source_name
    if username != source_name:
        profile.rename(profile.with_name(username))
    escaped = re.escape(source_name)
    profile_path = re.compile(r'(C:\\\\users\\\\)' + escaped + r'(?=\\\\|["\]]|$)', re.IGNORECASE | re.MULTILINE)
    profile_fields = re.compile(r'^("(?:USERNAME|RegisteredOwner)"=")' + escaped + r'"$', re.MULTILINE)
    for name in ('user.reg', 'userdef.reg', 'system.reg'):
        path = prefix / name
        text = profile_path.sub(lambda match: match[1] + username, path.read_text())
        text = profile_fields.sub(lambda match: match[1] + username + '"', text)
        temporary = path.with_suffix('.new')
        temporary.write_text(text)
        os.replace(temporary, path)


def restore_missing(source, target, skip=()):
    for entry in source.iterdir():
        if entry.name in skip:
            continue
        path = target / entry.name
        if entry.is_dir() and not entry.is_symlink():
            if path.is_symlink():
                continue
            path.mkdir(mode=entry.stat().st_mode & 0o777, exist_ok=True)
            restore_missing(entry, path)
        else:
            try:
                # Link the complete staged file without overwriting an existing file or following a symlink.
                os.link(entry, path, follow_symlinks=False)
            except FileExistsError:
                continue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('username')
    parser.add_argument('--from-profile', default='wecom', help='Profile name in the input template')
    parser.add_argument('--restore-to', type=Path, help='Restore an existing prefix from the relocated staging tree')
    args = parser.parse_args()
    relocate(args.prefix, args.username, args.from_profile)
    if args.restore_to:
        if not (args.restore_to / 'user.reg').exists():
            # The template restores LogPixels, not the previous user's manual choice.
            (args.restore_to / '.wecom-display-fonts.json').unlink(missing_ok=True)
        restore_missing(args.prefix, args.restore_to,
                        ('system.reg', '.wecom-application', '.wecom-application.sha256', '.wecom-display-fonts.json'))
        # The launcher treats system.reg as the completion marker.
        os.link(args.prefix / 'system.reg', args.restore_to / 'system.reg')


if __name__ == '__main__':
    main()
