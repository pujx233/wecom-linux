"""Smoke-test the actual model, tokenizer and summary without GitHub writes."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

script = Path(__file__).with_name("issue-similarity.py")
similarity = runpy.run_path(str(script))


def preview(number=0, *options):
    issues = [
        (28, "GNOME 下，任务栏中新消息无提醒应用图标不闪烁", "RT"),
        (24, "Xfce 下，任务栏来消息不会闪动提醒，状态栏有提醒", "RT"),
        (29, "GNOME 下，任务栏中新消息无提醒应用图标不闪烁", "RT"),
        (23, "安装失败 <img src=x>", ""),
    ]
    rows = [dict(number=n, title=title, body=body, state="closed") for n, title, body in issues]
    rows.append(dict(rows[0], number=27, pull_request={"url": "pr"}))
    rows.append(dict(rows[0], number=30, title="主窗口一直盖住预览，无法切换到其他窗口"))
    rows.append(dict(rows[0], number=31, title="图片预览无法显示在顶层"))
    return subprocess.check_output(
        [sys.executable, script, "--model", "model", "--issue", str(number), *options],
        text=True, input=json.dumps(rows), stderr=subprocess.PIPE,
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
        self.assertIn("6 条", output)
        self.assertIn("#29 ", output)
        self.assertIn("#28 ", output)

    def test_no_history(self):
        self.assertIn("未找到", preview(23))

    def test_only_strong_matches_request_a_label(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result"
            output = preview(31, "--output", path)
            self.assertIn("窗口遮挡线索", output)
            self.assertIn("#30 ", output)
            self.assertEqual(path.read_text(), "matched=false\n")
            preview(28, "--output", path)
            preview(0, "--output", path)
            self.assertEqual(path.read_text(), "matched=false\nmatched=true\n")

    def test_reproduction_after_environment_and_second_symptom(self):
        body = """### 环境
KDE 上的桌面硬件异常日志应该忽略
### 复现步骤
锁屏解锁后任务栏多出一个窗口
另外，点击任务栏无法激活最小化的窗口
### 补充信息
已经修复的托盘图标闪烁异常
"""
        reports = [similarity["symptoms"](dict(title="锁屏出现两个图标", body=body)),
                   similarity["symptoms"](dict(title="单击任务栏不能恢复窗口"))]
        self.assertEqual(len(reports[0]), 2)
        vectors = similarity["embeddings"](reports, Path("model"))
        self.assertEqual(similarity["candidates"](reports, vectors, 1)[0][1:], (0, 0, 1))

    def test_paraphrases_and_high_scoring_different_failures(self):
        cases = [
            (True, "内置邮件点发送就崩溃", "内置邮件点击发送闪退"),
            (True, "屏幕共享时其他人看到的是黑屏", "共享桌面黑屏"),
            (True, "切到后台后任务栏图标收到新消息不闪", "消息来了任务栏不闪烁，托盘正常"),
            (False, "会议中打开麦克风闪退", "会议中打开摄像头闪退"),
            (False, "点击任务栏图标无法还原窗口", "点击托盘图标无法还原窗口"),
            (False, "开始共享屏幕之后黑屏", "开始共享屏幕之后无法停止"),
            (False, "托盘来消息图标不闪烁", "托盘来消息图标闪烁有黑块"),
            (False, "点击任务栏无法最小化窗口", "点击任务栏无法还原窗口"),
            (False, "关闭视频会议后没声音", "打开视频会议后没声音"),
            (False, "任务栏经常点不出主窗口，只能从状态栏点出来", "状态栏右键菜单弹在主窗口中间"),
        ]
        reports = [similarity["symptoms"](dict(title=t)) for _, a, b in cases for t in (a, b)]
        vectors = similarity["embeddings"](reports, Path("model"))
        for i, (expected, a, b) in enumerate(cases):
            with self.subTest(first=a, second=b):
                pair = slice(2 * i, 2 * i + 2)
                self.assertEqual(bool(similarity["candidates"](reports[pair], vectors[pair], 1)), expected)


if __name__ == "__main__":
    unittest.main()
