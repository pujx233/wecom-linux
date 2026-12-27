#!/usr/bin/env python3
"""Check or wait for the private Wine prefix used by the desktop launcher."""
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'template/wecom-compat/scripts'))
from prefix_processes import State, prefix_state, wait_idle
from prefix_settings import read_settings

HANDOFF_TIMEOUT = 60


def startup_state(prefix, revision):
    """Return a confirmed idle prefix or a live client compatible with this launcher."""
    server = (ROOT / 'wine/bin/wineserver').resolve(strict=True)
    while True:
        status = wait_idle(prefix, server)
        if status == 0:
            return State.IDLE
        if status != 124:
            raise SystemExit(status)

        try:
            current = (prefix / '.wecom-application').read_text().strip()
        except FileNotFoundError:
            current = None
        settings = read_settings(prefix / '.wecom-display-fonts.json')
        state = prefix_state(prefix)
        if state == State.UNKNOWN:
            print('无法确认 Wine 进程状态，已停止启动。', file=sys.stderr)
            raise SystemExit(2)
        if state in (State.IDLE, State.SERVICES):
            # The last client exited during inspection. Confirm the server is idle before repair.
            continue
        if current != revision:
            raise SystemExit('企业微信已更新安装包，请关闭正在运行的企业微信后重新打开。')
        if settings.get('runtime') != (ROOT / 'wine-runtime-id').read_text().strip():
            print('无法确认当前客户端使用相同的运行库，请先关闭客户端。', file=sys.stderr)
            raise SystemExit(2)
        return state


def launch(prefix):
    # Keep setup.lock through the Explorer -> WXWork handoff. Neither Wine nor its helpers inherit it.
    child = subprocess.Popen(['bash', ROOT / 'launch.sh'], close_fds=True)
    deadline = time.monotonic() + HANDOFF_TIMEOUT
    try:
        while True:
            try:
                return child.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                state = prefix_state(prefix)
                if state == State.WECOM:
                    break
                # Explorer can outlive a failed launch. Leave it alone and let the next start recheck the prefix.
                if time.monotonic() >= deadline:
                    print(f'等待 WXWork.exe 超时，当前 Wine 状态为 {state.name}。', file=sys.stderr)
                    return 2
    finally:
        os.close(9)
    return child.wait()


if __name__ == '__main__':
    if sys.argv[1] == '--launch':
        raise SystemExit(launch(Path(sys.argv[2]).resolve(strict=True)))
    if sys.argv[1] == '--startup':
        print(startup_state(Path(sys.argv[2]).resolve(strict=True), sys.argv[3]).name)
        raise SystemExit(0)
    raise SystemExit(wait_idle(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True)))
