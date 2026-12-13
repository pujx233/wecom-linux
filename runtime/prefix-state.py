#!/usr/bin/env python3
"""Check or wait for the private Wine prefix used by the desktop launcher."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'template/wecom-compat/scripts'))
from prefix_processes import State, prefix_state, wait_idle


def launch(prefix):
    # Keep setup.lock through the Explorer -> WXWork handoff. Neither Wine nor its helpers inherit it.
    with subprocess.Popen(['bash', ROOT / 'launch.sh'], close_fds=True) as child:
        while True:
            try:
                return child.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                if prefix_state(prefix) == State.WECOM:
                    os.close(9)
                    return child.wait()


if __name__ == '__main__':
    if sys.argv[1] == '--launch':
        raise SystemExit(launch(Path(sys.argv[2]).resolve(strict=True)))
    if sys.argv[1] == '--wecom-running':
        prefix = Path(sys.argv[2]).resolve(strict=True)
        stamp = prefix / '.wecom-display-fonts.json'
        settings = json.loads(stamp.read_text()) if stamp.is_file() else {}
        if settings.get('runtime') != (ROOT / 'wine-runtime-id').read_text().strip():
            print('企业微信运行库已更新，请先关闭旧客户端。', file=sys.stderr)
            raise SystemExit(2)
        state = prefix_state(prefix)
        if state == State.UNKNOWN:
            raise SystemExit(2)
        raise SystemExit(0 if state == State.WECOM else 1)
    raise SystemExit(wait_idle(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True)))
