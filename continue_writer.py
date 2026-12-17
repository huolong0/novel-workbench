#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""章节续写引擎：按卷逐章写，写完机检，不过就带问题重写一次。

模型走 OpenAI 兼容接口（豆包方舟 / DeepSeek / 通义 / Kimi 都行），
谁用软件谁自己填 base_url + key + 模型名，密钥只存本机配置。

命令行：
  python continue_writer.py <书目录>                    # 从第一个未写章开始，写 10 章
  python continue_writer.py <书目录> --n 3 --from C241
  python continue_writer.py <书目录> --dry              # 只打印将要写哪几章和首章提示词
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paths

CFG = paths.CONFIG
CN_RE = re.compile(r"[\u4e00-\u9fff]")


# ---------------------------------------------------------------- 配置
def load_cfg():
    try:
        with open(CFG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(d):
    try:
        with open(CFG, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def api_cfg():
    c = load_cfg().get("api") or {}
    return {
        "base_url": c.get("base_url") or "",
        "api_key": c.get("api_key") or "",
        "model": c.get("model") or "",
        "temperature": float(c.get("temperature") or 0.85),
        "timeout": int(c.get("timeout") or 300),
    }


def set_api_cfg(base_url, api_key, model, temperature=0.85, timeout=300):
    c = load_cfg()
    c["api"] = {"base_url": base_url.strip(), "api_key": api_key.strip(),
                "model": model.strip(), "temperature": temperature, "timeout": timeout}
    save_cfg(c)


# ---------------------------------------------------------------- 读料
def read(p, n=None):
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            t = f.read()
        return t[:n] if n else t
    except Exception:
        return ""


def scan_plan(book):
    """场景卡规划：[(key, 章名, 目标字数)]，按序。"""
    p = os.path.join(book, "story-bible", "场景卡.md")
    out = []
    if not os.path.exists(p):
        return out
    text = read(p)
    for m in re.finditer(r"^##\s+([CS]?)(\d+)\s*([^（(\n]*?)（约?\s*(\d+)\s*字）", text, re.M):
        key = "%s%d" % (m.group(1) or "C", int(m.group(2)))
        out.append((key, m.group(3).strip(), int(m.group(4))))
    return out


def scan_written(book):
    d = os.path.join(book, "正文")
    got = {}
    if not os.path.isdir(d):
        return got
    for name in os.listdir(d):
        m = re.match(r"^([CS])(\d+)\s*(.*?)\.md$", name)
        if m:
            got["%s%d" % (m.group(1), int(m.group(2)))] = os.path.join(d, name)
    return got


def card_fields(book, key):
    p = os.path.join(book, "story-bible", "场景卡.md")
    text = read(p)
    for b in re.split(r"^##\s+", text, flags=re.M)[1:]:
        head = b.splitlines()[0]
        if not re.match(r"^%s(\s|（|\()" % re.escape(key), head):
            continue
        f = {}
        for line in b.splitlines():
            m = re.match(r"\|\s*([^|]+?)\s*\|\s*([^|]*)\|", line)
            if m and m.group(1) not in ("字段", "---"):
                f[m.group(1).strip()] = m.group(2).strip()
        return f
    return {}


def tail_text(path, chars=700):
    """上一章最后几段，够接得上就行。"""
    t = read(path)
    t = re.sub(r"^#.*$", "", t, flags=re.M).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    keep, total = [], 0
    for p in reversed(paras[-12:]):
        keep.insert(0, p)
        total += len(p)
        if total >= chars:
            break
    return "\n\n".join(keep)


def min_hanzi(book, target):
    """风格规格里写了汉字下限就用它，没写按目标字数八成取。"""
    p = os.path.join(book, "story-bible", "风格规格.md")
    m = re.search(r"汉字下限\s*\|\s*(\d+)", read(p))
    return int(m.group(1)) if m else int(target * 0.77)


def _section(text, names):
    for name in names:
        m = re.search(r"^##\s*%s[^\n]*\n(.*?)(?=^##\s|\Z)" % name, text, re.S | re.M)
        if m:
            return m.group(1).strip()
    return ""


def readiness(book, key):
    """能开写吗：(能不能写, 一句话说明)。只认两样：一句话故事、主角目标。"""
    const = read(os.path.join(book, "story-bible", "宪法.md"))
    if not const.strip():
        return False, "没有 story-bible/宪法.md，这本书还没开机。"
    miss = []
    if not _section(const, ["一句话故事"]) or "（待填" in _section(const, ["一句话故事"]):
        miss.append("一句话故事")
    if not _section(const, ["主角目标"]) or "（待填" in _section(const, ["主角目标"]):
        miss.append("主角目标")
    if miss:
        return False, "宪法里的「%s」还空着。先填了再写，不然模型没有主线可依。" % "、".join(miss)
    card = card_fields(book, key)
    empty = [k for k in ("推进点", "章末钩子") if not (card.get(k) or "").strip()]
    if len(empty) == 2:
        return True, "注意：%s 的章卡还空着，模型会自己编推进点。建议先填场景卡。" % key
    return True, ""


# ---------------------------------------------------------------- 提示词
SYS = ("你是长篇小说的写手。只输出这一章的正文，不加标题、不加解释、不写作者的话、不用代码块。"
       "写不成的地方宁可略过，也不要另起一段总结。")


def build_messages(book, key, name, target, prev_path=None, problems=None, extra_tail=0):
    bible = os.path.join(book, "story-bible")
    const = read(os.path.join(bible, "宪法.md"))
    const = re.sub(r"\n{3,}", "\n\n", const)[:1800]
    cast = read(os.path.join(bible, "人物卡.md"))[:1500]
    style = read(os.path.join(bible, "风格规格.md"))[:900]
    card = card_fields(book, key)
    fs = read(os.path.join(bible, "伏笔表.csv"))
    open_fs = []
    for line in fs.splitlines()[1:]:
        cols = line.split(",")
        if len(cols) >= 6 and cols[5].strip() not in ("已收", ""):
            open_fs.append("%s（%s，指向 %s）" % (cols[0], (cols[2] or "").strip(), (cols[3] or "").strip()))
    open_fs = "；".join(open_fs[:6]) or "无"

    parts = []
    parts.append("【本书宪法】\n" + const)
    parts.append("【人物与语言指纹】\n" + cast)
    parts.append("【文风硬线】\n" + style)
    parts.append("【本章卡 %s %s】\n" % (key, name) + "\n".join(
        "%s：%s" % (k, card.get(k, "") or "（空着，你自己定，但不要偏离主线）")
        for k in ("推进点", "障碍", "转折", "信息增量", "人物变化", "章末钩子", "伏笔")))
    parts.append("【在途伏笔】\n" + open_fs)
    if prev_path and os.path.exists(prev_path):
        t = tail_text(prev_path, 700 + extra_tail)
        parts.append("【上一章结尾，接上它】\n" + t)
    parts.append("【这一章的写法】\n"
                 "- 正文 %d 字上下，汉字不少于 %d。\n"
                 "- 单句平均不超过 11 字，多用短句；对话占两成到四成。\n"
                 "- 正文里不出现阿拉伯数字，数字用汉字写。\n"
                 "- 第二段不写静态报景（风、光、影子、声音都算）。\n"
                 "- 至少三处人物手上的实在动作，别整段空对空。\n"
                 "- 人名、称谓、口癖与人物卡一致，口癖逐字用；但整章只出现一两次，别每段都来一句。\n"
                 "- 不要写「他心想」「这一刻他明白了」这类替读者下结论的句子。\n"
                 "- 只输出正文段落，段落之间空一行。" % (target, min_hanzi(book, target)))
    if problems:
        parts.append("【上一版被打回的地方，这一版逐条改掉】\n" + problems)
    return [{"role": "system", "content": SYS},
            {"role": "user", "content": "\n\n".join(parts)}]


# ---------------------------------------------------------------- 调模型
def call_api(messages, cfg=None, max_tokens=6000):
    cfg = cfg or api_cfg()
    base = (cfg["base_url"] or "").rstrip("/")
    if not base:
        raise RuntimeError("还没填 API 地址。点「接口设置」填 base_url、key、模型名。")
    if not cfg["api_key"]:
        raise RuntimeError("还没填 API key。")
    if not cfg["model"]:
        raise RuntimeError("还没填模型名。")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {"model": cfg["model"], "messages": messages,
               "temperature": cfg["temperature"], "max_tokens": max_tokens}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=cfg["timeout"]) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            pass
        raise RuntimeError("接口返回 %s：%s" % (e.code, body or e.reason))
    except urllib.error.URLError as e:
        raise RuntimeError("连不上接口：%s" % e.reason)
    try:
        return data["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError("返回里没有正文：%s" % str(data)[:300])


# ---------------------------------------------------------------- 清洗
def clean(text, key, name):
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # 1) 删掉独立的代码围栏行（模型爱整段套 ``` 或 ```markdown）
    t = re.sub(r"^[ \t]*```[a-zA-Z]*[ \t]*$", "", t, flags=re.M)
    lines = t.split("\n")
    # 2) 跳过开头的空行和 markdown 标题行（最多三行）
    k = 0
    while k < len(lines) and k < 3:
        s = lines[k].strip()
        if not s or s.startswith("#"):
            k += 1
            continue
        break
    lines = lines[k:]
    # 3) 只删一行开场白，正文里的「以下是」不动
    if lines:
        head = lines[0].strip()
        if len(head) <= 32 and re.match(
                r"^(以下是|下面是|正文[:：]|第[\d一二三四五六七八九十百]+章[ 　]|%s[ 　：:])" % re.escape(key), head):
            lines = lines[1:]
    t = "\n".join(lines).strip()
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"[ \t]+\n", "\n", t)
    return "# %s %s\n\n%s\n" % (key, name, t)


def zh_count(t):
    return len(CN_RE.findall(t))


# ---------------------------------------------------------------- 机检
def run_tool(args, timeout=600):
    try:
        p = subprocess.run(paths.script_cmd(args[0]) + list(args[1:]),
                           cwd=paths.RES_DIR, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return -1, str(e)


def check_chapter(book, key):
    """返回 (是否过, 问题清单文本, 原始输出)。"""
    code, out = run_tool(["workbench.py", "check", book, key])
    m = re.search(r"机检：(\S+)（A (\d+)，B (\d+)", out)
    if not m:
        return True, "", out
    a, b = int(m.group(2)), int(m.group(3))
    probs = []
    for line in out.splitlines():
        s = line.strip()
        if re.match(r"^[AB]\s*·", s):
            probs.append(s)
    return (a == 0 and b == 0), "\n".join(probs[:8]), out


def check_dup(book, key):
    m = re.match(r"([CS])(\d+)", key)
    if not m:
        return True, ""
    p, n = m.group(1), int(m.group(2))
    start = max(1, n - 9)
    code, out = run_tool(["workbench.py", "dup", book, "%s%d-%s%d" % (p, start, p, n)])
    hit = re.search(r"\[卷内\][^\n]*?(\d+)\s*处", out)
    if hit and int(hit.group(1)) > 0:
        lines = [l.strip() for l in out.splitlines() if "→" in l]
        return False, "查重：" + "；".join(lines[:4])
    return True, ""


# ---------------------------------------------------------------- 续写
def pick_chapters(book, start=None, n=10):
    plan = scan_plan(book)
    written = scan_written(book)
    todo = [c for c in plan if c[0] not in written]
    if start:
        m = re.match(r"([CS])(\d+)", start)
        if m:
            cur = (m.group(1), int(m.group(2)))
            todo = [c for c in todo if (c[0][0], int(c[0][1:])) >= cur]
    return todo[:n]


def prev_of(book, key):
    written = scan_written(book)
    m = re.match(r"([CS])(\d+)", key)
    if not m:
        return None
    p, n = m.group(1), int(m.group(2))
    for i in range(n - 1, 0, -1):
        k = "%s%d" % (p, i)
        if k in written:
            return written[k]
    return None


def write_one(book, key, name, target, cfg=None, retry=1, log=print, stop=None):
    """写一章。返回 (ok, 说明)。已存在绝不覆盖。"""
    path = os.path.join(book, "正文", "%s %s.md" % (key, name)) if name else os.path.join(book, "正文", "%s.md" % key)
    if os.path.exists(path):
        return False, "%s 已经有正文，不覆盖。" % key
    prev = prev_of(book, key)
    problems = None
    for attempt in range(retry + 1):
        if stop and stop.is_set():
            return False, "已中止"
        msgs = build_messages(book, key, name, target, prev, problems)
        t0 = time.time()
        log("  → 请求模型（第 %d 次，%s，目标 %d 字）" % (attempt + 1, cfg["model"] if cfg else "", target))
        try:
            raw = call_api(msgs, cfg, max_tokens=max(3000, int(target * 3)))
        except Exception as e:
            return False, "调用失败：%s" % e
        body = clean(raw, key, name)
        hz = zh_count(body)
        log("  ← 收到 %d 汉字，耗时 %.0f 秒" % (hz, time.time() - t0))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        ok1, probs, _ = check_chapter(book, key)
        ok2, dupmsg = check_dup(book, key)
        if ok1 and ok2:
            return True, "%d 汉字，机检过" % hz
        problems = "\n".join([x for x in (probs, dupmsg) if x])
        log("  × 没过：%s" % problems.replace("\n", " / ")[:160])
        if attempt < retry:
            log("  · 带问题重写这一章")
    # 重试耗尽：不达标的不留在正文里，挪到 正文/_未过/ 留着看
    try:
        bad = os.path.join(book, "正文", "_未过")
        os.makedirs(bad, exist_ok=True)
        dst = os.path.join(bad, os.path.basename(path))
        if os.path.exists(dst):
            os.remove(dst)
        os.replace(path, dst)
        tail = "草稿已挪到 正文/_未过/"
    except Exception:
        tail = "草稿留在正文里，需要人工过一遍"
    return False, "重写 %d 次仍未过，%s" % (retry, tail)


def run(book, start=None, n=10, retry=1, log=print, stop=None, on_done=None):
    cfg = api_cfg()
    todo = pick_chapters(book, start, n)
    if not todo:
        log("没有待写的章了——场景卡里规划的都写完，或者场景卡是空的。")
        return []
    ok, why = readiness(book, todo[0][0])
    if not ok:
        log("不能开写：" + why)
        return []
    if why:
        log(why)
    log("本次要写 %d 章：%s" % (len(todo), "、".join(c[0] for c in todo)))
    results = []
    for key, name, target in todo:
        if stop and stop.is_set():
            log("已中止。")
            break
        log("\n=== 写 %s %s（目标 %d 字）===" % (key, name or "（未命名）", target))
        ok, msg = write_one(book, key, name, target, cfg, retry, log, stop)
        results.append((key, ok, msg))
        log(("  ✓ %s：%s" % (key, msg)) if ok else ("  ✗ %s：%s" % (key, msg)))
        if not ok and "不覆盖" not in msg:
            log("  停下，免得连着一串写坏。")
            break
    if on_done:
        on_done(results)
    return results


def main():
    import argparse
    import threading
    ap = argparse.ArgumentParser()
    ap.add_argument("book")
    ap.add_argument("--from", dest="start")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--retry", type=int, default=1)
    ap.add_argument("--dry", action="store_true")
    x = ap.parse_args()
    todo = pick_chapters(x.book, x.start, x.n)
    if x.dry:
        print("待写：", "、".join(c[0] for c in todo) or "无")
        if todo:
            k, name, target = todo[0]
            msgs = build_messages(x.book, k, name, target, prev_of(x.book, k))
            print("\n--- 首章提示词 ---\n")
            print(msgs[1]["content"])
        return 0
    run(x.book, x.start, x.n, x.retry, print, threading.Event())
    return 0


if __name__ == "__main__":
    sys.exit(main())
