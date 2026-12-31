"""Smoke-test the actual model, tokenizer and summary without GitHub writes."""

import json
from pathlib import Path
import subprocess
import sys
import unittest


def preview(number=0):
    issues = [
        (28, "GNOME 下，任务栏中新消息无提醒应用图标不闪烁", "RT"),
        (24, "Xfce 下，任务栏来消息不会闪动提醒，状态栏有提醒", "RT"),
        (29, "GNOME 下，任务栏中新消息无提醒应用图标不闪烁", "RT"),
        (23, "安装失败 <img src=x>", ""),
    ]
    rows = [dict(number=n, title=title, body=body, state="closed") for n, title, body in issues]
    rows.append(dict(rows[0], number=27, pull_request={"url": "pr"}))
    script = Path(__file__).with_name("issue-similarity.py")
    return subprocess.check_output(
        [sys.executable, script, "--model", "model", "--issue", str(number)],
        text=True, input=json.dumps(rows),
    )


class SimilarityTest(unittest.TestCase):
    def test_only_earlier_issues_including_closed_reports(self):
        output = preview(28)
        self.assertIn("#24 ", output)
        self.assertIn("已关闭", output)
        self.assertNotIn("#29 ", output)
        self.assertNotIn("#27 ", output)
        self.assertNotIn("#23 ", output)

    def test_historical_replay(self):
        output = preview()
        self.assertIn("4 条", output)
        self.assertIn("#29 ", output)
        self.assertIn("#28 ", output)

    def test_no_history(self):
        self.assertIn("未找到", preview(23))


if __name__ == "__main__":
    unittest.main()
