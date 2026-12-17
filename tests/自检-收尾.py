# -*- coding: utf-8 -*-
"""收尾验证：长路径截断、数字校验、关窗拦住没存的编辑器。"""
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


TMP = os.path.join(tempfile.gettempdir(), "_tmp_polish_这是一个很长很长很长很长很长很长的目录名字用来测顶栏会不会被挤坏")
if os.path.isdir(TMP):
    shutil.rmtree(TMP)
ans = newbook.blank_answer()
ans.update({"title": "长名测试", "total_chapters": 3, "vol_size": 3, "target_words": 2400})
ans["protagonist"]["name"] = "某人"
newbook.build(TMP, ans)
with open(os.path.join(TMP, "正文", "C1 起.md"), "w", encoding="utf-8") as f:
    f.write("# C1 起\n\n他坐下来。\n")

p = G.App._short_path(TMP)
print("原长 =", len(TMP), "→ 截后 =", len(p), "：", p)
assert len(p) < len(TMP)

calls = []
G.messagebox.askyesnocancel = lambda *a, **k: (calls.append(a), None)[1]  # 取消
G.messagebox.showwarning = lambda *a, **k: calls.append(("warn", a))
G.messagebox.showinfo = lambda *a, **k: None

app = G.App(TMP)
app.update()
app.destroy = lambda: calls.append(("destroyed",))
ed = G.ChapterEditor(app, app.chapters[0])
ed.update()
ed.txt.insert("end", "又添一句。\n")
ed.dirty = True
app._on_close()
print("关窗时问过：", len(calls) > 0, "，窗口被销毁：", ("destroyed" in [c[0] for c in calls]))
assert calls and ("destroyed" not in [c[0] for c in calls])
ed.destroy()

app2 = G.App(TMP)
app2.update()
wiz = G.NewBookWizard(app2)
wiz.v["title"].set("x")
wiz.t_rules.insert("1.0", "规则")
wiz.t_titles.insert("1.0", "一")
wiz.v["total_chapters"].set("十二")
wiz.update()
n0 = len(calls)
wiz.generate()
print("非数字章数被拦：", len(calls) > n0, calls[-1])
assert len(calls) > n0
wiz.v["total_chapters"].set("12")
wiz.v["min_hanzi"].set("3000")
wiz.v["target_words"].set("2400")
n0 = len(calls)
wiz.generate()
print("下限大于目标被拦：", len(calls) > n0, calls[-1])
assert len(calls) > n0
wiz.destroy()
app2.destroy()
shutil.rmtree(TMP, ignore_errors=True)
print("POLISH OK")
