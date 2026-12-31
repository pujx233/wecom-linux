"""Find earlier reports of the same symptoms. The model has no GitHub write access."""

import argparse
import html
import json
from pathlib import Path
import re
import sys

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


def normalize(text):
    text = re.sub(r"(?i)(?<![a-z0-9])在?(?:xfce|gnome|kde|plasma|wayland|x11)(?![a-z0-9])"
                  r"(?:桌面)?(?:\s*下)?[，, ]*", "", text)
    text = re.sub(r"企业微信|\[\s*\]|(?:问题)?修复方案$", "", text).strip()
    text = re.sub("不能|没法", "无法", text)
    text = re.sub("没有反应|没反应", "无响应", text)
    text = re.sub("屏幕共享|共享桌面", "共享屏幕", text)
    text = re.sub("收到新消息|消息来了|来消息", "新消息", text)
    text = re.sub("不会?闪[烁动]?", "不闪烁", text)
    # Window actions have different names in desktop menus and user reports.
    if re.search("任务栏|最小化|窗口|主界面", text):
        text = re.sub("点不出|叫不出|唤不出", "无法唤回", text)
        text = re.sub("主窗口|主界面", "窗口", text)
        text = re.sub("恢复|唤醒|激活|还原|唤出", "唤回", text)
        if "最小化" in text:
            text = text.replace("状态栏", "任务栏")
    return text


def symptoms(issue):
    # Compare the title and individual failures. Opening an app, environment
    # tables and logs are often identical even for unrelated failures.
    title = normalize(issue["title"])
    body = re.sub(r"~~~.*?(?:~~~|\Z)|`{3}.*?(?:`{3}|\Z)|<img\b[^>]*>|!\[[^\]]*\]\([^)]*\)|https?://\S+",
                  "", issue.get("body") or "", flags=re.I | re.S).replace("**", "")
    lines = [title]
    include = True
    for line in body.splitlines():
        line = line.strip()
        if re.match(r"^#+\s", line):
            include = re.search("怎么操作|希望怎么改|使用场景|描述|现象|实际|复现|触发", line)
        elif include and len(line) >= 10 and not line.startswith(("|", ">")):
            if re.search("已(?:经)?解决|已(?:经)?修复", line):
                continue
            if re.search("无法|不能|不[会出到起了闪]|没[法有]|失效|无响应|失败|死锁|卡死|闪退|崩溃|黑屏|异常|消失", line):
                symptom = normalize(line[:200])
                if symptom and symptom not in lines:
                    lines.append(symptom)
                    if len(lines) == 6:
                        break
    return lines


def embeddings(reports, model):
    tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model / "model.onnx"), options, providers=["CPUExecutionProvider"])

    def encode(text):
        tokens = tokenizer.encode(text)
        inputs = {"input_ids": [tokens.ids], "token_type_ids": [tokens.type_ids],
                  "attention_mask": [tokens.attention_mask]}
        # BGE uses the normalized first token (CLS) for symmetric similarity.
        vector = session.run(["last_hidden_state"], inputs)[0][0, 0]
        return vector / np.linalg.norm(vector)

    return [np.array([encode(line) for line in report]) for report in reports]


def link(issue):
    number = int(issue["number"])
    title = html.escape(" ".join(issue["title"].split())[:80])
    return f'<a href="https://github.com/pujx233/wecom-linux/issues/{number}">#{number} {title}</a>'


def same_symptom(left, right, score):
    # Similar wording can hide different controls, actions or failures.
    if not left or not right or score < 0.72:
        return False
    same_target = False
    for pattern in ("任务栏|托盘|快捷键", "摄像头|麦克风|微盘|邮件|图片|文件|共享屏幕",
                    "打开|关闭|双击|单击"):
        a, b = re.search(pattern, left), re.search(pattern, right)
        if a and b:
            if a[0] != b[0]:
                return False
            same_target = True
    failure = "无法最小化|无法唤回|无法停止|不闪烁|黑块|黑屏|无响应|位置不对|闪退|卡死"
    a, b = re.search(failure, left), re.search(failure, right)
    if a and b:
        return a[0] == b[0] and (same_target or score >= 0.80)
    return score >= 0.80


def candidates(reports, vectors, index):
    current = vectors[index]
    matches = []
    for pos, older in enumerate(vectors[:index]):
        scores = current @ older.T
        row, col = np.unravel_index(scores.argmax(), scores.shape)
        left, right = reports[index][row], reports[pos][col]
        if same_symptom(left, right, scores[row, col]):
            matches.append((scores[row, col], pos, row, col))
    return sorted(matches, reverse=True)[:3]


def obstructed(title):
    # A blocked window switch may be reported from either side of the overlap.
    return re.search("无法.{0,8}(?:置顶|顶层|前台)|(?:才[能可]|无法)切[到换].{0,6}窗口|"
                     "切不[走出]|窗口.{0,5}遮挡|被.{0,6}(?:盖住|挡住)", title)


def summarize(issues, reports, vectors, number):
    print("## 相似问题候选\n")
    print(f"检索范围包含 {len(issues)} 条开放或已关闭的问题。分数表示症状文本的相似度，请核对操作和版本。\n")
    count = 0
    hints = []
    for index, issue in enumerate(issues):
        if number and issue["number"] != number:
            continue
        matches = []
        for score, pos, row, col in candidates(reports, vectors, index):
            older = issues[pos]
            state = "已关闭" if older["state"] == "closed" else "开放"
            where = ("正文" if row else "标题") + " → " + ("正文" if col else "标题")
            matches.append(f"{link(older)}（{state}，{where}，{score:.3f}）")
            print(f'#{issue["number"]} → #{older["number"]} {score:.3f}', file=sys.stderr)
        if matches:
            count += 1
            print(f"<p>{link(issue)}<br>" + "<br>".join(matches) + "</p>\n")
        elif obstructed(reports[index][0]):
            related = [issues[p] for p in range(index) if obstructed(reports[p][0])][-3:]
            if related:
                hints.append(f"<p>{link(issue)}<br>" + "<br>".join(map(link, related)) + "</p>\n")
                print(f'#{issue["number"]} 窗口遮挡线索', [i["number"] for i in related], file=sys.stderr)
    if not count:
        print("未找到达到阈值的历史问题。")
    if hints:
        print("\n## 窗口遮挡线索\n\n标题都涉及窗口遮挡或切换困难，操作不同，仅供排查，不加候选标签。\n")
        print("\n".join(hints))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--issue", type=int, default=0, help="0 replays all issues in number order")
    parser.add_argument("--output", type=Path, help="Write the match flag to a workflow step output")
    args = parser.parse_args()
    issues = sorted((i for i in json.load(sys.stdin) if not i.get("pull_request")
                     and (not args.issue or i["number"] <= args.issue)), key=lambda i: i["number"])
    if args.issue and (not issues or issues[-1]["number"] != args.issue):
        parser.error("未找到指定的 Issue")
    reports = [symptoms(i) for i in issues]
    count = summarize(issues, reports, embeddings(reports, args.model), args.issue)
    if args.output and args.issue:
        with args.output.open("a") as output:
            print("matched=" + ("true" if count else "false"), file=output)
