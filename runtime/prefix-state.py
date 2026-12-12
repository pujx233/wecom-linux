#!/usr/bin/env python3
"""Check or wait for the private Wine prefix used by the desktop launcher."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'template/wecom-compat/scripts'))
from prefix_processes import State, prefix_state, wait_idle


if __name__ == '__main__':
    if sys.argv[1] == '--wecom-running':
        state = prefix_state(Path(sys.argv[2]).resolve(strict=True))
        if state == State.UNKNOWN:
            raise SystemExit(2)
        raise SystemExit(0 if state == State.WECOM else 1)
    raise SystemExit(wait_idle(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True)))
