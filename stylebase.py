"""风格基线比对：把每一章和“基准卷”比，看漂没漂。

用法：python stylebase.py 书目录 [基准章前缀，默认 C1]
输出：每章的句长、对话轮长、数字密度、8 字复读率，以及与基准的偏离。
不判好坏，只报“这一章不像同一本书”。
"""
import glob
import io
import os
import re
import sys

def chapters(d):
    fs = [p for p in glob.glob(os.path.join(d, "正文", "C*.md"))]
    fs.sort(key=lambda p: int(re.search(r"C(\d+)", os.path.basename(p)).group(1)))
    return fs

def metrics(s):
    body = re.sub(r"^\s*#.*$", "", s, flags=re.M)
    sents = [x for x in re.split(r"[。！？\n]+", body) if re.sub(r"[^\u4e00-\u9fa5]", "", x)]
    sl = [len(re.sub(r"[^\u4e00-\u9fa5]", "", x)) for x in sents]
    quotes = [re.sub(r"[^\u4e00-\u9fa5“”]", "", q) for q in re.findall(r"“([^”]*)”", s)]
    quotes = [q for q in quotes if q]
    dl = sum(len(q) for q in quotes) / len(quotes) if quotes else 0
    digits = len(re.findall(r"[0-9]", body))
    han = len(re.findall(r"[\u4e00-\u9fa5]", body))
    grams = set()
    t = re.sub(r"[^\u4e00-\u9fa5]", "", body)
    for i in range(len(t) - 7):
        grams.add(t[i:i + 8])
    return dict(sent=sum(sl) / len(sl) if sl else 0, dlg=dl, digits=digits * 100 / han if han else 0, grams=grams)

def main():
    d = sys.argv[1]
    base_prefix = sys.argv[2] if len(sys.argv) > 2 else "C1"
    files = chapters(d)
    ms = [(os.path.basename(p).split(" ")[0], metrics(io.open(p, encoding="utf-8").read())) for p in files]
    base = [m for k, m in ms if k == base_prefix]
    base_grams = set().union(*[m["grams"] for m in base]) if base else set()
    bs = sum(m["sent"] for m in base) / len(base) if base else 0
    bd = sum(m["dlg"] for m in base) / len(base) if base else 0
    freq = {}
    for k, m in ms:
        for g in m["grams"]:
            freq[g] = freq.get(g, 0) + 1
    print("基准 %s：句长 %.1f 字，对话轮长 %.1f 字" % (base_prefix, bs, bd))
    print("%-4s %7s %7s %8s %8s" % ("章", "句长", "轮长", "数字/百字", "复读%"))
    for k, m in ms:
        rep = (sum(1 for g in m["grams"] if freq.get(g, 0) > 1) / len(m["grams"]) * 100) if m["grams"] else 0
        flag = ""
        if bs and abs(m["sent"] - bs) / bs > 0.2:
            flag += " 句长偏"
        if bd and abs(m["dlg"] - bd) / bd > 0.5:
            flag += " 轮长偏"
        if m["digits"] > 0:
            flag += " 有数字"
        print("%-4s %7.1f %7.1f %8.1f %8.0f%s" % (k, m["sent"], m["dlg"], m["digits"], rep, flag))

if __name__ == "__main__":
    main()
