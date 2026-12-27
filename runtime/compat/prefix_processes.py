"""Inspect a WeCom prefix without treating an unreadable Wine client as an exited process."""
from enum import IntEnum, auto
import os
from pathlib import Path
import subprocess
import sys

CLIENT_LOADERS = {'wine', 'wine64', 'wine-preloader', 'wine64-preloader'}
LOADERS = CLIENT_LOADERS | {'wineserver'}
SERVICES = {'explorer.exe', 'services.exe', 'winedevice.exe', 'plugplay.exe',
            'svchost.exe', 'rpcss.exe', 'lsass.exe', 'conhost.exe', 'titlebar-managed.exe'}
LOADER_NAMES = {name[:15] for name in LOADERS}  # Linux comm is limited to 15 bytes.


class State(IntEnum):
    # More restrictive states take precedence when multiple processes share a prefix.
    IDLE = auto()
    SERVICES = auto()
    APPLICATION = auto()
    WECOM = auto()
    UNKNOWN = auto()


def loader_name(process):
    name = Path(os.readlink(process / 'exe')).name
    suffix = ' (deleted)'
    return name[:-len(suffix)] if name.endswith(suffix) else name


def process_state(process, prefix):
    if process.stat().st_uid != os.getuid():
        return State.IDLE
    try:
        loader = loader_name(process)
    except PermissionError:
        # Unrelated non-dumpable processes (e.g. ssh-agent) can deny readlink too.
        name = (process / 'comm').read_text(errors='replace').strip().lower()
        if name in LOADER_NAMES or name.endswith('.exe'):
            return State.UNKNOWN
        return State.IDLE
    if loader not in LOADERS:
        return State.IDLE
    environment = (process / 'environ').read_bytes().split(b'\0')
    value = next((entry.partition(b'=')[2] for entry in environment if entry.startswith(b'WINEPREFIX=')), None)
    if not value or Path(os.fsdecode(value)).resolve() != prefix:
        return State.IDLE
    if loader == 'wineserver':
        return State.SERVICES
    argv = [os.fsdecode(s) for s in (process / 'cmdline').read_bytes().split(b'\0') if s]
    if not argv:
        return State.UNKNOWN
    command = argv[2] if len(argv) > 2 and argv[:2] == ['start.exe', '/exec'] else argv[0]
    image = command.replace('\\', '/').rsplit('/', 1)[-1].strip('"').lower()
    if image == 'wxwork.exe':
        return State.WECOM
    return State.SERVICES if image in SERVICES else State.APPLICATION


def prefix_state(prefix, proc=Path('/proc')):
    state = State.IDLE
    for process in proc.iterdir():
        if not process.name.isdigit():
            continue
        try:
            found = process_state(process, prefix)
        except (FileNotFoundError, ProcessLookupError):
            continue  # The process exited during inspection.
        except OSError:
            return State.UNKNOWN
        if found == State.UNKNOWN:
            return found
        state = max(state, found)
    return state


def wait_idle(prefix, server, proc=Path('/proc')):
    # Only an existing client can take the fast path. Never infer idleness here.
    if prefix_state(prefix, proc) == State.WECOM:
        return 124
    env = dict(os.environ, WINEPREFIX=str(prefix))
    wait = ['timeout', '3', str(server), '-w']
    result = subprocess.run(wait, env=env)
    if result.returncode not in (0, 124):
        return result.returncode
    state = prefix_state(prefix, proc)
    if state == State.UNKNOWN:
        print('无法确认 Wine 进程状态，已停止启动。', file=sys.stderr)
        return 2
    if state in (State.WECOM, State.APPLICATION):
        return 124
    if result.returncode == 124:
        if state == State.SERVICES:
            result = subprocess.run([str(server), '-k'], env=env)
            if result.returncode not in (0, 1):
                return result.returncode
        result = subprocess.run(wait, env=env)
        if result.returncode:
            return 2 if result.returncode == 124 else result.returncode
        state = prefix_state(prefix, proc)
    return 0 if state == State.IDLE else 2
