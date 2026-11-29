#!/usr/bin/env python3
"""Apply the nonactivating MonitorWidget contract to the pinned x86 WeMail build."""
import argparse
import ctypes
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile


WEMAIL_BUILDS = {
    '39061faa165bda4fa80c3aa756cdf71d687503b70e7de14ee1eae91b0a2e9fa8': (
        0x456c93, 'f03b3f3b8c2891ae420f348e68072128f9224da7831b0aa1e37a6db42d8d9343'),
    'd260c15d734d9a7f1d0e9a9b2bd7670a23c2564151ddad5395302f8af8dc7183': (
        0x456c93, '57bbddceb1ffae08e84ed6c31c07db074c6a5250c71b926a2c71c16a379e3096'),
    '66aa462f032e574e604ca74802de1965e9f0e5c5a7295711d75cdc9f47e6b722': (
        0x456d03, '55dbfa0fc09e72a4298f3e2cc0223fecbb79ea95dbc110524a608bb62608d7bf'),
}
QWINDOWS_ORIGINAL = '0fd3372b3fa1ceb465a4472ecb6919d8fa06fac26ae8c49f38b994db1339ea07'
QWINDOWS_PATCHED = '440b7e9370392945f3bbc632f606aa04ee09f05258d73cdee14a5d643c0f496c'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def patch_app(original):
    fingerprint = digest(original)
    if fingerprint in (patched for _, patched in WEMAIL_BUILDS.values()):
        return original
    if fingerprint not in WEMAIL_BUILDS:
        raise ValueError('WeMail.exe does not match the supported build')
    offset, expected = WEMAIL_BUILDS[fingerprint]
    old = bytes.fromhex('68 0b 08 04 00')
    # MonitorWidget sets Tool | FramelessWindowHint | WindowStaysOnTopHint before show().
    # Add Qt::WindowDoesNotAcceptFocus (0x00200000) at that call only.
    if original[offset:offset + len(old)] != old:
        raise ValueError('unexpected MonitorWidget flag instruction')
    new = bytes.fromhex('68 0b 08 24 00')
    data = original[:offset] + new + original[offset + len(old):]
    if digest(data) != expected:
        raise ValueError('unexpected WeMail patched image')
    return data


def jump(start, target):
    return b'\xe9' + struct.pack('<i', target - start - 5)


def patch_qwindows(original):
    fingerprint = digest(original)
    if fingerprint == QWINDOWS_PATCHED:
        return original
    if fingerprint != QWINDOWS_ORIGINAL:
        raise ValueError('qwindows.dll does not match the supported build')

    pe = struct.unpack_from('<I', original, 0x3c)[0]
    optional_size = struct.unpack_from('<H', original, pe + 20)[0]
    text = pe + 24 + optional_size
    name, size, rva, raw_size, raw_offset = struct.unpack_from('<8sIIII', original, text)
    if name != b'.text\0\0\0':
        raise ValueError('expected qwindows executable section')
    hook_rva = 0x5047
    hook_offset = raw_offset + hook_rva - rva
    old = bytes.fromhex('f7 44 24 2c 00 00 08 00')  # test Qt::WindowTransparentForInput
    if original[hook_offset:hook_offset + len(old)] != old:
        raise ValueError('unexpected qwindows style instruction')

    # The top-level style builder keeps Qt flags at [esi] and Win32 ex-style at [esi+0x10].
    code = bytes.fromhex('f7 06 00 00 20 00')     # test Qt::WindowDoesNotAcceptFocus
    code += bytes.fromhex('74 07')                # absent: keep existing ex-style
    code += bytes.fromhex('81 4e 10 00 00 00 08')  # set WS_EX_NOACTIVATE
    code += old
    stub_rva = rva + size
    code += jump(stub_rva + len(code), hook_rva + len(old))
    stub_offset = raw_offset + size
    if size + len(code) > raw_size or any(original[stub_offset:stub_offset + len(code)]):
        raise ValueError('qwindows executable section has no empty padding')
    data = bytearray(original)
    data[hook_offset:hook_offset + len(old)] = jump(hook_rva, stub_rva) + b'\x90' * (len(old) - 5)
    data[stub_offset:stub_offset + len(code)] = code
    struct.pack_into('<I', data, text + 8, size + len(code))
    if digest(data) != QWINDOWS_PATCHED:
        raise ValueError('unexpected qwindows patched image')
    return data


def apply(root, directory):
    files = ((directory / 'WeMail.exe', patch_app), (directory / 'platforms/qwindows.dll', patch_qwindows))
    pending = []
    for path, patch in files:
        if path.resolve() != path or not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f'missing or invalid {path.relative_to(directory)}')
        original = path.read_bytes()
        changed = patch(original)
        if changed is not original:
            pending.append((path, changed))
    if not pending:
        return False

    # Publish the verified pair in one rename. The launcher holds the idle prefix's setup lock.
    # Hard-link unchanged files and unlink the staged links before writing the new images.
    with tempfile.TemporaryDirectory(prefix='.wecom-', dir=directory.parent) as temporary:
        staged = Path(temporary) / directory.name
        shutil.copytree(directory, staged, symlinks=True, copy_function=os.link)
        for path, content in pending:
            image = staged / path.relative_to(directory)
            image.unlink()
            image.write_bytes(content)
            shutil.copystat(path, image)
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
        renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        at_fdcwd, rename_exchange = -100, 2
        if renameat2(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(directory), rename_exchange):
            error = ctypes.get_errno()
            raise OSError(error, f'cannot exchange WeMail directory: {os.strerror(error)}')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--bundled', type=Path)
    target.add_argument('--prefix', type=Path)
    args = parser.parse_args()
    if args.bundled:
        directory = args.bundled.resolve(strict=True)
        apply(directory, directory)
        return
    root = args.prefix.resolve(strict=True)
    cache = root / 'drive_c/ProgramData/Tencent/WeMail/patch'
    try:
        if cache.resolve() != cache:
            raise ValueError('invalid WeMail patch cache path')
        versions = sorted(cache.iterdir())
    except FileNotFoundError:
        return
    except (OSError, ValueError) as error:
        print(f'WeMail focus compatibility skipped: {error}', file=sys.stderr)
        return
    for directory in versions:
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', directory.name):
            continue
        try:
            if apply(root, directory):
                print(f'WeMail focus compatibility applied to {directory.name}', file=sys.stderr)
        except (OSError, ValueError) as error:
            print(f'WeMail focus compatibility skipped for {directory.name}: {error}', file=sys.stderr)


if __name__ == '__main__':
    main()
