# -*- coding: utf-8 -*-
"""续写窗口端到端：假接口 → 点开始 → 写两章 → 截图。"""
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
import newbook
import continue_writer as cw
import novel_gui as G
try:
    from PIL import ImageGrab
except ImportError:
    ImageGrab = None

BOOK = os.path.join(tempfile.gettempdir(), "_tmp_contscr")
CFG = os.path.join(_ROOT, ".workbench_gui.json")
CFG_BAK = open(CFG, encoding="utf-8").read() if os.path.exists(CFG) else None
if os.path.isdir(BOOK):
    shutil.rmtree(BOOK)
a = newbook.blank_answer()
a.update({"title": "旧账", "total_chapters": 12, "vol_size": 10, "target_words": 2400,
          "vol1_titles": ["起", "认笔迹", "对页", "缺页", "找人", "对账", "翻案", "收尾", "九", "十"]})
a["protagonist"].update({"name": "周有余", "role": "旧账房", "quirk": "我记一下",
                         "ability": "凭笔迹认人，代价是眼睛越来越坏"})
a["oneliner"] = "一个旧账房替人查三十年前的旧账，查到最后发现欠账的是自己师父"
a["goal"] = "三年内把师父留下的旧账查清，一笔一笔对上人"
newbook.build(BOOK, a)
with open(os.path.join(BOOK, "正文", "C1 起.md"), "w", encoding="utf-8") as f:
    f.write("# C1 起\n\n周有余把账本摊在膝上，先看纸角那道缺口。\n\n" * 30)

SUBJ = ["周有余", "阿灰", "来客", "伙计", "对门掌柜"]
OBJ = ["账本", "凭据", "笔", "茶碗", "算盘", "旧纸", "门栓", "灯笼", "布包"]
ACT = ["翻开", "压住", "挪开", "推过去", "收进袖里", "摊平", "折起", "点亮", "拨了两下"]


def make_text(seed, n_para=40):
    out = []
    for i in range(n_para):
        out.append("%s把%s%s，手上没停。" % (SUBJ[(i + seed) % 5], OBJ[(i * 3 + seed) % 9],
                                          ACT[(i * 5 + seed) % 9]))
        if i == 1:
            out.append("“这一笔我记一下。”%s说。" % SUBJ[(i + seed) % 5])
        else:
            out.append("“这笔数对不上，你自己看。”%s说。" % SUBJ[(i + seed) % 5])
        out.append("屋里静了一会儿，纸页翻动的声音停不下来。")
    return "\n\n".join(out)


class H(BaseHTTPRequestHandler):
    n = 0

    def do_POST(self):
        l = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(l)
        H.n += 1
        txt = make_text(H.n * 11)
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

G.messagebox.showwarning = lambda *a, **k: None
app = G.App(BOOK)
app.update()
w = G.ContinueWin(app)
w.v_url.set("http://127.0.0.1:%d/v1" % srv.server_address[1])
w.v_key.set("k")
w.v_model.set("mock")
w.v_n.set("2")
w.v_retry.set("1")
w.update()
w.start()
t0 = time.time()
while w.running and time.time() - t0 < 90:
    app.update()
    time.sleep(0.1)
app.update()
print("running =", w.running, "，请求次数 =", H.n)
print("正文：", sorted(os.listdir(os.path.join(BOOK, "正文"))))

w.attributes("-topmost", True)
w.update()
time.sleep(0.4)
w.update()
if ImageGrab:
    x, y = w.winfo_rootx(), w.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + w.winfo_width(), y + w.winfo_height())).save(
        os.path.join(_ROOT, "自检截图-续写窗口.png"))
w.attributes("-topmost", False)
w.destroy()
app.destroy()
srv.shutdown()
shutil.rmtree(BOOK, ignore_errors=True)
if CFG_BAK is not None:
    with open(CFG, "w", encoding="utf-8") as f:
        f.write(CFG_BAK)
print("配置已还原，测试书已删")
print("GUI CONT OK")
