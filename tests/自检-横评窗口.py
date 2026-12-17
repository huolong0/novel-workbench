# -*- coding: utf-8 -*-
"""横评窗口端到端：三个假模型 → 结果表 → 截图 → 导出报告。"""
import atexit as _ae
import json
import os
import shutil
import tempfile
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE) if os.path.basename(_HERE) == "tests" else _HERE
sys.path.insert(0, _ROOT)

_CFG = os.path.join(_ROOT, ".workbench_gui.json")
_BAK = open(_CFG, encoding="utf-8").read() if os.path.exists(_CFG) else None


def _restore_cfg():
    if _BAK is not None:
        open(_CFG, "w", encoding="utf-8").write(_BAK)


_ae.register(_restore_cfg)

import newbook
import novel_gui as G
try:
    from PIL import ImageGrab
except ImportError:
    ImageGrab = None

BOOK = os.path.join(tempfile.gettempdir(), "_tmp_benchgui")


def _wipe_tmp():
    shutil.rmtree(BOOK, ignore_errors=True)


_ae.register(_wipe_tmp)

if os.path.isdir(BOOK):
    shutil.rmtree(BOOK)
a = newbook.blank_answer()
a.update({"title": "横评窗口", "total_chapters": 12, "vol_size": 10, "target_words": 2400,
          "vol1_titles": ["起", "二", "三", "四", "五", "六", "七", "八", "九", "十"]})
a["protagonist"].update({"name": "周有余", "role": "账房", "quirk": "我记一下",
                         "ability": "凭笔迹认人"})
a["oneliner"] = "一个旧账房替人查旧账，最后把自己查进去"
a["goal"] = "三年内把师父的旧账查清"
newbook.build(BOOK, a)
with open(os.path.join(BOOK, "正文", "C1 起.md"), "w", encoding="utf-8") as f:
    f.write("他把账簿摊在膝上，先看纸角那道缺口。\n\n" * 20)

SUBJ = ["周有余", "阿灰", "来客", "伙计", "对门掌柜"]
OBJ = ["账簿", "账页", "砚台", "毛笔", "纸角", "抽屉", "门槛", "袖口", "布鞋"]
ACT = ["翻开", "压住", "挪开", "推过去", "收进袖里", "摊平", "折起", "点亮", "拨了两下"]
SEED = {}


def make_text(seed, n_para=42, dirty=False):
    lines = ["“这一笔我记一下。”周有余说。"]
    for i in range(n_para):
        s = SUBJ[(i + seed) % 5]
        o = OBJ[(i * 3 + seed) % 9]
        c = ACT[(i * 5 + seed) % 9]
        lines.append("%s把%s%s，手上没停。" % (s, o, c))
        lines.append("“这笔数目对不上，你自己看。”%s说。" % s)
        lines.append("屋里静了一会儿，只有%s那头有响动。" % o)
    if dirty:
        lines.insert(3, "他数了数，一共 123 笔。")
    return "\n\n".join(lines)


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        model = body.get("model", "")
        SEED[model] = SEED.get(model, 0) + 1
        seed = SEED[model] * 17
        if model == "稳的":
            txt = make_text(seed)
        elif model == "爱报数":
            txt = make_text(seed, dirty=True)
        else:
            txt = make_text(seed, n_para=9)
        b = json.dumps({"choices": [{"message": {"content": txt}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *x):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/v1" % srv.server_address[1]

G.messagebox.showwarning = lambda *a, **k: None
G.messagebox.showinfo = lambda *a, **k: None

app = G.App(BOOK)
app.update()
w = G.BenchWin(app)
w.update()
w.txt_models.delete("1.0", "end")
w.txt_models.insert("1.0", "甲|%s|k|稳的\n乙|%s|k|爱报数\n丙|%s|k|太短" % (url, url, url))
w.v_key.set("C2")
w.v_retry.set("1")
w.update()
w.start()
t0 = time.time()
while w.running and time.time() - t0 < 120:
    app.update()
    time.sleep(0.1)
app.update()

print("结果行数：", len(w.rows))
for r in w.rows:
    print("  %-3s 一遍过=%-5s 遍数=%d 汉字=%d 机检=%s 卡在=%s" % (
        r["label"], r["first_ok"], r["n"], r["hanzi"], r["verdict"],
        r["probs"][0] if r["probs"] else "—"))
assert len(w.rows) == 3, "三个模型该有三行"
assert any(r["first_ok"] for r in w.rows), "甲该一遍过"

# 存报告
w.save_report()
saved = [f for f in os.listdir(os.path.join(BOOK, "流水")) if f.startswith("横评-")]
print("报告：", saved)
assert saved, "报告没落盘"

w.nb.select(0)
w.attributes("-topmost", True)
w.update()
time.sleep(0.5)
w.update()
if ImageGrab:
    x, y = w.winfo_rootx(), w.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + w.winfo_width(), y + w.winfo_height())).save(
        os.path.join(_ROOT, "自检截图-横评.png"))
# 再看一版正文
w.tree.selection_set(w.tree.get_children()[0])
w.show_text()
app.update()
time.sleep(0.4)
app.update()
top = [c for c in w.winfo_children() if isinstance(c, G.tk.Toplevel) and c is not w]
if top:
    tw = top[-1]
    tw.attributes("-topmost", True)
    tw.update()
    time.sleep(0.3)
    tw.update()
    if ImageGrab:
        bx, by = tw.winfo_rootx(), tw.winfo_rooty()
        ImageGrab.grab(bbox=(bx, by, bx + tw.winfo_width(), by + tw.winfo_height())).save(
            os.path.join(_ROOT, "自检截图-横评正文.png"))
    tw.destroy()
w.attributes("-topmost", False)
w.destroy()
app.destroy()
srv.shutdown()
print("BENCH GUI OK")
