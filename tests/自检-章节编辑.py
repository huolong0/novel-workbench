# -*- coding: utf-8 -*-
"""验证章节编辑器：空章保存成文件、二次保存留备份、封版章拦截。"""
import os
import shutil
import tempfile
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE) if os.path.basename(_HERE) == "tests" else _HERE
sys.path.insert(0, _ROOT)
import newbook
import novel_gui as G


# ---- 跑完把配置还原，别把测试书和假密钥留在用户的设置里
import atexit as _ae
_CFG = os.path.join(_ROOT, '.workbench_gui.json')
_BAK = open(_CFG, encoding='utf-8').read() if os.path.exists(_CFG) else None
def _restore_cfg():
    if _BAK is not None:
        open(_CFG, 'w', encoding='utf-8').write(_BAK)
_ae.register(_restore_cfg)

def _wipe_tmp():
    for _d in [v for k, v in list(globals().items()) if k in ('TMP', 'A', 'B') and isinstance(v, str) and '_tmp_' in v]:
        import shutil as _s
        _s.rmtree(_d, ignore_errors=True)
_ae.register(_wipe_tmp)



TMP = os.path.join(tempfile.gettempdir(), "_tmp_editbook")
if os.path.isdir(TMP):
    shutil.rmtree(TMP)
ans = newbook.blank_answer()
ans.update({"title": "试写", "total_chapters": 3, "vol_size": 3, "target_words": 2400,
            "vol1_titles": ["起账", "对页", "收尾"]})
ans["protagonist"]["name"] = "周有余"
newbook.build(TMP, ans)

asks = []
G.messagebox.askyesno = lambda *a, **k: (asks.append(a), True)[1]
G.messagebox.showinfo = lambda *a, **k: None
G.messagebox.showerror = lambda *a, **k: asks.append(("err", a))

app = G.App()
app.book = TMP
app.refresh()
app.update()
print("列表章数 =", len(app.chapters), "，首章 =", app.chapters[0]["key"], app.chapters[0]["title"],
      "，状态 path =", app.chapters[0]["path"])

c1 = app.chapters[0]
ed = G.ChapterEditor(app, c1)
ed.update()
ed.txt.insert("1.0", "# C1 起账\n\n周有余把账本摊在膝上，先看纸角一道缺口。\n")
ed.refresh_stats()
ed.update()
print("编辑器里字数 =", ed.m["hz"].cget("text"))
ed.save()
ed.update()
p = os.path.join(TMP, "正文", "C1 起账.md")
print("生成文件 =", os.path.exists(p), os.path.basename(p) if os.path.exists(p) else "")
assert os.path.exists(p)

ed.txt.insert("end", "他又添了一笔。\n")
ed.save()
bak = os.path.join(TMP, "正文", "_备份")
print("备份目录 =", os.listdir(bak) if os.path.isdir(bak) else "无")
assert os.path.isdir(bak) and os.listdir(bak)
ed.dirty = False
ed.destroy()

app.refresh()
app.update()
c1 = app.chapters[0]
print("刷新后 C1：汉字 =", c1["hanzi"], "，状态 =", app._seal_state(c1)[0])
print("状态行 =", app.lbl_ch_n.cget("text"))
print("编辑记录 =", open(os.path.join(TMP, "流水", "编辑记录.md"), encoding="utf-8").read().strip().splitlines()[-1])

# 造一条封版记录（指纹对齐真实文件），验证改封版章会拦
import csv
import hashlib
fp = hashlib.sha256(open(p, "r", encoding="utf-8").read().encode("utf-8")).hexdigest()[:8]
with open(os.path.join(TMP, "story-bible", "封版表.csv"), "a", encoding="utf-8-sig", newline="") as f:
    csv.writer(f).writerow(["C1", "2026-12-05 10:00", "40", fp, "0", "0", "0",
                            "过", "监工-甲", "流水/监工.md", "abcd1234", "sig"])
app.refresh()
app.update()
c1 = app.chapters[0]
print("封版表判 =", app._seal_state(c1)[0])
ed2 = G.ChapterEditor(app, c1)
ed2.update()
print("编辑器徽章 =", ed2.lbl_seal.cget("text"))
ed2.txt.insert("end", "再改一笔。\n")
ed2.save()
ed2.update()
print("拦截问过 =", len(asks) > 0, "，保存后徽章 =", ed2.lbl_seal.cget("text"))
assert asks
ed2.dirty = False
ed2.destroy()
app.destroy()
print("EDIT TEST OK")
