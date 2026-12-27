#!/usr/bin/env python3
"""Replay the ordered patches in a private Git index and export their cumulative diff."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--source', type=Path, help='Git repository containing the base revision')
    inputs.add_argument('--archive', type=Path, help='Upstream source archive with one top-level directory')
    parser.add_argument('--work-dir', type=Path, required=True, help='Fixed build directory for the private index')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--output', type=Path, help='Write the cumulative patch')
    action.add_argument('--check', type=Path, help='Replay an existing cumulative patch against the same base')
    parser.add_argument('--verify-source', action='store_true', help='Require the working source to match the series')
    args = parser.parse_args()
    if args.verify_source and not args.source:
        parser.error('--verify-source requires a patched Git worktree (--source)')
    root = Path(__file__).resolve().parent
    base = (root / 'base-revision').read_text().strip()
    patches = (root / 'series.txt').read_text().splitlines()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='patch-index-', dir=args.work_dir) as temporary:
        work = Path(temporary).resolve()
        source = args.source or work / 'source'
        env = dict(os.environ, GIT_INDEX_FILE=str(work / 'index'), GIT_DEFAULT_HASH='sha1')

        def git(*command):
            return subprocess.check_output(['git', *command], cwd=source, env=env)

        if args.archive:
            source.mkdir()
            subprocess.run(['tar', '-xf', args.archive, '--strip-components=1', '-C', source], check=True)
            git('init', '-q')
            git('-c', 'core.autocrlf=false', 'add', '--force', '--all', '--', '.')
            base = git('write-tree').decode().strip()
        else:
            git('read-tree', base)
        for name in patches:
            git('apply', '--cached', str(root / 'series' / name))
        tree = git('write-tree').decode().strip()
        if args.verify_source:
            git('diff', '--no-ext-diff', '--no-textconv', '--quiet')
        result = {'patches': len(patches), 'tree': tree, 'source_verified': args.verify_source}
        if args.check:
            git('read-tree', base)
            git('apply', '--cached', str(args.check.resolve()))
            if git('write-tree').decode().strip() != tree:
                raise ValueError('Wine series and cumulative patch produce different source trees')
        else:
            patch = git('diff', '--no-ext-diff', '--no-textconv', '--cached', '--binary', '--abbrev=12',
                        '--src-prefix=a/', '--dst-prefix=b/', '-U3', base)
            args.output.write_bytes(patch)
            result.update(output=str(args.output), sha256=hashlib.sha256(patch).hexdigest())
    print(json.dumps(result))


if __name__ == '__main__':
    main()
