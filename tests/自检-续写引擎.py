# -*- coding: utf-8 -*-
"""续写链路：本地假接口 → 写两章 → 机检 → 返修 → 不覆盖。"""
import json
import os
import shutil
import tempfile
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE) if os.path.basename(_HERE) == "tests" else _HERE
sys.path.insert(0, _ROOT)
import newbook
import continue_writer as W


# ---- 跑完把配置还原，别把测试书和假密钥留在用户的设置里
import atexit as _ae
_CFG = os.path.join(_ROOT, '.workbench_gui.json')
_BAK = open(_CFG, encoding='utf-8').read() if os.path.exists(_CFG) else None
def _restore_cfg():
    if _BAK is not None:
        open(_CFG, 'w', encoding='utf-8').write(_BAK)
_ae.register(_restore_cfg)


BOOK = os.path.join(tempfile.gettempdir(), "_tmp_cont")
if os.path.isdir(BOOK):
    shutil.rmtree(BOOK)
a = newbook.blank_answer()
a.update({"title": "续写测试", "total_chapters": 12, "vol_size": 10, "target_words": 2400,
          "vol1_titles": ["起", "二", "三", "四", "五", "六", "七", "八", "九", "十"]})
a["protagonist"].update({"name": "周有余", "role": "账房", "quirk": "我记一下",
                         "ability": "凭笔迹认人"})
a["oneliner"] = "一个旧账房替人查旧账，最后把自己查进去"
a["goal"] = "三年内把师父的旧账查清"
newbook.build(BOOK, a)
with open(os.path.join(BOOK, "正文", "C1 起.md"), "w", encoding="utf-8") as f:
    f.write("# C1 起\n\n" + "他把账本摊在膝上，先看纸角那道缺口。\n\n" * 20)

SUBJ = ["周有余", "阿灰", "来客", "伙计", "对门掌柜"]
OBJ = ["账本", "凭据", "笔", "茶碗", "算盘", "旧纸", "门栓", "灯笼", "布包"]
ACT = ["翻开", "压住", "挪开", "推过去", "收进袖里", "摊平", "折起", "点亮", "拨了两下"]


def make_text(seed, n_para=42, dirty=False):
    lines = []
    for i in range(n_para):
        s = SUBJ[(i + seed) % len(SUBJ)]
        o = OBJ[(i * 3 + seed) % len(OBJ)]
        c = ACT[(i * 5 + seed) % len(ACT)]
        lines.append("%s把%s%s，手上没停。" % (s, o, c))
        if i == 1:
            lines.append("“这一笔我记一下，别到时候说不清。”%s说。" % s)
        else:
            lines.append("“这笔数目对不上，你自己看。”%s说。" % s)
        lines.append("屋里静了一会儿，只有纸页翻动的声音。")
    if dirty:
        lines.insert(3, "他数了数，一共 123 笔。")
    return "\n\n".join(lines)


class H(BaseHTTPRequestHandler):
    calls = 0

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        msgs = body.get("messages") or []
        user = msgs[-1]["content"] if msgs else ""
        H.calls += 1
        # 第一次给带阿拉伯数字的（该被打回），之后给干净的
        dirty = (H.calls == 1)
        txt = make_text(H.calls * 7, dirty=dirty)
        out = json.dumps({"choices": [{"message": {"content": txt}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
W.set_api_cfg("http://127.0.0.1:%d/v1" % port, "test-key", "mock-model")

logs = []
res = W.run(BOOK, n=2, retry=1, log=logs.append)
print("\n".join(logs))
print("\n结果：", res)

files = sorted(os.listdir(os.path.join(BOOK, "正文")))
print("正文目录：", files)
print("未过目录：", sorted(os.listdir(os.path.join(BOOK, "正文", "_未过"))))
assert any(f.startswith("C2") for f in files), "没写出 C2"
assert not any(f.startswith("C3") for f in files), "C3 没过，不该留在正文"
assert any(f.startswith("C3") for f in os.listdir(os.path.join(BOOK, "正文", "_未过"))), "C3 草稿没挪走"
assert H.calls >= 3, "没触发返修（第一次应当被打回）"

# 已经写过的章不再进待写队列
todo = [c[0] for c in W.pick_chapters(BOOK, n=10)]
print("待写队列：", todo)
assert "C2" not in todo, "写过的章不该再排进来"

srv.shutdown()
shutil.rmtree(BOOK, ignore_errors=True)
print("CONT OK")
