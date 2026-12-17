# -*- coding: utf-8 -*-
"""验证「新建一本书」整条链路：问卷 → 生成 → 切换 → 解析。"""
import os
import shutil
import tempfile
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE) if os.path.basename(_HERE) == "tests" else _HERE
sys.path.insert(0, _ROOT)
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



TMP = os.path.join(tempfile.gettempdir(), "_tmp_newbook2")
if os.path.isdir(TMP):
    shutil.rmtree(TMP)

msgs = []
G.messagebox.showinfo = lambda *a, **k: msgs.append(("info", a))
G.messagebox.showwarning = lambda *a, **k: msgs.append(("warn", a))
G.messagebox.showerror = lambda *a, **k: msgs.append(("err", a))

app = G.App()
app.update()
old_book = app.book

wiz = G.NewBookWizard(app)
wiz.v["title"].set("旧账")
wiz.v["genre"].set("市井悬疑")
wiz.v["oneliner"].set("一个旧账房替人查三十年前的旧账")
wiz.v["goal"].set("三年内把旧账查清")
wiz.v["emotion"].set("亏欠能还")
wiz.v["pname"].set("周有余")
wiz.v["p_age"].set("五十二")
wiz.v["p_role"].set("旧账房")
wiz.v["p_ability"].set("凭笔迹认人，代价是眼坏")
wiz.v["p_quirk"].set("我记一下")
wiz.v["total_chapters"].set("24")
wiz.v["vol_size"].set("12")
wiz.v["vol1_arc"].set("第一卷把第一笔旧账翻出来")
wiz.t_rules.delete("1.0", "end")
wiz.t_rules.insert("1.0", "被赖账先记下来\n被求先要凭据")
wiz.t_titles.delete("1.0", "end")
wiz.t_titles.insert("1.0", "起账\n认笔迹\n对页")
wiz.var_dir.set(TMP)
wiz.update()
wiz.generate()
wiz.update()

print("消息：", msgs)
assert os.path.exists(os.path.join(TMP, "story-bible", "宪法.md"))
assert os.path.exists(os.path.join(TMP, "story-bible", "场景卡.md"))
print("当前书已切换：", app.book)
assert app.book == os.path.abspath(TMP)

out = subprocess.run([sys.executable, "workbench.py", "plan", TMP], cwd=_ROOT,
                     capture_output=True, text=True, encoding="utf-8")
print(out.stdout.strip()[-400:])
assert "C24" in out.stdout and "C25" not in out.stdout
print("章卡解析：24 章 OK")

# 顺手验证一次重复书名会被拦
wiz2 = G.NewBookWizard(app)
wiz2.v["title"].set("旧账")
wiz2.t_rules.insert("1.0", "x")
wiz2.t_titles.insert("1.0", "a")
wiz2.var_dir.set(TMP)
wiz2.update()
wiz2.generate()
print("重名拦截：", msgs[-1])
wiz2.destroy()

# 编辑器打开新书的空章（不该崩）
app.refresh()
app.update()
if app.chapters:
    ed = G.ChapterEditor(app, app.chapters[0])
    ed.update()
    ed.dirty = False
    ed.destroy()
    print("空章编辑器 OK")
else:
    print("新书还没有正文文件，编辑器入口由列表点击创建（不预生成正文）")

app.book = old_book
app.refresh()
app.destroy()
print("GENERATE TEST OK")
