#!/usr/bin/env python3
"""Check WineBth prefix cleanup with synthetic adapters and stopped or active prefixes."""
import argparse
import os
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import patch


def fixture(registry):
    separator = registry.SEPARATOR
    winebth = separator.join((b'System', b'ControlSet001', b'Enum', b'WINEBTH'))
    remote = separator.join((winebth, b'DEVICE'))
    radio = separator.join((winebth, b'RADIO'))

    def section(parts, *values):
        return b'[' + separator.join(parts) + b'] 0\n' + b'\n'.join(values) + b'\n\n'

    active = b'010203040506'
    other = b'112233445566'

    def adapter(name, address, prefix):
        value = int(address, 16).to_bytes(8, 'little')
        hex_value = b','.join(b'%02x' % byte for byte in value)
        return (section((radio, name), b'"ParentIdPrefix"="' + prefix + b'"')
                + section((radio, name, registry.ADDRESS_PROPERTY.upper()), b'@=hex(ffff0009):' + hex_value))

    known = b'102030405060'
    paired = b'122334455667'
    stale = b'aabbccddeeff'
    parent = b'1&abcd&0'
    other_parent = b'1&abcd&1'
    instance = parent + b'&HCI0&' + stale
    obsolete = (section((remote, instance), b'"Capabilities"=dword:00000000')
                + section((remote, instance, b'Properties', b'0123'), b'@=hex(ffff0009):01'))
    contents = (
        b'WINE REGISTRY Version 2\n\n'
        + section((b'System', b'Select'), b'"Current"=dword:00000001')
        + obsolete
        + section((remote, parent + b'&HCI0&' + known), b'"ClassGUID"="<keep>"')
        + section((remote, parent + b'&HCI0&' + paired), b'"ClassGUID"="<paired>"')
        + section((remote, parent + b'&HCI0&unrecognized'), b'"DeviceDesc"="<keep>"')
        + section((remote, other_parent + b'&HCI0&' + stale), b'"DeviceDesc"="<other adapter>"')
        + section((remote.replace(b'ControlSet001', b'ControlSet002'), instance), b'"DeviceDesc"="<inactive set>"')
        + adapter(b'parent-radio-naming', active, parent)
        + adapter(b'other-radio', other, other_parent)
        + section((winebth, b'GATTSVC', b'matching'), b'"DeviceDesc"="<keep>"')
        + section((b'Software', b'Tencent', b'WXWork'), b'"DeviceDesc"="<application state>"')
    )
    return contents, contents.replace(obsolete, b''), {active: {known, paired}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scripts', type=Path, default=Path(__file__).resolve().parents[1] / 'runtime/compat')
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    import winebth_registry as registry

    prepare = runpy.run_path(str(args.scripts / 'prepare-startup.py'))['prepare']
    original, clean, inventory = fixture(registry)
    assert registry.prune_registry(original, inventory) == (clean, 1)
    assert registry.prune_registry(original, {}) == (original, 0)
    assert registry.prune_registry(original, {b'000000000001': set()}) == (original, 0)
    assert registry.prune_registry(clean, inventory) == (clean, 0)

    with tempfile.TemporaryDirectory(prefix='wecom-bth-registry-test-') as directory:
        root = Path(directory)
        prefix = root / 'prefix'
        prefix.mkdir()
        proc = root / 'proc'
        proc.mkdir()
        path = prefix / 'system.reg'
        path.write_bytes(original)
        path.chmod(0o640)
        account = prefix / 'user.reg'
        account.write_bytes(b'keep account settings\n')
        with patch.object(registry, 'bluez_devices', return_value=inventory):
            running = proc / '12345'
            running.mkdir()
            (running / 'comm').write_text('wineserver\n')
            (running / 'exe').symlink_to(root / 'wineserver')
            (running / 'environ').write_bytes(os.fsencode(f'WINEPREFIX={prefix}') + b'\0')
            prepare(prefix, proc, prune_bluetooth=True)
            assert path.read_bytes() == original
            (running / 'environ').unlink()
            assert registry.prune_winebth(prefix, lambda: False) == 0
            assert path.read_bytes() == original and not list(prefix.glob('.system.reg-*'))

            def registry_changed():
                path.write_bytes(original + b'# concurrent update\n')
                return True

            assert registry.prune_winebth(prefix, registry_changed) == 0
            assert path.read_bytes().endswith(b'# concurrent update\n')
            path.write_bytes(original)

            (running / 'comm').unlink()
            (running / 'exe').unlink()
            running.rmdir()
            prepare(prefix, proc, prune_bluetooth=True)
            assert path.read_bytes() == clean and path.stat().st_mode & 0o777 == 0o640
            assert account.read_bytes() == b'keep account settings\n'
            original_stat = path.stat()
            prepare(prefix, proc, prune_bluetooth=True)
            assert path.stat().st_ino == original_stat.st_ino
            assert not list(prefix.glob('.system.reg-*'))

            link = root / 'system.reg'
            link.write_bytes(original)
            path.unlink()
            path.symlink_to(link)
            prepare(prefix, proc, prune_bluetooth=True)
            assert path.is_symlink() and link.read_bytes() == original
    print('PASS: stale WineBth records, present devices, inactive control sets, live prefix, atomic writes, symlinks')


if __name__ == '__main__':
    main()
