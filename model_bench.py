#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模型横评：同一章卡，几个模型各写一版，用这本书自己的机检当尺子比。

不碰真书正文——在临时目录里复制一份 story-bible 当试验田，跑完删掉。

命令行：
  python model_bench.py <书目录> --key C243 --models models.txt --retry 1
  models.txt 一行一个，三种写法：
    模型名                              只换模型，地址和密钥用全局配置
    标签|模型名
    标签|地址|密钥|模型名
"""
import argparse
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import continue_writer as cw


def parse_models(lines, base_cfg=None):
    base_cfg = base_cfg or cw.api_cfg()
    out = []
    for raw in lines:
        s = (raw or "").strip()
        if not s or s.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[|｜]", s)]
        if len(parts) == 1:
            out.append(dict(label=parts[0], base_url=base_cfg["base_url"],
                            api_key=base_cfg["api_key"], model=parts[0]))
        elif len(parts) == 2:
            out.append(dict(label=parts[0], base_url=base_cfg["base_url"],
                            api_key=base_cfg["api_key"], model=parts[1]))
        elif len(parts) >= 4:
            out.append(dict(label=parts[0], base_url=parts[1], api_key=parts[2], model=parts[3]))
    return out


def parse_metrics(out):
    d, probs = {}, []
    m = re.search(r"（汉字 (\d+)）", out)
    d["hanzi"] = int(m.group(1)) if m else 0
    m = re.search(r"对话 (\d+)%", out)
    d["dial"] = int(m.group(1)) if m else 0
    m = re.search(r"均长 ([\d.]+)", out)
    d["sent"] = float(m.group(1)) if m else 0.0
    m = re.search(r"物件 ([\d.]+)/百字", out)
    d["obj"] = float(m.group(1)) if m else 0.0
    m = re.search(r"机检：\S+?（A (\d+)，B (\d+)，C (\d+)）", out)
    if m:
        d["verdict"] = "需改"
        d["A"], d["B"], d["C"] = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m2 = re.search(r"机检：(\S+)", out)
        d["verdict"] = m2.group(1) if m2 else "?"
        d["A"] = d["B"] = d["C"] = 0
    for line in out.splitlines():
        s = line.strip()
        if re.match(r"^[ABC]\s*·", s):
            probs.append(s)
    d["probs"] = probs
    return d


def bench(book, key, models, retry=0, log=print, stop=None):
    plan = {c[0]: (c[1], c[2]) for c in cw.scan_plan(book)}
    name, target = plan.get(key, ("", 0))
    if not target:
        target = 2400
    prev = cw.prev_of(book, key)

    tmp = tempfile.mkdtemp(prefix="model_bench_")
    sand = os.path.join(tmp, "书")
    try:
        shutil.copytree(os.path.join(book, "story-bible"), os.path.join(sand, "story-bible"))
        os.makedirs(os.path.join(sand, "正文"))
        chap = os.path.join(sand, "正文", "%s %s.md" % (key, name or "横评"))

        rows = []
        for m in models:
            if stop is not None and stop.is_set():
                log("已中止。")
                break
            log("\n===== %s（%s）=====" % (m["label"], m["model"]))
            cfg = cw.api_cfg()
            cfg.update(base_url=m["base_url"], api_key=m["api_key"], model=m["model"])
            msgs = cw.build_messages(book, key, name, target, prev)
            t0 = time.time()
            tries = []
            for attempt in range(retry + 1):
                txt = cw.clean(cw.call_api(msgs, cfg, max_tokens=6000), key, name)
                with open(chap, "w", encoding="utf-8") as f:
                    f.write(txt)
                _, out = cw.run_tool(["workbench.py", "check", sand, key])
                d = parse_metrics(out)
                d["attempt"] = attempt + 1
                d["text"] = txt
                tries.append(d)
                log("  第 %d 版：%s，汉字 %d，均长 %.1f，对话 %d%%，物件 %.1f" % (
                    attempt + 1, d["verdict"], d["hanzi"], d["sent"], d["dial"], d["obj"]))
                for p in d["probs"][:6]:
                    log("    " + p)
                if d["verdict"] == "过":
                    break
                if attempt < retry:
                    log("  · 带问题重写一版")
                    msgs = cw.build_messages(book, key, name, target, prev,
                                             problems="\n".join(d["probs"]))
            best = tries[-1]
            rows.append(dict(label=m["label"], model=m["model"],
                             secs=round(time.time() - t0, 1), n=len(tries),
                             first_ok=(tries and tries[0]["verdict"] == "过"),
                             hanzi=best["hanzi"], dial=best["dial"], sent=best["sent"],
                             obj=best["obj"], verdict=best["verdict"],
                             A=best["A"], B=best["B"], C=best["C"],
                             probs=best["probs"], text=best["text"]))
        return rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def report_md(book, key, rows):
    head = "| 模型 | 一遍过 | 遍数 | 用时 | 汉字 | 对话 | 均句 | 机检 | A/B/C | 主要问题 |\n"
    head += "|---|---|---|---|---|---|---|---|---|\n"
    body = ""
    for r in rows:
        body += "| %s（%s） | %s | %d | %ss | %d | %d%% | %.1f | %s | %d/%d/%d | %s |\n" % (
            r["label"], r["model"], "是" if r["first_ok"] else "否", r["n"], r["secs"],
            r["hanzi"], r["dial"], r["sent"], r["verdict"], r["A"], r["B"], r["C"],
            (r["probs"][0][:40] if r["probs"] else "—").replace("|", "/"))
    return "# 模型横评 · %s · %s\n\n> %s\n\n%s" % (
        os.path.basename(book), key, time.strftime("%Y-%m-%d %H:%M"), head + body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("book")
    ap.add_argument("--key", default=None, help="用哪一章的章卡，默认第一个待写章")
    ap.add_argument("--models", required=True, help="模型清单文件，一行一个")
    ap.add_argument("--retry", type=int, default=0)
    ap.add_argument("--save", default=None, help="报告存到哪（md）")
    a = ap.parse_args()
    key = a.key
    if not key:
        pick = cw.pick_chapters(a.book, n=1)
        if not pick:
            print("这本书没有待写章，用 --key 指定一章。")
            return
        key = pick[0][0]
    with open(a.models, encoding="utf-8") as f:
        models = parse_models(f.read().splitlines())
    if not models:
        print("模型清单是空的。")
        return
    print("横评 %s，%d 个模型，每模型最多重写 %d 次" % (key, len(models), a.retry))
    rows = bench(a.book, key, models, retry=a.retry, log=print)
    md = report_md(a.book, key, rows)
    print("\n" + md)
    if a.save:
        with open(a.save, "w", encoding="utf-8") as f:
            f.write(md)
        print("报告已存 %s" % a.save)


if __name__ == "__main__":
    main()
