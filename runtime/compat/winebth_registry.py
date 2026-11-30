"""Prune stale WineBth remote-device records from a stopped private prefix."""
import os
from pathlib import Path
import re
import stat
import tempfile

SEPARATOR = b'\\\\'
SECTION = re.compile(rb'^\[([^\]\r\n]+)\][^\n]*', re.M)
SELECT = re.compile(rb'^\[System\\\\Select\][^\n]*', re.I | re.M)
CURRENT = re.compile(rb'^"Current"=dword:([0-9a-f]{8})\r?$', re.I | re.M)
ADDRESS_PROPERTY = SEPARATOR.join((b'properties', b'{a92f26ca-eda7-4b1d-9db2-27b68aa5a2eb}', b'0001'))
ADDRESS_VALUE = re.compile(rb'^@=hex\(ffff0009\):((?:[0-9a-f]{2},){7}[0-9a-f]{2})\r?$', re.I | re.M)
PARENT_ID = rb'[0-9]+&[0-9a-f]+&[0-9]+'
PARENT_PREFIX = re.compile(rb'^"ParentIdPrefix"="(' + PARENT_ID + rb')"\r?$', re.I | re.M)
REMOTE_DEVICE = re.compile(rb'(' + PARENT_ID + rb')&.+&([0-9a-f]{12})')


def bluez_address(value):
    if isinstance(value, str) and re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', value, re.I):
        return value.replace(':', '').lower().encode('ascii')
    return None


def bluez_devices():
    """Return known remote addresses for each powered BlueZ adapter."""
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        return {}

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        objects, = bus.call_sync('org.bluez', '/', 'org.freedesktop.DBus.ObjectManager',
                                 'GetManagedObjects', None, GLib.VariantType.new('(a{oa{sa{sv}}})'),
                                 Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()
    except GLib.Error:
        return {}

    adapters = {}
    for path, interfaces in objects.items():
        adapter = interfaces.get('org.bluez.Adapter1', {})
        address = bluez_address(adapter.get('Address'))
        if address and adapter.get('Powered') is True:
            adapters[path] = address

    devices = {address: set() for address in adapters.values()}
    for interfaces in objects.values():
        device = interfaces.get('org.bluez.Device1', {})
        adapter = adapters.get(device.get('Adapter'))
        if adapter not in devices:
            continue
        address = bluez_address(device.get('Address'))
        if address is None:
            # An incomplete inventory cannot identify stale records for this adapter.
            del devices[adapter]
        else:
            devices[adapter].add(address)
    return devices


def section_end(data, start):
    following = SECTION.search(data, start)
    return following.start() if following else len(data)


def prune_registry(data, devices):
    if not devices or not data.startswith(b'WINE REGISTRY Version 2'):
        return data, 0
    select = SELECT.search(data)
    if not select:
        return data, 0
    current = CURRENT.search(data, select.end(), section_end(data, select.end()))
    if not current:
        return data, 0

    branch = SEPARATOR.join((b'system', b'controlset%03d' % int(current[1], 16), b'enum', b'winebth'))
    radio_prefix = branch + SEPARATOR + b'radio' + SEPARATOR
    device_prefix = branch + SEPARATOR + b'device' + SEPARATOR
    radio_sections = re.compile(rb'^\[' + re.escape(radio_prefix) + rb'([^\]\r\n]+)\][^\n]*', re.I | re.M)
    parent_prefixes = {}
    known_radios = {}
    for section in radio_sections.finditer(data):
        hardware_id, separator, prop = section[1].lower().partition(SEPARATOR)
        if separator and prop != ADDRESS_PROPERTY:
            continue
        end = section_end(data, section.end())
        if not separator:
            prefix = PARENT_PREFIX.search(data, section.end(), end)
            if prefix:
                parent_prefixes[hardware_id] = prefix[1].lower()
            continue
        value = ADDRESS_VALUE.search(data, section.end(), end)
        if value:
            # DEVPKEY_BluetoothRadio_Address is stored as a little-endian UINT64.
            address = int.from_bytes(bytes.fromhex(value[1].decode('ascii').replace(',', ' ')), 'little')
            if (known := devices.get(b'%012x' % address)) is not None:
                known_radios[hardware_id] = known

    # Wine prefixes the remote instance ID with the parent's PnP-generated ParentIdPrefix.
    active_radios = {parent: known_radios[radio] for radio, parent in parent_prefixes.items()
                     if radio in known_radios}
    if not active_radios:
        return data, 0

    kept = []
    removed = set()
    start = 0
    dropping = False
    for section in SECTION.finditer(data):
        key = section[1].lower()
        stale = False
        if key.startswith(device_prefix):
            instance = key[len(device_prefix):].split(SEPARATOR, 1)[0]
            if remote := REMOTE_DEVICE.fullmatch(instance):
                known = active_radios.get(remote[1])
                if known is not None and remote[2] not in known:
                    removed.add(instance)
                    stale = True
        if stale and not dropping:
            kept.append(data[start:section.start()])
        if dropping and not stale:
            start = section.start()
        dropping = stale

    if not removed:
        return data, 0
    if not dropping:
        kept.append(data[start:])
    return b''.join(kept), len(removed)


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def prune_winebth(prefix, is_idle):
    path = prefix / 'system.reg'
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        initial = os.fstat(stream.fileno())
        if not stat.S_ISREG(initial.st_mode):
            return 0
        data = stream.read()

    if not re.search(rb'\\\\WINEBTH\\\\DEVICE\\\\', data, re.I):
        return 0
    result, count = prune_registry(data, bluez_devices())
    if not count:
        return 0

    with tempfile.NamedTemporaryFile(dir=prefix, prefix='.system.reg-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), stat.S_IMODE(initial.st_mode))
            stream.write(result)
            stream.flush()
            os.fsync(stream.fileno())
            if not is_idle() or identity(path.lstat()) != identity(initial):
                return 0
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return count
