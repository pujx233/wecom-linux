#!/usr/bin/env python3
"""Stage one complete WoW64 build with app-private libraries."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from package import digest, digest_runtime, require, source_tree


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', required=True, type=Path)
    parser.add_argument('--xlib', required=True, type=Path)
    parser.add_argument('--registry', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    spec = json.loads(Path(__file__).with_name('release.json').read_text())
    source = args.build.resolve().parent / 'source'
    output = args.output.absolute()
    require(not output.exists(), 'Use a new output directory')
    output.parent.mkdir(parents=True, exist_ok=True)
    bundle = spec['source_bundle']
    root = Path(__file__).resolve().parents[1] / 'patches/wine'
    require((root / 'base-revision').read_text().strip() == bundle['upstream_commit'], 'Wrong Wine revision')
    require(digest(root / bundle['patch_filename']) == bundle['patch_sha256'], 'Wrong Wine patch')
    with tempfile.TemporaryDirectory(prefix='wine-install-', dir=output.parent) as temp:
        directory = Path(temp)
        tree = source_tree(source, directory)
        require(tree == bundle['patched_tree'], f'Unexpected Wine source tree: {tree}')
        jobs = os.environ.get('WECOM_BUILD_JOBS', '4')
        subprocess.run(['make', '-j', jobs, 'install', f'DESTDIR={directory}'], cwd=args.build, check=True)
        wine = directory / 'opt/apps' / spec['package'] / 'files/wine'
        shutil.copy2(args.xlib, wine / 'lib/libX11.so.6')
        shutil.copy2(args.registry, wine / 'lib/libxkbregistry.so.0')
        for path in spec['wine_components'].values():
            if not (wine / Path(path).relative_to('wine')).is_file():
                raise FileNotFoundError(path)
        provenance = {
            'wine_version': spec['wine_version'], 'upstream_commit': bundle['upstream_commit'],
            'patched_tree': tree, 'patch_sha256': bundle['patch_sha256'], 'build': spec['wine_build'],
            'xlib_sha256': digest(args.xlib), 'xkbregistry_sha256': digest(args.registry),
        }
        (wine / 'wecom-build.json').write_text(json.dumps(provenance, indent=2) + '\n')
        wine.rename(output)
    print(json.dumps({'runtime': str(output), 'tree': tree, 'wine_runtime_sha256': digest_runtime(output)}, indent=2))


if __name__ == '__main__':
    main()

