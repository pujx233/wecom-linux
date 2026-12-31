"""Rank earlier WeCom issues in the Actions summary. No GitHub write access."""

import argparse
import html
import json
from pathlib import Path
import re
import sys

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


def report_text(issue):
    # Avoid matching boilerplate (same release, desktop, or screenshot markup).
    title = issue["title"]
    body = issue.get("body") or ""
    steps = re.split(r"^### (?:怎么操作会出现问题|希望怎么改)\s*$", body, flags=re.M)[-1]
    steps = re.sub(r"^## 环境\s*\n.*?(?=^## |\Z)", "", steps, flags=re.M | re.S)
    steps = re.sub(r"<img\b[^>]*>|!\[[^\]]*\]\([^)]*\)|https?://\S+|_No response_", "", steps, flags=re.I)
    steps = steps.split("### ")[0].strip()
    if steps.lower() in ("rt", "如题", "见图", "如图"):
        steps = ""
    title = re.sub(r"(?i)\b(?:xfce|gnome|kde|plasma|wayland|x11)\b(?:\s*下)?[，, ]*", "", title)
    return title.replace("[]", "").strip(), steps[:400]


def embeddings(issues, model):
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

    vectors = []
    for issue in issues:
        title, steps = report_text(issue)
        subject = encode(title)
        report = encode(title + "\n" + steps) if steps else subject
        # Give the title its own vote so shared logs don't dominate the match.
        vectors.append(np.concatenate([subject, report]) / np.sqrt(2.0))
    return np.array(vectors)


def link(issue):
    number = int(issue["number"])
    title = html.escape(" ".join(issue["title"].split())[:80])
    return f'<a href="https://github.com/pujx233/wecom-linux/issues/{number}">#{number} {title}</a>'


def summarize(issues, vectors, number):
    print("## 相似问题候选\n")
    print(f"检索范围包含 {len(issues)} 条开放或已关闭的问题。分数表示文本相似度，需人工核对触发条件。\n")
    count = 0
    for index, issue in enumerate(issues):
        if number and issue["number"] != number:
            continue
        scores = vectors[:index] @ vectors[index]
        matches = []
        for pos in scores.argsort()[::-1][:2]:
            if scores[pos] < 0.72:
                break
            older = issues[pos]
            state = "已关闭" if older["state"] == "closed" else "开放"
            matches.append(f"{link(older)}（{state}，{scores[pos]:.3f}）")
        if matches:
            count += 1
            print(f"<p>{link(issue)}<br>" + "<br>".join(matches) + "</p>\n")
    if not count:
        print("未找到达到阈值的历史问题。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--issue", type=int, default=0, help="0 replays all issues in number order")
    args = parser.parse_args()
    reports = sorted((i for i in json.load(sys.stdin) if not i.get("pull_request")
                      and (not args.issue or i["number"] <= args.issue)), key=lambda i: i["number"])
    if args.issue and (not reports or reports[-1]["number"] != args.issue):
        parser.error("未找到指定的 Issue")
    summarize(reports, embeddings(reports, args.model), args.issue)
