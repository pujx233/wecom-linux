#!/usr/bin/env python3
"""Repair stale startup state before starting an idle WeCom prefix."""
import argparse
from datetime import datetime, timezone
import fcntl
from pathlib import Path
import stat
import tempfile

from prefix_processes import State, prefix_state

LOCK_NAME = 'WXWORK-TBS-HELPER-LOCK'


def invalid_lock(path):
    """Only the observed 12-byte Boost lock with an unfinished header qualifies."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != 12:
            return False
        with path.open('rb') as stream:
            return int.from_bytes(stream.read(4), 'little') in (0, 1)
    except FileNotFoundError:
        return False


def prepare(prefix, proc_root=Path('/proc'), prune_bluetooth=False, require_idle=False):
    prefix = prefix.resolve(strict=True)
    shared = prefix / 'drive_c/ProgramData/boost_interprocess'
    candidates = []
    if shared.is_dir() and not shared.is_symlink():
        candidates = [directory / LOCK_NAME for directory in shared.iterdir()
                      if directory.is_dir() and not directory.is_symlink()
                      and invalid_lock(directory / LOCK_NAME)]
    if not candidates and not prune_bluetooth:
        return []

    compat = prefix / 'wecom-compat'
    compat.mkdir(exist_ok=True)
    with (compat / '.startup-prepare.lock').open('a') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        if prefix_state(prefix, proc_root) != State.IDLE:
            if require_idle:
                raise SystemExit('Wine prefix is active or could not be inspected.')
            print('Startup cache: prefix is active; leaving IPC files unchanged.')
            return []
        moved = []
        for path in candidates:
            if not invalid_lock(path):
                continue
            backup_root = prefix / 'setup-backups'
            backup_root.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-')
            backup = Path(tempfile.mkdtemp(prefix='startup-lock-' + stamp,
                                          dir=backup_root))
            destination = backup / LOCK_NAME
            path.rename(destination)
            moved.append(destination)
            print('Startup cache: backed up unfinished Boost lock to '
                  + str(destination.relative_to(prefix)))
        if prune_bluetooth:
            from winebth_registry import prune_winebth
            try:
                count = prune_winebth(prefix, lambda: prefix_state(prefix, proc_root) == State.IDLE)
            except OSError as error:
                print(f'WineBth registry: skipped cleanup ({error}).')
            else:
                if count:
                    print(f'WineBth registry: removed {count} stale remote-device records.')
        return moved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', required=True, type=Path)
    parser.add_argument('--prune-winebth', action='store_true')
    parser.add_argument('--require-idle', action='store_true')
    args = parser.parse_args()
    try:
        prepare(args.prefix, prune_bluetooth=args.prune_winebth, require_idle=args.require_idle)
    except OSError as error:
        if args.require_idle:
            raise
        # Keep ordinary launch usable; never guess whether a live lock is stale.
        print('Startup cache: skipped repair (' + str(error) + ').')


if __name__ == '__main__':
    main()
