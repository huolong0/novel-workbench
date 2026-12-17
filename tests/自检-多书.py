# -*- coding: utf-8 -*-
"""多书：书库切换、书单记忆、单书窗口互不干扰。"""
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



A = os.path.join(tempfile.gettempdir(), "_tmp_bookA")
B = os.path.join(tempfile.gettempdir(), "_tmp_bookB")
for d in (A, B):
    if os.path.isdir(d):
        shutil.rmtree(d)

for d, name, n in ((A, "甲书", 6), (B, "乙书", 4)):
    ans = newbook.blank_answer()
    ans.update({"title": name, "total_chapters": n, "vol_size": n, "target_words": 2400})
    ans["protagonist"]["name"] = "某某"
    newbook.build(d, ans)
    with open(os.path.join(d, "正文", "C1 起.md"), "w", encoding="utf-8") as f:
        f.write("# C1 起\n\n" + "他把账本摊开。\n" * 40)

G.messagebox.askokcancel = lambda *a, **k: True
G.messagebox.showinfo = lambda *a, **k: None

app = G.App(A)
app.update()
print("窗口标题 =", app.title())
print("书库 =", app.cmb_lib.cget("values"))
print("当前书 =", G.book_label(app.book), "，章数 =", len(app.chapters))

app.switch_book(B)
app.update()
print("切换后 =", G.book_label(app.book), "，章数 =", len(app.chapters), "，标题 =", app.title())
print("书库 =", app.cmb_lib.cget("values"))

app.switch_book(A)
app.update()
print("切回 =", G.book_label(app.book), "，章数 =", len(app.chapters))

cfg = G.load_cfg()
print("配置 books =", [G.book_label(x) for x in cfg["books"]], "，book =", G.book_label(cfg["book"]))

# 两个 App 实例模拟两个窗口（同进程，仅验证互不干扰）
app2 = G.App(B)
app2.update()
print("第二窗口 =", G.book_label(app2.book), "，章数 =", len(app2.chapters))
app.refresh()
app2.refresh()
print("各自刷新后 =", G.book_label(app.book), len(app.chapters), "/",
      G.book_label(app2.book), len(app2.chapters))
assert G.book_title(app.book) == "甲书" and G.book_title(app2.book) == "乙书"

app2.destroy()
app.destroy()
print("MULTIBOOK OK")
