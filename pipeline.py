#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产线断点续跑：把多章生产拆成可续的步子，任何中断都能从断点接上。

用法：
  python pipeline.py <书目录> show                          # 看当前断点
  python pipeline.py <书目录> set --vol 6 --stage 监工 --next "等监工甲交稿"
  python pipeline.py <书目录> done "C51-C53 写手甲交稿"      # 记一条已完成
  python pipeline.py <书目录> stale --hours 6               # 判断是否该唤醒（返回码 0=该唤醒）
  python pipeline.py <书目录> clear                         # 清掉断点（新卷开工时用）

断点文件：<书>\流水\产线状态.json
"""
import argparse
import json
import os
import sys
import time

STAGES = ["读料", "骨架", "派写手", "交稿", "监工", "返修", "落账", "封版", "复验", "反哺", "完成"]


def path_of(book):
    p = os.path.join(book, "流水", "产线状态.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def load(book):
    p = path_of(book)
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return dict(vol=None, stage=None, next="", done=[], updated=0)


def save(book, d):
    d["updated"] = int(time.time())
    with open(path_of(book), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def fmt(ts):
    if not ts:
        return "从未"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def cmd_show(book):
    d = load(book)
    print("卷：%s ｜ 阶段：%s" % (d.get("vol") or "-", d.get("stage") or "-"))
    print("下一步：%s" % (d.get("next") or "（未写）"))
    print("更新时间：%s" % fmt(d.get("updated")))
    if d.get("done"):
        print("已完成 %d 步，最近三条：" % len(d["done"]))
        for x in d["done"][-3:]:
            print("  · %s" % x)
    if d.get("stage") in (None, "", "完成"):
        print("\n状态：本卷已收工，可直接开下一卷")
    else:
        print("\n状态：**在途**。重启后应从「%s」接着做，不要从头重跑。" % d.get("stage"))
    return 0


def cmd_set(book, vol, stage, nxt):
    d = load(book)
    if vol is not None:
        d["vol"] = vol
    if stage:
        if stage not in STAGES:
            print("提示：阶段不在标准表里（%s），仍写入" % stage)
        d["stage"] = stage
    if nxt is not None:
        d["next"] = nxt
    save(book, d)
    print("已记断点：卷 %s ／%s ／ 下一步 %s" % (d["vol"], d["stage"], d["next"]))
    return 0


def cmd_done(book, what):
    d = load(book)
    d.setdefault("done", []).append("%s %s" % (time.strftime("%H:%M"), what))
    if len(d["done"]) > 200:
        d["done"] = d["done"][-200:]
    save(book, d)
    print("已记：%s（累计 %d 步）" % (what, len(d["done"])))
    return 0


def cmd_stale(book, hours):
    d = load(book)
    st = d.get("stage")
    if st in (None, "", "完成"):
        print("不用唤醒：本卷已收工")
        return 1
    age = (time.time() - (d.get("updated") or 0)) / 3600.0
    print("在途阶段「%s」已静置 %.1f 小时（阈值 %.1f）" % (st, age, hours))
    if age >= hours:
        print("该唤醒：%s" % (d.get("next") or "从该阶段续跑"))
        return 0
    print("还不到时候，继续等")
    return 1


def main():
    ap = argparse.ArgumentParser(prog="pipeline")
    ap.add_argument("book")
    ap.add_argument("cmd", choices=["show", "set", "done", "stale", "clear"])
    ap.add_argument("what", nargs="?")
    ap.add_argument("--vol")
    ap.add_argument("--stage")
    ap.add_argument("--next", dest="nxt")
    ap.add_argument("--hours", type=float, default=6.0)
    a = ap.parse_args()
    book = os.path.abspath(a.book)
    if not os.path.isdir(book):
        print("书目录不存在：%s" % book)
        return 2
    if a.cmd == "show":
        return cmd_show(book)
    if a.cmd == "set":
        return cmd_set(book, a.vol, a.stage, a.nxt)
    if a.cmd == "done":
        if not a.what:
            print("done 需要一句话说明")
            return 2
        return cmd_done(book, a.what)
    if a.cmd == "stale":
        return cmd_stale(book, a.hours)
    if a.cmd == "clear":
        save(book, dict(vol=None, stage=None, next="", done=[], updated=int(time.time())))
        print("断点已清空")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
