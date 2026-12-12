#!/usr/bin/env python3
"""Run a command in the disposable VM user's desktop session."""
import json
import os
from pathlib import Path
import subprocess
import sys

assert Path('/etc/wecom-repro-profile').is_file(), 'Run this only inside the disposable VM'
env = os.environ.copy()
for name in ('gnome-shell', 'plasmashell'):
    found = subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', name], capture_output=True, text=True)
    if found.returncode == 0:
        pid = found.stdout.splitlines()[0]
        entries = Path(f'/proc/{pid}/environ').read_text().split('\0')
        desktop = dict(item.split('=', 1) for item in entries if '=' in item)
        keys = ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS',
                'XDG_SESSION_TYPE', 'XDG_CURRENT_DESKTOP')
        env.update({key: desktop[key] for key in keys if key in desktop})
        break
else:
    raise SystemExit('Desktop session is not running')
if len(sys.argv) == 1:
    print(json.dumps({key: env.get(key) for key in keys}, indent=2))
else:
    os.execvpe(sys.argv[1], sys.argv[1:], env)
