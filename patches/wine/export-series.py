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
    parser.add_argument('--source', type=Path, required=True, help='Git repository containing the base revision')
    parser.add_argument('--work-dir', type=Path, required=True, help='Fixed build directory for the private index')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-source', action='store_true', help='Require the working source to match the series')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    base = (root / 'base-revision').read_text().strip()
    patches = (root / 'series.txt').read_text().splitlines()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='patch-index-', dir=args.work_dir) as temporary:
        env = os.environ | {'GIT_INDEX_FILE': str(Path(temporary).resolve() / 'index')}

        def git(*command):
            return subprocess.check_output(['git', *command], cwd=args.source, env=env)

        git('read-tree', base)
        for name in patches:
            git('apply', '--cached', str(root / 'series' / name))
        tree = git('write-tree').decode().strip()
        patch = git('diff', '--no-ext-diff', '--no-textconv', '--cached', '--binary', '--abbrev=12', base)
        if args.verify_source:
            current = git('diff', '--no-ext-diff', '--no-textconv', '--binary', '--abbrev=12', base)
            if current != patch:
                raise ValueError('The source tree differs from the patch series')
    args.output.write_bytes(patch)
    print(json.dumps({'patches': len(patches), 'tree': tree, 'output': str(args.output),
                      'sha256': hashlib.sha256(patch).hexdigest(), 'source_verified': args.verify_source}))


if __name__ == '__main__':
    main()
