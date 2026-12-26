"""Read the last committed display, font and runtime settings for a private prefix."""
import json
import sys


def read_settings(path):
    try:
        settings = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except ValueError:
        settings = None
    if isinstance(settings, dict):
        return settings
    # An idle prefix can be reconstructed from the registry and the packaged files.
    # A live client needs a verified runtime before it can receive an activation.
    print(f'无法识别企业微信配置标记 {path.name}。', file=sys.stderr)
    return {}
