"""复验：一张纸出四个门槛的真实数字。

用法：python review.py 书目录 [--write]
四个门槛：
  ① 严格机检：check --all 里 B 级章数 / 总章数（目标 ≤30%，进阶 ≥70% 一次过）
  ② 跨章矛盾：人工登记在 待拍板.md / 返修记录.md，脚本只把风险列出来（数字、日期、伤势）
  ③ 风格漂移：stylebase.py 里被标“句长偏/轮长偏”的章数（目标 0）
  ④ 伏笔收支：伏笔表 已收/半收/未收，与每 10 章“收 ≤2、埋 ≥3”的预算比
"""
import csv
import io
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

def run(args):
    return subprocess.run([sys.executable] + args, cwd=HERE, capture_output=True, text=True, encoding="utf-8").stdout

def first_chapter(book):
    """拿这本书实际的第一章编号（C1 或 S1 都认）。"""
    d = os.path.join(book, "正文")
    try:
        names = [p for p in os.listdir(d) if re.match(r"^[CS]\d+", p)]
    except Exception:
        return "C1"
    if not names:
        return "C1"
    names.sort(key=lambda p: (p[0], int(re.match(r"[CS](\d+)", p).group(1))))
    return re.match(r"[CS]\d+", names[0]).group(0)

def gate_check(book):
    out = run(["workbench.py", "check", book, "--all"])
    rows = re.findall(r"== ([CS]\d+)[^\n]*\n(?:.*?\n)*?\s+机检：(\S+)（A (\d+)，B (\d+)", out)
    total = len(re.findall(r"^== [CS]\d+", out, re.M))
    bad = [r for r in rows if r[2] == "需改" or r[2] == "打回"]
    return total, bad, out

def gate_style(book):
    out = run(["stylebase.py", book, first_chapter(book)])
    drift = [l.split()[0] for l in out.splitlines() if "句长偏" in l]
    hint = [l.split()[0] for l in out.splitlines() if "轮长偏" in l and l.split()[0] not in drift]
    return drift, hint, out

def gate_foreshadow(book):
    p = os.path.join(book, "story-bible", "伏笔表.csv")
    if not os.path.exists(p):
        return None
    with io.open(p, encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("编号") or "").strip()]
    stat = {}
    for r in rows:
        s = (r.get("状态") or "").strip() or "未标"
        stat[s] = stat.get(s, 0) + 1
    return len(rows), stat

def gate_conflicts(book):
    hits = []
    body = ""
    for p in sorted(os.listdir(os.path.join(book, "正文"))):
        if re.match(r"^[CS]\d+", p) and p.endswith(".md"):
            t = io.open(os.path.join(book, "正文", p), encoding="utf-8").read()
            body += re.sub(r"^\\s*#.*$", "", t, flags=re.M)
    for pat, why in [(r"[0-9]{2,}", "正文阿拉伯数字"), (r"两条腿|双腿都断", "身体代价")]:
        m = re.findall(pat, body)
        if m:
            hits.append("%s %d 处" % (why, len(m)))
    return hits

def main():
    book = sys.argv[1]
    write = "--write" in sys.argv
    total, bad, chk = gate_check(book)
    drift, hint, sty = gate_style(book)
    fs = gate_foreshadow(book)
    cf = gate_conflicts(book)

    L = []
    L.append("# 复验报告（四道门槛）")
    L.append("")
    L.append("书：`%s`" % book)
    L.append("")
    L.append("| 门槛 | 目标 | 实测 | 判定 |")
    L.append("|---|---|---|---|")
    L.append("| ① 机检 B 级章 | 0 | %d / %d | %s |" % (len(bad), total, "过" if not bad else "未过"))
    L.append("| ② 跨章矛盾 | 0 | 自动风险 %d 项（须人核 待拍板/返修记录） | %s |"
             % (len(cf), "待核" if cf else "未发现"))
    L.append("| ③ 风格漂移章（句长偏） | 0 | %d 章 %s | %s |" % (len(drift), "、".join(drift) or "—",
                                                     "过" if not drift else "未过"))
    if hint:
        L.append("| （提示）对话轮长偏 | — | %s | 需人看一眼是不是长台词章 |" % "、".join(hint))
    if fs:
        L.append("| ④ 伏笔 | 每 10 章收 ≤2、埋 ≥3 | 共 %d 条，%s | 见预算表 |"
                 % (fs[0], "；".join("%s %d" % (k, v) for k, v in fs[1].items())))
    L.append("")
    if bad:
        L.append("## 未过机的章")
        for sid, verdict, a, b in bad:
            L.append("- %s：%s（A %s，B %s）" % (sid, verdict, a, b))
        L.append("")
    if cf:
        L.append("## 自动扫出的风险（需人核）")
        for h in cf:
            L.append("- %s" % h)
        L.append("")
    L.append("## 原始输出")
    L.append("```")
    L.append(chk.strip()[-1500:])
    L.append("```")
    text = "\n".join(L)
    print(text)
    if write:
        out = os.path.join(book, "复验报告.md")
        io.open(out, "w", encoding="utf-8").write(text)
        print("\n已写：%s" % out)

if __name__ == "__main__":
    main()
