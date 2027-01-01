#!/usr/bin/env python3
"""Repair stale startup state before starting an idle WeCom prefix."""
import argparse
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import stat
import tempfile
import time

from prefix_processes import State, prefix_state

LOCK_NAME = 'WXWORK-TBS-HELPER-LOCK'
DUMP_DIRS = (
    ('Roaming', 'Tencent', 'WXWork', 'Log', 'caton_dump3'),
    ('Roaming', 'Tencent', 'WXWork', 'Log', 'crash_dump'),
    ('Roaming', 'Tencent', 'WXWork', 'Log', 'CrashDumps'),
    ('Roaming', 'WXDrive', 'crashDumps'),
    ('Local', 'wxworkweb', 'User Data', 'Crashpad'),
    ('Local', 'CrashDumps'),
)
DUMP_SUFFIXES = ('.dmp', '.mdmp')


def non_negative_int(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError('must be a non-negative integer')
    return number


def prune_dumps(prefix, keep=10, max_days=7, max_bytes=50 * 1024 * 1024, now=None):
    """Remove old .dmp/.mdmp files inside whitelisted AppData dump directories only."""
    prefix = Path(prefix).resolve(strict=True)
    users_dir = prefix / 'drive_c/users'
    if users_dir.is_symlink() or not users_dir.is_dir():
        return 0, 0, 0
    if now is None:
        now = time.time()
    max_age = max_days * 86400
    removed = 0
    freed = 0
    kept = 0
    for user_dir in sorted(users_dir.iterdir()):
        if user_dir.is_symlink() or not user_dir.is_dir():
            continue
        appdata = user_dir / 'AppData'
        if appdata.is_symlink() or not appdata.is_dir():
            continue
        appdata_real = appdata.resolve(strict=True)
        entries = []
        for parts in DUMP_DIRS:
            target = appdata
            valid = True
            for part in parts:
                target = target / part
                if target.is_symlink() or not target.is_dir():
                    valid = False
                    break
            if not valid:
                continue
            target_real = target.resolve(strict=True)
            if appdata_real not in target_real.parents:
                continue
            for root, dirs, files in os.walk(target_real, followlinks=False):
                dirs[:] = [name for name in dirs if not (Path(root) / name).is_symlink()]
                for name in files:
                    if not name.lower().endswith(DUMP_SUFFIXES):
                        continue
                    path = Path(root) / name
                    try:
                        info = path.lstat()
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    if target_real not in path.resolve().parents:
                        continue
                    entries.append((info.st_mtime_ns, info.st_size, path))
        entries.sort(key=lambda item: item[0], reverse=True)
        user_kept = 0
        user_kept_bytes = 0
        for mtime_ns, size, path in entries:
            age = max(0.0, now - (mtime_ns / 1_000_000_000))
            within_count = user_kept < keep
            within_age = max_days == 0 or age <= max_age
            within_size = max_bytes == 0 or (user_kept_bytes + size) <= max_bytes
            if within_count and within_age and within_size:
                user_kept += 1
                user_kept_bytes += size
                kept += 1
                continue
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            removed += 1
            freed += size
    return removed, freed, kept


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


def prepare(prefix, proc_root=Path('/proc'), prune_devices=False, require_idle=False,
            prune_dumps_enabled=False, dump_keep=10, dump_max_days=7, dump_max_mb=50):
    prefix = prefix.resolve(strict=True)
    shared = prefix / 'drive_c/ProgramData/boost_interprocess'
    candidates = []
    if shared.is_dir() and not shared.is_symlink():
        candidates = [directory / LOCK_NAME for directory in shared.iterdir()
                      if directory.is_dir() and not directory.is_symlink()
                      and invalid_lock(directory / LOCK_NAME)]
    if not candidates and not prune_devices and not prune_dumps_enabled:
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
        if prune_devices:
            from device_registry import prune_device_registry
            try:
                count = prune_device_registry(prefix, lambda: prefix_state(prefix, proc_root) == State.IDLE)
            except OSError as error:
                print(f'Device registry: skipped cleanup ({error}).')
            else:
                if count:
                    print(f'Device registry: removed {count} obsolete records.')
        if prune_dumps_enabled:
            try:
                removed, freed, _kept = prune_dumps(
                    prefix,
                    keep=dump_keep,
                    max_days=dump_max_days,
                    max_bytes=dump_max_mb * 1024 * 1024,
                )
            except OSError as error:
                print(f'Dump cleanup: skipped ({error}).')
            else:
                if removed:
                    print(f'Dump cleanup: removed {removed} old dump file(s) ({freed} bytes).')
        return moved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', required=True, type=Path)
    parser.add_argument('--prune-devices', action='store_true')
    parser.add_argument('--prune-dumps', action='store_true')
    parser.add_argument('--dump-keep', type=non_negative_int, default=10)
    parser.add_argument('--dump-max-days', type=non_negative_int, default=7)
    parser.add_argument('--dump-max-mb', type=non_negative_int, default=50)
    parser.add_argument('--require-idle', action='store_true')
    args = parser.parse_args()
    try:
        prepare(
            args.prefix,
            prune_devices=args.prune_devices,
            require_idle=args.require_idle,
            prune_dumps_enabled=args.prune_dumps,
            dump_keep=args.dump_keep,
            dump_max_days=args.dump_max_days,
            dump_max_mb=args.dump_max_mb,
        )
    except OSError as error:
        if args.require_idle:
            raise
        # Keep ordinary launch usable; never guess whether a live lock is stale.
        print('Startup cache: skipped repair (' + str(error) + ').')


if __name__ == '__main__':
    main()
