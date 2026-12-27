#!/usr/bin/env python3
"""Check offline PnP and WineBth cleanup with stopped and active prefixes."""
import argparse
import os
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import patch


def fixture(parent=b'1&abcd&0'):
    separator = rb'\\'
    # DEVPKEY_BluetoothRadio_Address in Wine's dlls/winebth.sys/winebth_priv.h.
    address_property = rb'Properties\\{A92F26CA-EDA7-4B1D-9DB2-27B68AA5A2EB}\\0001'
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
                + section((radio, name, address_property), b'@=hex(ffff0009):' + hex_value))

    known = b'102030405060'
    paired = b'122334455667'
    stale = b'aabbccddeeff'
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


def siblings_fixture():
    key = (rb'System\\ControlSet001\\Enum\\HID\\VID_0123\\1&feed&0'
           rb'\\Properties\\{4340A6C5-93FA-4706-972C-7B648008A5A7}\\000A')
    cache = b'[' + key + b'] 123\n#time=abc\n@=hex(ffff2012):41,00,00,00,\\\n  00,00\n\n'
    keep = (cache.replace(b'ControlSet001', b'ControlSet002')
            + cache.replace(b'000A]', b'0009]')
            + cache.replace(b'4340A6C5', b'5340A6C5')
            + cache.replace(b'ffff2012', b'ffff0009')
            + cache.replace(b'41,00', b'4,00')
            + cache.replace(b'@=', b'"Vendor"="preserve"\n@=')
            + cache.replace(b'\n\n', b'\n"Vendor"=dword:00000001\n\n')
            + cache.replace(b'@=', b'#link\n@=')
            + cache.replace(rb'HID\\', b'')
            + cache.replace(b'HID', rb'HID\\extra')
            + cache.replace(b'VID_0123', b''))
    return cache, keep


def check_bluez(registry, original, clean, inventory, cache):
    objects = {
        '/radio': {'org.bluez.Adapter1': {'Address': '01:02:03:04:05:06', 'Powered': True}},
        '/off': {'org.bluez.Adapter1': {'Address': '11:22:33:44:55:66', 'Powered': False}},
        '/off/peer': {'org.bluez.Device1': {'Adapter': '/off', 'Address': 'AA:BB:CC:DD:EE:FF'}},
        '/radio/peer': {'org.bluez.Device1': {'Adapter': '/radio', 'Address': '10:20:30:40:50:60'}},
        '/radio/paired': {'org.bluez.Device1': {'Adapter': '/radio', 'Address': '12:23:34:45:56:67'}},
    }
    devices = registry.device_inventory(objects)
    assert devices == inventory
    assert registry.prune_registry(original, devices) == (clean, 1)

    for peer in ({'Address': '10:20:30:40:50:60'},
                 {'Adapter': '/missing', 'Address': '10:20:30:40:50:60'}):
        objects['/radio/peer'] = {'org.bluez.Device1': peer}
        # An uncertain inventory must not discard a paired device. Independent PnP cleanup still works.
        assert registry.prune_registry(original + cache, registry.device_inventory(objects)) == (original, 1)

    # With a known owner, a missing address only invalidates that adapter.
    objects['/radio/peer'] = {'org.bluez.Device1': {'Adapter': '/radio'}}
    objects['/off']['org.bluez.Adapter1']['Powered'] = True
    assert registry.device_inventory(objects) == {b'112233445566': {b'aabbccddeeff'}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scripts', type=Path, default=Path(__file__).resolve().parents[1] / 'runtime/compat')
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    import device_registry as registry

    prepare = runpy.run_path(str(args.scripts / 'prepare-startup.py'))['prepare']
    original, clean, inventory = fixture()
    assert registry.prune_registry(original, inventory) == (clean, 1)
    assert registry.prune_registry(original, {}) == (original, 0)
    assert registry.prune_registry(original, {b'000000000001': set()}) == (original, 0)
    assert registry.prune_registry(clean, inventory) == (clean, 0)
    unrelated_guid = original.replace(b'A92F26CA', b'B92F26CA')
    assert registry.prune_registry(unrelated_guid, inventory) == (unrelated_guid, 0)
    # ntoskrnl generates the level, path hash and sequence in hexadecimal.
    mixed, pruned, _ = fixture(b'A&abcd&f')
    assert registry.prune_registry(mixed, inventory) == (pruned, 1)
    malformed, _, _ = fixture(b'G&abcd&0')
    assert registry.prune_registry(malformed, inventory) == (malformed, 0)

    cache, unrelated = siblings_fixture()
    unknown_version = original.replace(b'Version 2', b'Version 20') + cache
    assert registry.prune_registry(unknown_version, inventory) == (unknown_version, 0)
    crlf = (original + cache).replace(b'\n', b'\r\n')
    assert registry.prune_registry(crlf, inventory) == (clean.replace(b'\n', b'\r\n'), 2)
    single = cache.replace(b'#time=abc\n', b'').replace(b'\\\n  ', b'')
    assert registry.prune_registry(original + single, {}) == (original, 1)
    check_bluez(registry, original, clean, inventory, cache)
    assert registry.prune_registry(original + cache + unrelated, {}) == (original + unrelated, 1)
    assert registry.prune_registry(original + unrelated + cache, inventory) == (clean + unrelated, 2)
    assert registry.prune_registry(clean + unrelated, inventory) == (clean + unrelated, 0)
    assert registry.prune_registry(cache, {}) == (cache, 0)
    unknown = original.replace(b'"Current"', b'"Missing"') + cache
    assert registry.prune_registry(unknown, inventory) == (unknown, 0)
    original += cache + unrelated
    clean += unrelated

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
            prepare(prefix, proc, prune_devices=True)
            assert path.read_bytes() == original
            (running / 'environ').unlink()
            assert registry.prune_device_registry(prefix, lambda: False) == 0
            assert path.read_bytes() == original and not list(prefix.glob('.system.reg-*'))

            def registry_changed():
                path.write_bytes(original + b'# concurrent update\n')
                return True

            assert registry.prune_device_registry(prefix, registry_changed) == 0
            assert path.read_bytes().endswith(b'# concurrent update\n')
            path.write_bytes(original)

            (running / 'comm').unlink()
            (running / 'exe').unlink()
            running.rmdir()
            prepare(prefix, proc, prune_devices=True)
            assert path.read_bytes() == clean and path.stat().st_mode & 0o777 == 0o640
            assert account.read_bytes() == b'keep account settings\n'
            original_stat = path.stat()
            prepare(prefix, proc, prune_devices=True)
            assert path.stat().st_ino == original_stat.st_ino
            assert not list(prefix.glob('.system.reg-*'))

            # A downgrade may write another cache after an otherwise successful cleanup.
            bare = (b'WINE REGISTRY Version 2\n\n[System\\\\Select] 0\n"Current"=dword:00000001\n\n')
            with patch.object(registry, 'bluez_devices', side_effect=AssertionError('No Bluetooth devices')):
                for contents in (cache, cache.lower()):
                    path.write_bytes(bare + contents)
                    prepare(prefix, proc, prune_devices=True)
                    assert path.read_bytes() == bare
                    previous = path.stat()
                    prepare(prefix, proc, prune_devices=True)
                    assert path.stat().st_ino == previous.st_ino

            link = root / 'system.reg'
            link.write_bytes(original)
            path.unlink()
            path.symlink_to(link)
            prepare(prefix, proc, prune_devices=True)
            assert path.is_symlink() and link.read_bytes() == original
    print('PASS: PnP cache, WineBth records, inactive control sets, live prefix, atomic writes, symlinks')


if __name__ == '__main__':
    main()
