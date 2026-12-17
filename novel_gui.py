#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小说防崩工作台 · 桌面版 v0.3

三件事：看断点与统计、跑机检、开新书与手改章节。
v0.2 加了新建书向导与内置编辑器；v0.3 加了续写（自填 OpenAI 兼容接口，一次一卷）。
封版章仍可改，但保存前会拦一道，说明签名将失效。
启动：双击 启动工作台.bat，或 pythonw novel_gui.py
"""
import csv
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import newbook
import continue_writer as cw
import model_bench as mbench

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import paths

CONFIG = paths.CONFIG
# 一律从空白起步：打开后自己选书目录，或新建一本。不预设任何本机路径。
DEFAULT_BOOK = ""

BG = "#f4f1ea"
CARD = "#fffdf8"
INK = "#2a2724"
MUTED = "#8b8279"
GREEN = "#1e6b57"
ORANGE = "#b4552d"
LINE = "#ddd5c8"
FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)
FONT_B = ("Microsoft YaHei UI", 11, "bold")
FONT_XL = ("Microsoft YaHei UI", 20, "bold")

CH_RE = re.compile(r"^([CS])(\d+)\s*(.*?)\.md$")
CN_RE = re.compile(r"[\u4e00-\u9fff]")


PY = paths.interp()
PYW = paths.win_interp()


# ---------------------------------------------------------------- 数据层
def load_cfg():
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(d):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


BOOKS_MAX = 8


def book_label(p):
    p = str(p or "").rstrip("\\/")
    return os.path.basename(p) or p


_TITLE_CACHE = {}


def book_title(book):
    """给界面看的书名：先认开机单里的《书名》，没有就用文件夹名。"""
    b = os.path.abspath(book)
    if b in _TITLE_CACHE:
        return _TITLE_CACHE[b]
    t = ""
    p = os.path.join(b, "新书开机单.md")
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^#\s*开机单\s*·\s*《(.+?)》", line.strip())
                if m:
                    t = m.group(1).strip()
                    break
    except Exception:
        pass
    if not t:
        t = book_label(b)
    _TITLE_CACHE[b] = t
    return t


def load_books():
    """返回 (书单, 当前书)。书单只留还存在的目录。"""
    cfg = load_cfg()
    books = []
    for b in (cfg.get("books") or []):
        if isinstance(b, str) and os.path.isdir(b) and b not in books:
            books.append(b)
    cur = cfg.get("book")
    if isinstance(cur, str) and os.path.isdir(cur) and cur not in books:
        books.insert(0, cur)
    if not books and os.path.isdir(DEFAULT_BOOK):
        books = [DEFAULT_BOOK]
    cur = cur if cur in books else (books[0] if books else "")
    return books, cur


def remember_book(book):
    """把这本书顶到书单最前，并记为当前书。"""
    if not book or not os.path.isdir(book):
        return []
    book = os.path.abspath(book)
    cfg = load_cfg()
    books = [b for b in (cfg.get("books") or []) if isinstance(b, str) and os.path.isdir(b)]
    if book in books:
        books.remove(book)
    books.insert(0, book)
    books = books[:BOOKS_MAX]
    cfg["books"] = books
    cfg["book"] = book
    save_cfg(cfg)
    return books


def read_state(book):
    p = os.path.join(book, "流水", "产线状态.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("vol", None)
    d.setdefault("stage", None)
    d.setdefault("next", "")
    d.setdefault("done", [])
    d.setdefault("updated", 0)
    return d


def read_seals(book):
    p = os.path.join(book, "story-bible", "封版表.csv")
    rows = {}
    if not os.path.exists(p):
        return rows
    try:
        with open(p, "r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = (r.get("章") or "").strip()
                if k:
                    rows[k] = r
    except Exception:
        pass
    return rows


def scan_chapters(book):
    d = os.path.join(book, "正文")
    out = []
    if not os.path.isdir(d):
        return out
    for name in os.listdir(d):
        m = CH_RE.match(name)
        if not m:
            continue
        prefix = m.group(1)
        num = int(m.group(2))
        title = m.group(3).strip()
        path = os.path.join(d, name)
        fp = ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            fp = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        except Exception:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception:
                text = ""
        hanzi = len(CN_RE.findall(text))
        chars = len(re.sub(r"\s", "", text))
        try:
            mt = os.path.getmtime(path)
        except Exception:
            mt = 0
        out.append(dict(num=num, title=title, path=path, hanzi=hanzi,
                        chars=chars, mtime=mt, key="%s%d" % (prefix, num), fp=fp))
    out.sort(key=lambda x: (x["key"][0], x["num"]))
    return out


def key_order(k):
    m = re.match(r"([CS]?)(\d+)", str(k))
    return (m.group(1) + "%08d" % int(m.group(2))) if m else str(k)


def scan_plan(book):
    """从场景卡读全书章节规划：{key: (章名, 目标字数)}。没写的章也在里面。"""
    p = os.path.join(book, "story-bible", "场景卡.md")
    out = {}
    if not os.path.exists(p):
        return out
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        return out
    for m in re.finditer(r"^##\s+([CS]?)(\d+)\s*([^（(\n]*?)（约?\s*(\d+)\s*字）", text, re.M):
        prefix = m.group(1) or "C"
        key = "%s%d" % (prefix, int(m.group(2)))
        out[key] = (m.group(3).strip(), int(m.group(4)))
    return out


def fmt_ts(ts):
    if not ts:
        return "从未"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def human_age(ts):
    if not ts:
        return "-"
    sec = max(0, time.time() - ts)
    if sec < 3600:
        return "%.0f 分钟" % (sec / 60)
    if sec < 86400:
        return "%.1f 小时" % (sec / 3600)
    return "%.1f 天" % (sec / 86400)


# ---------------------------------------------------------------- 界面
class App(tk.Tk):
    def __init__(self, book=None, win_pos=None):
        super().__init__()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = min(1240, sw - 20)
        h = min(700, sh - 96)
        x, y = (max(4, (sw - w) // 2), 12) if not win_pos else win_pos
        self.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.minsize(1000, 620)
        self.configure(bg=BG)
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        books, cur = load_books()
        self.books = books
        self.book = ""
        if book and os.path.isdir(book):
            self.book = os.path.abspath(book)
            self.books = remember_book(self.book) or self.books
        elif cur:
            self.book = cur

        self.chapters = []
        self.written = []
        self.seals = {}
        self.state = {}
        self.proc = None
        self.q = queue.Queue()
        self.running = False

        self._style()
        self._build()
        self._update_title()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.refresh()

    def _on_close(self):
        # 先保住编辑器里没存的东西，再关
        for w in self.winfo_children():
            if isinstance(w, ChapterEditor) and w.dirty:
                r = messagebox.askyesnocancel(
                    "还有没存的章", "%s 改了没存，关掉就丢。\n\n先存这一章吗？" % w.key)
                if r is None:
                    return
                if r:
                    w.save()
                    if w.dirty:
                        return
        try:
            if self.proc:
                self.proc.kill()
        except Exception:
            pass
        self.destroy()

    # 主题
    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Treeview", background=CARD, fieldbackground=CARD,
                     foreground=INK, rowheight=26, borderwidth=0, font=FONT_S)
        st.configure("Treeview.Heading", background="#efe9dd", foreground=MUTED,
                     relief="flat", font=("Microsoft YaHei UI", 9, "bold"))
        st.map("Treeview", background=[("selected", "#e3efe8")],
               foreground=[("selected", INK)])
        st.configure("TButton", font=FONT_S, padding=(10, 6))
        st.configure("Vertical.TScrollbar", background=BG, troughcolor=BG)

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE,
                     highlightthickness=1, bd=0, **kw)
        return f

    def _label(self, parent, text="", font=FONT, fg=INK, bg=CARD, **kw):
        return tk.Label(parent, text=text, font=font, fg=fg, bg=bg, **kw)

    def _build(self):
        # 顶栏
        head = tk.Frame(self, bg=BG, height=64)
        head.pack(fill="x", padx=16, pady=(12, 6))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left")
        trow = tk.Frame(left, bg=BG)
        trow.pack(anchor="w")
        self._label(trow, "小说防崩工作台", FONT_B, INK, BG).pack(side="left")
        self._label(trow, "v0.3", FONT_S, MUTED, BG).pack(side="left", padx=(6, 0), pady=(6, 0))
        self.lbl_book = self._label(left, "", FONT_S, MUTED, BG)
        self.lbl_book.pack(anchor="w")

        right = tk.Frame(head, bg=BG)
        right.pack(side="right")
        self.var_lib = tk.StringVar()
        self.cmb_lib = ttk.Combobox(right, textvariable=self.var_lib, state="readonly",
                                    width=18, font=FONT_S)
        self.cmb_lib.pack(side="right", padx=(6, 0), ipady=2)
        self.cmb_lib.bind("<<ComboboxSelected>>", self._on_lib)
        self._label(right, "书库", FONT_S, MUTED, BG).pack(side="right", padx=(14, 4))
        ttk.Button(right, text="刷新", command=self.refresh).pack(side="right", padx=(8, 0))
        ttk.Button(right, text="打开目录", command=self.open_book).pack(side="right", padx=(6, 0))
        ttk.Button(right, text="选目录", command=self.pick_book).pack(side="right", padx=(6, 0))
        ttk.Button(right, text="开新窗口", command=self.open_new_window).pack(side="right", padx=(6, 0))
        self.btn_new = tk.Button(right, text="＋ 新建一本书", command=self.new_book,
                                 font=("Microsoft YaHei UI", 9, "bold"), fg="#ffffff", bg=GREEN,
                                 activebackground="#175445", activeforeground="#ffffff",
                                 relief="flat", bd=0, padx=12, pady=5, cursor="hand2")
        self.btn_new.pack(side="right", padx=(10, 0))

        # 状态栏（先占住底部，不被主区挤掉）
        bar = tk.Frame(self, bg=BG, height=18)
        bar.pack(side="bottom", fill="x", padx=18, pady=(0, 6))
        self.lbl_status = self._label(bar, "就绪", FONT_S, MUTED, BG)
        self.lbl_status.pack(side="left")

        body = tk.Frame(self, bg=BG)
        body.pack(side="top", fill="both", expand=True, padx=16, pady=(0, 6))
        body.grid_columnconfigure(0, weight=0, minsize=300)
        body.grid_columnconfigure(1, weight=1)
        body.grid_columnconfigure(2, weight=0, minsize=376)
        body.grid_rowconfigure(0, weight=1)

        self._build_left(body)
        self._build_center(body)
        self._build_right(body)

    def _build_left(self, parent):
        wrap = tk.Frame(parent, bg=BG)
        wrap.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        wrap.grid_rowconfigure(2, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        # 断点卡
        c = self._card(wrap)
        c.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(c, bg=CARD)
        inner.pack(fill="x", padx=14, pady=10)
        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x")
        self._label(row, "产线断点", FONT_S, MUTED).pack(side="left")
        self.badge = tk.Label(row, text="—", font=("Microsoft YaHei UI", 9, "bold"),
                              fg="#ffffff", bg=MUTED, padx=8, pady=1)
        self.badge.pack(side="right")

        rownum = tk.Frame(inner, bg=CARD)
        rownum.pack(fill="x", pady=(6, 2))
        self.lbl_vol = self._label(rownum, "—", FONT_XL, INK)
        self.lbl_vol.pack(side="left")
        self.lbl_stage = self._label(rownum, "", ("Microsoft YaHei UI", 15), GREEN)
        self.lbl_stage.pack(side="left", padx=(10, 0), pady=(8, 0))

        self.lbl_next = self._label(inner, "下一步：—", FONT_S, INK, CARD,
                                    justify="left", anchor="w", wraplength=272)
        self.lbl_next.pack(fill="x", pady=(4, 0))
        self.lbl_upd = self._label(inner, "更新时间：—", FONT_S, MUTED)
        self.lbl_upd.pack(fill="x", pady=(4, 0))
        self.lbl_done = self._label(inner, "", FONT_S, MUTED, CARD, anchor="w", justify="left", wraplength=250)
        self.lbl_done.pack(fill="x", pady=(6, 0))

        # 统计卡
        c2 = self._card(wrap)
        c2.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        g = tk.Frame(c2, bg=CARD)
        g.pack(fill="x", padx=10, pady=10)
        self.stat = {}
        for i, (k, t) in enumerate([("ch", "已写章"), ("seal", "已封版"),
                                    ("hz", "汉字"), ("chr", "字符"),
                                    ("vols", "卷"), ("avg", "均章")]):
            r, col = divmod(i, 2)
            cell = tk.Frame(g, bg=CARD)
            cell.grid(row=r, column=col, sticky="w", padx=6, pady=4)
            v = self._label(cell, "—", ("Microsoft YaHei UI", 14, "bold"), INK)
            v.pack(anchor="w")
            self._label(cell, t, FONT_S, MUTED).pack(anchor="w")
            self.stat[k] = v
        g.grid_columnconfigure(0, weight=1)
        g.grid_columnconfigure(1, weight=1)

        # 底部留白，把卡片顶到上面
        spacer = tk.Frame(wrap, bg=BG)
        spacer.grid(row=2, column=0, sticky="nsew")
        tk.Label(spacer, text="看板只读 · 机检只跑不写\n编辑器只动你点开的那一章\n封版章改动前会拦一道", bg=BG, fg=MUTED,
                 font=FONT_S, justify="left").pack(anchor="w", pady=(12, 0))

    def _build_center(self, parent):
        wrap = tk.Frame(parent, bg=BG)
        wrap.grid(row=0, column=1, sticky="nsew", padx=(0, 12))
        wrap.grid_rowconfigure(1, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        bar = tk.Frame(wrap, bg=BG)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._label(bar, "章节", FONT_B, INK, BG).pack(side="left")
        self.lbl_ch_n = self._label(bar, "", FONT_S, MUTED, BG)
        self.lbl_ch_n.pack(side="left", padx=(8, 0))
        self.var_only_unsealed = tk.BooleanVar(value=False)
        tk.Checkbutton(bar, text="只看未封版", variable=self.var_only_unsealed,
                       command=self.fill_tree, bg=BG, fg=MUTED, font=FONT_S,
                       activebackground=BG, selectcolor=CARD, bd=0,
                       highlightthickness=0).pack(side="right")
        self.var_filter = tk.StringVar()
        self.var_filter.trace_add("write", lambda *a: self.fill_tree())
        ent = tk.Entry(bar, textvariable=self.var_filter, width=14, font=FONT_S,
                       bg=CARD, fg=INK, relief="flat", highlightbackground=LINE,
                       highlightthickness=1, insertbackground=INK)
        ent.pack(side="right", padx=(0, 10), ipady=4)
        self._label(bar, "筛选", FONT_S, MUTED, BG).pack(side="right", padx=(0, 4))

        card = self._card(wrap)
        card.grid(row=1, column=0, sticky="nsew")
        card.grid_rowconfigure(0, weight=1)
        card.grid_columnconfigure(0, weight=1)

        cols = ("num", "title", "hz", "chr", "seal", "mon")
        self.tree = ttk.Treeview(card, columns=cols, show="headings", selectmode="browse")
        heads = [("num", "章", 54), ("title", "章名", 118), ("hz", "汉字", 58),
                 ("chr", "字符", 58), ("seal", "状态", 66), ("mon", "监工", 86)]
        for k, t, w in heads:
            self.tree.heading(k, text=t)
            anchor = "w" if k in ("title", "mon") else "center"
            self.tree.column(k, width=w, anchor=anchor, stretch=(k == "title"))
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=1)
        sb = ttk.Scrollbar(card, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns", pady=1, padx=(0, 1))
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("sealed", foreground=INK)
        self.tree.tag_configure("pending", foreground=ORANGE)
        self.tree.tag_configure("draft", foreground=MUTED)
        self.tree.tag_configure("todo", foreground="#b9b0a4")
        self.tree.bind("<Double-1>", lambda e: self.open_chapter())
        self.tree.bind("<Return>", lambda e: self.open_chapter())
        self._menu = tk.Menu(self, tearoff=0, font=FONT_S)
        self._menu.add_command(label="在编辑器里改这一章", command=self.open_chapter)
        self._menu.add_command(label="用系统程序打开", command=self.open_chapter_external)
        self._menu.add_separator()
        self._menu.add_command(label="机检这一章", command=self.check_selected)
        self.tree.bind("<Button-3>", self._popup)

        tip = self._label(wrap, "双击进编辑器（正文可改、行内看字数）；右键换打开方式",
                          FONT_S, MUTED, BG)
        tip.grid(row=2, column=0, sticky="w", pady=(6, 0))

    def _build_right(self, parent):
        wrap = tk.Frame(parent, bg=BG)
        wrap.grid(row=0, column=2, sticky="nsew")
        wrap.grid_rowconfigure(2, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        # 操作
        c = self._card(wrap)
        c.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(c, bg=CARD)
        inner.pack(fill="x", padx=12, pady=10)
        self._label(inner, "操作", FONT_S, MUTED).pack(anchor="w", pady=(0, 6))
        g = tk.Frame(inner, bg=CARD)
        g.pack(fill="x")
        for i in range(2):
            g.grid_columnconfigure(i, weight=1)
        self.btns = {}
        defs = [
            ("check_sel", "机检选中章", self.check_selected),
            ("check_all", "全书机检", self.check_all),
            ("dup", "查重末十章", self.dup_last),
            ("review", "复验四门", self.review),
            ("ledger", "账本五表", self.ledger),
            ("pipeline", "读断点", self.pipeline_show),
        ]
        for i, (k, t, fn) in enumerate(defs):
            r, col = divmod(i, 2)
            b = ttk.Button(g, text=t, command=fn)
            b.grid(row=r, column=col, sticky="ew", padx=2, pady=2)
            self.btns[k] = b

        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        self._label(row, "查重窗口", FONT_S, MUTED).pack(side="left")
        self.var_win = tk.StringVar(value=self._default_win())
        self._win_touched = False
        ent_win = tk.Entry(row, textvariable=self.var_win, font=FONT_S, bg=CARD, fg=INK,
                           relief="flat", highlightbackground=LINE, highlightthickness=1,
                           insertbackground=INK, width=14)
        ent_win.pack(side="left", padx=6, ipady=3)
        ent_win.bind("<Key>", lambda e: setattr(self, "_win_touched", True))
        ttk.Button(row, text="跑", command=self.dup_window, width=3).pack(side="left")

        self.btn_cont = tk.Button(inner, text="续写一卷（走 API）", command=self.continue_write,
                                  font=("Microsoft YaHei UI", 9, "bold"), fg="#ffffff", bg=GREEN,
                                  activebackground="#175445", activeforeground="#ffffff",
                                  relief="flat", bd=0, padx=10, pady=6, cursor="hand2")
        self.btn_cont.pack(fill="x", pady=(8, 0))

        self.btn_bench = tk.Button(inner, text="模型横评（同一章卡比几个模型）", command=self.model_bench,
                                   font=FONT_S, fg=INK, bg="#e9e3d6", activebackground="#ddd5c4",
                                   relief="flat", bd=0, padx=10, pady=5, cursor="hand2")
        self.btn_bench.pack(fill="x", pady=(6, 0))

        # 日志
        c2 = self._card(wrap)
        c2.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        head = tk.Frame(c2, bg=CARD)
        head.pack(fill="x", padx=12, pady=(10, 4))
        self._label(head, "输出", FONT_S, MUTED).pack(side="left")
        ttk.Button(head, text="中止", command=self.stop, width=4).pack(side="right")
        ttk.Button(head, text="清空", command=self.clear_log, width=4).pack(side="right", padx=4)
        self.lbl_run = self._label(head, "", FONT_S, GREEN)
        self.lbl_run.pack(side="right", padx=(0, 8))

        box = tk.Frame(c2, bg=CARD)
        box.pack(fill="both", expand=True, padx=(10, 6), pady=(0, 10))
        self.log = tk.Text(box, width=1, bg="#fbf8f1", fg=INK, font=("Consolas", 9),
                           relief="flat", bd=0, wrap="none", padx=8, pady=6)
        self.log.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.log.yview)
        sb.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=sb.set)
        self.log.tag_configure("ok", foreground=GREEN)
        self.log.tag_configure("warn", foreground=ORANGE)
        self.log.tag_configure("muted", foreground=MUTED)

    # ------------------------------------------------------------ 书库
    def _update_title(self):
        lab = book_title(self.book) if self.book else ""
        self.title("小说防崩工作台 v0.3 · %s" % lab if lab else "小说防崩工作台 v0.3")

    def _fill_lib(self):
        labels = [book_title(b) for b in self.books]
        dup = {}
        for i, l in enumerate(labels):
            dup.setdefault(l, []).append(i)
        for l, idx in dup.items():
            if len(idx) > 1:
                for i in idx:
                    p = self.books[i].rstrip("\\/")
                    labels[i] = "%s（%s）" % (l, os.path.basename(os.path.dirname(p)))
        self.cmb_lib.configure(values=labels)
        self.var_lib.set(book_title(self.book))

    def _on_lib(self, _=None):
        i = self.cmb_lib.current()
        if 0 <= i < len(self.books):
            self.switch_book(self.books[i])
        else:
            self._fill_lib()

    def switch_book(self, path):
        path = os.path.abspath(path)
        if path == self.book:
            return
        if self.running:
            if not messagebox.askokcancel("还在跑机检",
                                          "这本书的机检还没跑完，切书会中止它。\n继续？"):
                self._fill_lib()
                return
            self.stop()
        self.book = path
        self.books = remember_book(path) or self.books
        self._update_title()
        self._fill_lib()
        self.refresh()

    def open_new_window(self):
        if paths.FROZEN:
            args = [sys.executable]
        else:
            args = [PYW, os.path.join(BASE, "novel_gui.py")]
        args += ["--pos", "%d,%d" % (self.winfo_x() + 56, self.winfo_y() + 56)]
        if self.book:
            args += ["--book", self.book]
        try:
            subprocess.Popen(args, cwd=BASE, creationflags=0x00000008)
            self.set_status("已另开一个窗口（%s）" % book_label(self.book))
        except Exception as e:
            messagebox.showerror("开不了新窗口", str(e))

    # ------------------------------------------------------------ 刷新
    @staticmethod
    def _short_path(p, n=58):
        p = p or ""
        if len(p) <= n:
            return p
        head = max(6, (n - 1) // 3)
        return p[:head] + "…" + p[-(n - 1 - head):]

    def refresh(self):
        self._update_title()
        if self.books:
            self._fill_lib()
        if not self.book or not os.path.isdir(self.book):
            self.lbl_book.configure(text="未选择书目录")
            self.set_status("还没有书：点「选目录」挑一本已有的，或点「＋ 新建一本书」从零开一本")
            return
        self.lbl_book.configure(text=self._short_path(self.book))
        self.state = read_state(self.book)
        self.seals = read_seals(self.book)
        written = scan_chapters(self.book)
        self.written = written
        plan = scan_plan(self.book)
        by_key = {c["key"]: c for c in written}
        merged = []
        for key in sorted(plan, key=key_order):
            name, target = plan[key]
            c = by_key.pop(key, None)
            if c:
                c["target"] = target
                c["planned"] = True
                merged.append(c)
            else:
                prefix = re.match(r"[CS]", key).group(0)
                merged.append(dict(num=int(key[1:]), title=name, path=None, hanzi=0,
                                   chars=0, mtime=0, key=key, fp="", target=target,
                                   planned=True, prefix=prefix))
        merged.extend(by_key.values())
        merged.sort(key=lambda x: key_order(x["key"]))
        self.chapters = merged
        if hasattr(self, "var_win") and not getattr(self, "_win_touched", False):
            self.var_win.set(self._default_win())

        st = self.state
        stage = st.get("stage") or ""
        self.lbl_vol.configure(text="卷 %s" % (st.get("vol") or "-"))
        if stage in ("完成",):
            self.lbl_stage.configure(text="已收工", fg=GREEN)
            self.badge.configure(text="完成", bg=GREEN)
        elif not stage:
            self.lbl_stage.configure(text="无断点", fg=MUTED)
            self.badge.configure(text="空闲", bg=MUTED)
        else:
            self.lbl_stage.configure(text=stage, fg=ORANGE)
            self.badge.configure(text="在途", bg=ORANGE)
        self.lbl_next.configure(text="下一步：%s" % (st.get("next") or "（未写）"))
        self.lbl_upd.configure(text="更新时间：%s（静置 %s）" % (
            fmt_ts(st.get("updated")), human_age(st.get("updated"))))

        done = st.get("done") or []
        last = done[-1] if done else ""
        if len(last) > 18:
            last = last[:18] + "…"
        self.lbl_done.configure(
            text=("共 %d 步 · %s" % (len(done), last)) if done else "共 0 步")

        n = len(self.chapters)
        nw = len([c for c in self.written])
        sealed = sum(1 for c in self.chapters if self._seal_state(c)[0] == "封版")
        hz = sum(c["hanzi"] for c in self.chapters)
        ch = sum(c["chars"] for c in self.chapters)
        vols = (max((c["num"] for c in self.chapters), default=0) + 9) // 10
        avg = int(hz / nw) if nw else 0
        self.stat["ch"].configure(text="%d" % nw)
        self.stat["seal"].configure(text="%d" % sealed)
        self.stat["hz"].configure(text="%.1f 万" % (hz / 10000))
        self.stat["chr"].configure(text="%.1f 万" % (ch / 10000))
        self.stat["vols"].configure(text="%d" % vols)
        self.stat["avg"].configure(text="%d" % avg)
        resit = sum(1 for c in self.chapters if self._seal_state(c)[0] == "改过·待重签")
        self.lbl_ch_n.configure(text="%d 章 · %d 已写 · %d 已封版%s" % (
            n, nw, sealed, (" · %d 待重签" % resit) if resit else ""))

        self.fill_tree()
        if not self.chapters and not os.path.isdir(os.path.join(self.book, "story-bible")):
            self.set_status("这个目录还不是一本书：没有 story-bible/。用「＋ 新建一本书」在这里开，或换一个目录。")
        else:
            self.set_status("已读 %d 章规划、%d 章正文，%d 条封版记录" % (n, nw, len(self.seals)))

    def _seal_of(self, key):
        r = self.seals.get(key)
        if not r:
            return None
        if (r.get("签名") or "").strip():
            return r
        return None

    def _seal_state(self, c):
        """(状态, 封版行)。签名在但正文指纹变了，说明盖章后被改过。"""
        r = self.seals.get(c["key"])
        if not r:
            return ("在写", None)
        if not (r.get("签名") or "").strip():
            return ("待签名", r)
        old, now = (r.get("指纹") or "").strip(), (c.get("fp") or "").strip()
        if old and now and old != now:
            return ("改过·待重签", r)
        return ("封版", r)

    def fill_tree(self):
        q = (self.var_filter.get() or "").strip().lower()
        only = self.var_only_unsealed.get()
        self.tree.delete(*self.tree.get_children())
        frontier = None
        for c in self.chapters:
            key = c["key"]
            if q and (q not in key.lower() and q not in c["title"].lower()
                      and q not in str(c["num"])):
                continue
            r = self.seals.get(key)
            st, row = self._seal_state(c)
            if st == "封版":
                status, tag, mon = "封版", "sealed", (r.get("监工名") or r.get("监工") or "")
            elif st == "改过·待重签":
                status, tag, mon = st, "pending", (row.get("监工名") or "")
            elif st == "待签名":
                status, tag, mon = "待签名", "pending", (r.get("监工名") or r.get("监工") or "")
            else:
                status, tag, mon = ("未写", "todo", "") if not c.get("path") else ("在写", "draft", "")
            if only and status == "封版":
                continue
            self.tree.insert("", "end", iid=key, tags=(tag,), values=(
                key, c["title"], c["hanzi"], c["chars"], status, mon))
            if status != "封版" and frontier is None:
                frontier = key
        if frontier:
            try:
                self.tree.see(frontier)
            except Exception:
                pass

    # ------------------------------------------------------------ 交互
    def pick_book(self):
        d = filedialog.askdirectory(title="选一本书的目录", initialdir=os.path.dirname(self.book) if self.book else BASE)
        if not d:
            return
        d = os.path.abspath(d)
        if not os.path.isdir(os.path.join(d, "story-bible")) and not os.path.isdir(os.path.join(d, "正文")):
            if not messagebox.askyesno(
                    "这不像一本书",
                    "这个目录里既没有 story-bible/ 也没有 正文/。\n\n"
                    "想在这里开一本新书，请用「＋ 新建一本书」。\n还是先打开看看？"):
                return
        self.switch_book(d)

    def open_book(self):
        if self.book and os.path.isdir(self.book):
            os.startfile(self.book)

    def _popup(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self._menu.tk_popup(event.x_root, event.y_root)

    def open_chapter(self):
        sel = self.tree.selection()
        if not sel:
            return
        key = sel[0]
        for c in self.chapters:
            if c["key"] == key:
                ChapterEditor(self, c)
                return

    def open_chapter_external(self):
        sel = self.tree.selection()
        if not sel:
            return
        for c in self.chapters:
            if c["key"] == sel[0]:
                if not c.get("path"):
                    messagebox.showinfo("还没写", "%s 还没有正文文件，先在编辑器里写。" % c["key"])
                    return
                os.startfile(c["path"])
                return

    def new_book(self):
        NewBookWizard(self)

    def set_status(self, s):
        self.lbl_status.configure(text=s)

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")

    def w(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _need_book(self):
        if not self.book or not os.path.isdir(self.book):
            messagebox.showwarning("没有书目录", "先选一个书目录。")
            return False
        return True

    def _set_running(self, on, label=""):
        self.running = on
        for b in self.btns.values():
            b.configure(state=("disabled" if on else "normal"))
        self.lbl_run.configure(text=label if on else "")
        self.lbl_status.configure(text=("正在跑：%s" % label) if on else "就绪")

    def run_cmd(self, args, label):
        if self.running:
            messagebox.showinfo("还在跑", "上一次还没结束，先等它跑完或点中止。")
            return
        if not self._need_book():
            return
        self._set_running(True, label)
        self.w("\n$ %s %s" % (os.path.basename(args[0]), " ".join(args[1:])), "muted")
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        try:
            self.proc = subprocess.Popen(
                paths.script_cmd(args[0]) + list(args[1:]), cwd=paths.RES_DIR,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", env=env,
                bufsize=1,
            )
        except Exception as e:
            self.w("启动失败：%s" % e, "warn")
            self._set_running(False)
            return
        th = threading.Thread(target=self._pump, daemon=True)
        th.start()
        self.after(16, self._drain)

    def _pump(self):
        t0 = time.time()
        p = self.proc
        try:
            for line in p.stdout:
                self.q.put(("line", line.rstrip("\n")))
            code = p.wait()
        except Exception as e:
            self.q.put(("line", "读取输出出错：%s" % e))
            code = -1
        self.q.put(("done", (code, time.time() - t0)))

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "line":
                    line = payload
                    tag = None
                    if line.startswith("$ ") or line.startswith("=="):
                        tag = "muted"
                    if ("打回" in line) or ("！" in line and "告警" in line):
                        tag = "warn"
                    if "机检：过" in line:
                        tag = "ok"
                    self.w(line, tag)
                else:
                    code, dt = payload
                    self._set_running(False)
                    ok = (code == 0)
                    self.w("\n[完成] 返回码 %s，耗时 %.1f 秒" % (code, dt), "ok" if ok else "warn")
                    self.lbl_status.configure(text="完成（返回码 %s，" % code + "%.1f 秒）" % dt)
                    self.proc = None
                    self.refresh()
                    return
        except queue.Empty:
            pass
        if self.running:
            self.after(16, self._drain)

    def stop(self):
        if self.proc:
            try:
                self.proc.kill()
                self.w("[已中止]", "warn")
            except Exception:
                pass

    # ------------------------------------------------------------ 动作
    def check_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("先选一章", "在章节列表里选一章再机检。")
            return
        key = sel[0]
        c = next((x for x in self.chapters if x["key"] == key), None)
        if c and not c.get("path"):
            messagebox.showinfo("还没写", "%s 还是空的，没东西可检。双击它进编辑器写。" % key)
            return
        self.run_cmd(["workbench.py", "check", self.book, sel[0]], "机检 %s" % sel[0])

    def check_all(self):
        if not messagebox.askokcancel("全书机检", "会把全书逐章跑一遍，章多时要几十秒。继续？"):
            return
        self.run_cmd(["workbench.py", "check", self.book, "--all"], "全书机检")

    def _default_win(self):
        """查重窗口默认填这本书的末十章，S 号书也不会写成 C231-C240。"""
        chs = self.chapters if getattr(self, "chapters", None) else (
            scan_chapters(self.book) if self.book else [])
        if not chs:
            return ""
        last = chs[-1]["key"]
        end = last[1:]
        start = max(1, int(end) - 9)
        return "%s%d-%s" % (last[0], start, last)

    def dup_last(self):
        nums = [c["num"] for c in self.chapters]
        if not nums:
            return
        prefix = self.chapters[-1]["key"][0]
        end = max(nums)
        start = max(1, end - 9)
        self.var_win.set("%s%d-%s%d" % (prefix, start, prefix, end))
        self.dup_window()

    def dup_window(self):
        win = (self.var_win.get() or "").strip()
        if not re.match(r"^[CS]?\d+-[CS]?\d+$", win):
            messagebox.showwarning("窗口格式", "写成 C231-C240 这样。")
            return
        self.run_cmd(["workbench.py", "dup", self.book, win], "查重 %s" % win)

    def review(self):
        self.run_cmd(["review.py", self.book], "复验四门")

    def ledger(self):
        self.run_cmd(["workbench.py", "ledger", self.book], "账本五表")

    def pipeline_show(self):
        self.run_cmd(["pipeline.py", self.book, "show"], "读断点")

    def continue_write(self):
        if not self._need_book():
            return
        ContinueWin(self)

    def model_bench(self):
        if not self._need_book():
            return
        BenchWin(self)


# ---------------------------------------------------------------- 章卡读取
def safe_name(s):
    return newbook.safe(s)


def read_card_fields(book, key):
    """从 story-bible/场景卡.md 里取某一章的表格字段。"""
    p = os.path.join(book, "story-bible", "场景卡.md")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        return {}
    blocks = re.split(r"^##\s+", text, flags=re.M)[1:]
    for b in blocks:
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


# ---------------------------------------------------------------- 新建一本书
class NewBookWizard(tk.Toplevel):
    """问卷填空 → 生成 story-bible 骨架。四页问，最后一页生成。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("新建一本书 · 问卷填空")
        self.configure(bg=BG)
        w, h = 860, 646
        self.geometry("%dx%d+%d+%d" % (w, h, max(10, (app.winfo_screenwidth() - w) // 2), 60))
        self.transient(app)
        self.grab_set()
        self.resizable(False, False)

        self.v = {}
        for k in ("title", "genre", "oneliner", "goal", "emotion",
                  "total_chapters", "vol_size", "target_words", "min_hanzi",
                  "pname", "p_age", "p_role", "p_ability", "p_quirk", "vol1_arc"):
            self.v[k] = tk.StringVar()
        self.v["total_chapters"].set("120")
        self.v["vol_size"].set("10")
        self.v["target_words"].set("2400")
        self.v["min_hanzi"].set("1850")

        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=20, pady=(16, 6))
        tk.Label(head, text="新建一本书", font=("Microsoft YaHei UI", 15, "bold"),
                 fg=INK, bg=BG).pack(anchor="w")
        tk.Label(head, text="问几样，填几样，剩下的生成后都能手改。回车不用填自己补。",
                 font=FONT_S, fg=MUTED, bg=BG).pack(anchor="w", pady=(2, 0))

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=20, pady=(6, 0))
        self._tab_basic()
        self._tab_lead()
        self._tab_rule()
        self._tab_plan()
        self._tab_go()

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=20, pady=(10, 14))
        bt_style = dict(font=FONT_S, relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
                        bg="#e9e3d6", fg=INK, activebackground="#ded6c5", activeforeground=INK)
        tk.Button(foot, text="关闭", command=self.destroy, **bt_style).pack(side="right")
        self.btn_go = tk.Button(foot, text="生成这本书", command=self.generate,
                                font=("Microsoft YaHei UI", 10, "bold"), fg="#ffffff", bg=GREEN,
                                activebackground="#175445", activeforeground="#ffffff",
                                relief="flat", bd=0, padx=16, pady=7, cursor="hand2")
        self.btn_go.pack(side="right", padx=(0, 8))
        tk.Button(foot, text="上一步", command=lambda: self._step(-1), **bt_style).pack(side="left")
        tk.Button(foot, text="下一步", command=lambda: self._step(1), **bt_style).pack(side="left", padx=6)

    # ---- 小工具
    def _page(self, title):
        f = tk.Frame(self.nb, bg=CARD)
        self.nb.add(f, text=title)
        inner = tk.Frame(f, bg=CARD)
        inner.pack(fill="both", expand=True, padx=18, pady=14)
        return inner

    def _row(self, parent, label, key, width=52, hint=""):
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="x", pady=(0, 10))
        tk.Label(box, text=label, font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
        e = tk.Entry(box, textvariable=self.v[key], font=FONT, bg="#ffffff", fg=INK,
                     relief="flat", highlightbackground=LINE, highlightthickness=1,
                     insertbackground=INK)
        e.pack(fill="x", ipady=5, pady=(3, 0))
        if hint:
            tk.Label(box, text=hint, font=("Microsoft YaHei UI", 8), fg=MUTED,
                     bg=CARD, justify="left", anchor="w").pack(fill="x")
        return e

    def _area(self, parent, label, height=4, hint=""):
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="both", expand=True, pady=(0, 10))
        tk.Label(box, text=label, font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
        t = tk.Text(box, height=height, font=FONT, bg="#ffffff", fg=INK, relief="flat",
                    highlightbackground=LINE, highlightthickness=1, insertbackground=INK,
                    wrap="word", padx=6, pady=4)
        t.pack(fill="both", expand=True, pady=(3, 0))
        if hint:
            tk.Label(box, text=hint, font=("Microsoft YaHei UI", 8), fg=MUTED,
                     bg=CARD, justify="left", anchor="w").pack(fill="x")
        return t

    def _step(self, d):
        i = self.nb.index(self.nb.select())
        self.nb.select(min(4, max(0, i + d)))

    # ---- 五页
    def _tab_basic(self):
        p = self._page("1 这本书")
        self._row(p, "书名（必填，也当默认文件夹名）", "title", hint="例：捡漏成神")
        self._row(p, "题材", "genre", hint="例：全民神祇／废土拾荒／市井悬疑")
        self._row(p, "一句话故事", "oneliner", hint="谁，因为什么，付出什么代价，最后变成什么人")
        self._row(p, "主角目标（全书唯一一条，能判定做到没做到）", "goal")
        self._row(p, "情绪落点（读者读完该有什么感觉）", "emotion")

    def _tab_lead(self):
        p = self._page("2 主角")
        self._row(p, "名字", "pname")
        box = tk.Frame(p, bg=CARD)
        box.pack(fill="x", pady=(0, 10))
        for k, t, wd in (("p_age", "年龄", 8), ("p_role", "身份／职业", 30)):
            cell = tk.Frame(box, bg=CARD)
            cell.pack(side="left", padx=(0, 10))
            tk.Label(cell, text=t, font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
            tk.Entry(cell, textvariable=self.v[k], width=wd, font=FONT, bg="#ffffff", fg=INK,
                     relief="flat", highlightbackground=LINE, highlightthickness=1,
                     insertbackground=INK).pack(ipady=5, pady=(3, 0))
        self._row(p, "能力与代价（能做什么、不能做什么、要付什么）", "p_ability")
        self._row(p, "口癖（一句，正文里逐字用）", "p_quirk")
        self.t_rules = self._area(p, "行为规则（一行一条，写「情境→他会怎么做」，不写形容词）",
                                  height=4, hint="例：被人当众赖账，他先记下来，不当场争")

    def _tab_rule(self):
        p = self._page("3 规则")
        self.t_red = self._area(p, "红线（一行一条，写了就废）", height=6,
                                hint="默认四条是通用底线，可改可加；别一条都不留")
        self.t_red.insert("1.0", "\n".join(newbook.blank_answer()["redlines"]))
        self.t_node = self._area(p, "不可逆节点（一行一条：过了就回不去的地方）", height=4,
                                 hint="例：第一卷末，他把师父的账本烧了")

    def _tab_plan(self):
        p = self._page("4 章节")
        box = tk.Frame(p, bg=CARD)
        box.pack(fill="x", pady=(0, 10))
        for k, t, wd in (("total_chapters", "总章数", 8), ("vol_size", "每卷几章", 8),
                         ("target_words", "每章字数", 10), ("min_hanzi", "汉字下限", 10)):
            cell = tk.Frame(box, bg=CARD)
            cell.pack(side="left", padx=(0, 14))
            tk.Label(cell, text=t, font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
            tk.Entry(cell, textvariable=self.v[k], width=wd, font=FONT, bg="#ffffff", fg=INK,
                     relief="flat", highlightbackground=LINE, highlightthickness=1,
                     insertbackground=INK).pack(ipady=5, pady=(3, 0))
        self._row(p, "第一卷主线一句话", "vol1_arc")
        self.t_titles = self._area(p, "前十章章名（一行一个，可留空后补；章名别带括号）",
                                   height=6, hint="场景卡按这个顺序生成，空着的写「C8（约 2400 字）」等你自己填")

    def _tab_go(self):
        p = self._page("5 生成")
        box = tk.Frame(p, bg=CARD)
        box.pack(fill="x", pady=(0, 10))
        tk.Label(box, text="建到哪个目录（不存在会新建）", font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(3, 0))
        self.var_dir = tk.StringVar()
        self._dir_locked = False
        self.ent_dir = tk.Entry(row, textvariable=self.var_dir, font=FONT, bg="#ffffff", fg=INK,
                                relief="flat", highlightbackground=LINE, highlightthickness=1,
                                insertbackground=INK)
        self.ent_dir.pack(side="left", fill="x", expand=True, ipady=5)
        self.ent_dir.bind("<KeyRelease>", lambda e: setattr(self, "_dir_locked", True))
        ttk.Button(row, text="换个位置", command=self._pick_dir).pack(side="left", padx=(6, 0))
        tk.Label(box, text="默认建在 D:\\Desktop\\skill\\<书名>，和现有的书并排。",
                 font=("Microsoft YaHei UI", 8), fg=MUTED, bg=CARD).pack(anchor="w", pady=(4, 0))

        self.lbl_preview = tk.Label(p, text="", font=FONT_S, fg=INK, bg="#fbf8f1",
                                    justify="left", anchor="nw", padx=12, pady=10,
                                    highlightbackground=LINE, highlightthickness=1)
        self.lbl_preview.pack(fill="both", expand=True)
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab)

    def _on_tab(self, *_):
        if self.nb.index(self.nb.select()) != 4:
            return
        title = safe_name(self.v["title"].get())
        if not self._dir_locked:
            self.var_dir.set(os.path.join(BASE, title))
        self._preview()

    def _pick_dir(self):
        d = filedialog.askdirectory(title="新书建在哪", initialdir=os.path.dirname(self.var_dir.get() or BASE))
        if d:
            self.var_dir.set(os.path.join(d, safe_name(self.v["title"].get())))
            self._dir_locked = True

    def _preview(self):
        ans = self.collect()
        n = int(ans["total_chapters"] or 0)
        vs = int(ans["vol_size"] or 0)
        vols = (n + vs - 1) // vs if vs else 0
        L = ["将生成《%s》" % (ans["title"] or "（还没填书名）"), "",
             "目录：%s" % self.var_dir.get(), "",
             "· story-bible/宪法.md        一句话故事、目标、红线、不可逆节点",
             "· story-bible/人物卡.md      主角 + 配角行为规则与语言指纹",
             "· story-bible/场景卡.md      %d 章卡（每章推进点/障碍/转折/钩子待填）" % n,
             "· story-bible/风格规格.md    机检口径：汉字下限、句长、15 字复用 0",
             "· story-bible/伏笔表.csv、账本.md、ledger 五表、封版表.csv",
             "· 正文/（空）、流水/产线状态.json、待拍板.md、新书开机单.md", "",
             "共 %d 卷 × 每卷 %d 章，每章约 %d 字，全书约 %.1f 万字" % (
                 vols, vs, int(ans["target_words"] or 0),
                 n * int(ans["target_words"] or 0) / 10000.0)]
        if os.path.exists(os.path.join(self.var_dir.get(), "story-bible", "宪法.md")):
            L += ["", "× 这个目录里已经有宪法了，换个目录或换个书名，别盖了旧书。"]
        self.lbl_preview.configure(text="\n".join(L))

    def _bad_num(self):
        for k, t in (("total_chapters", "总章数"), ("vol_size", "每卷几章"),
                     ("target_words", "每章字数"), ("min_hanzi", "汉字下限")):
            v = str(self.v[k].get()).strip()
            if v and (not v.isdigit() or int(v) <= 0):
                return "%s 只能填正整数。" % t
        try:
            if int(self.v["min_hanzi"].get() or 0) > int(self.v["target_words"].get() or 0):
                return "汉字下限不能大于每章字数——下限是目标的一部分。"
        except Exception:
            pass
        return None

    def collect(self):
        def area(t):
            return [x.strip() for x in t.get("1.0", "end-1c").splitlines() if x.strip()]
        p_rules = area(self.t_rules)
        titles = area(self.t_titles)
        return {
            "title": safe_name(self.v["title"].get()),
            "genre": self.v["genre"].get().strip(),
            "oneliner": self.v["oneliner"].get().strip(),
            "goal": self.v["goal"].get().strip(),
            "emotion": self.v["emotion"].get().strip(),
            "total_chapters": self.v["total_chapters"].get().strip() or "120",
            "vol_size": self.v["vol_size"].get().strip() or "10",
            "target_words": self.v["target_words"].get().strip() or "2400",
            "min_hanzi": self.v["min_hanzi"].get().strip() or "1850",
            "max_sentence": 10.6,
            "protagonist": {
                "name": self.v["pname"].get().strip(),
                "age": self.v["p_age"].get().strip(),
                "role": self.v["p_role"].get().strip(),
                "ability": self.v["p_ability"].get().strip(),
                "quirk": self.v["p_quirk"].get().strip(),
                "rules": p_rules or ["", "", ""],
            },
            "side_characters": [],
            "redlines": area(self.t_red),
            "irreversible": area(self.t_node),
            "vol1_titles": titles,
            "vol1_arc": self.v["vol1_arc"].get().strip(),
        }

    def generate(self):
        bad = self._bad_num()
        if bad:
            messagebox.showwarning("数字填错了", bad)
            self.nb.select(3)
            return
        ans = self.collect()
        if not ans["title"]:
            messagebox.showwarning("缺书名", "先回第一页填书名。")
            self.nb.select(0)
            return
        root = os.path.abspath(self.var_dir.get() or os.path.join(BASE, ans["title"]))
        if os.path.exists(os.path.join(root, "story-bible", "宪法.md")):
            messagebox.showerror("这里已经有书", "目录里已经有宪法了：\n%s\n换一个目录或换书名。" % root)
            return
        try:
            os.makedirs(root, exist_ok=True)
        except Exception as e:
            messagebox.showerror("建不了目录", str(e))
            return
        try:
            files = newbook.build(root, ans)
        except Exception as e:
            messagebox.showerror("生成失败", "%s" % e)
            return
        self.app.book = root
        _TITLE_CACHE.pop(os.path.abspath(root), None)
        self.app.books = remember_book(root) or self.app.books
        self.app.refresh()
        self.destroy()
        messagebox.showinfo("建好了", "《%s》已建在\n%s\n\n共生成 %d 个文件。\n下一步：在场景卡里填前十章的推进点，然后写 C1。" % (
            ans["title"], root, len(files)))
        self.app.set_status("已切到新书《%s》" % ans["title"])


# ---------------------------------------------------------------- 章节编辑器
class ChapterEditor(tk.Toplevel):
    """一章一窗：正文可改、行内看字数、封版章保存前拦一道。"""

    def __init__(self, app, chap):
        super().__init__(app)
        self.app = app
        self.book = app.book
        self.num = chap["num"]
        self.cname = chap["title"]
        self.key = chap["key"]
        self.path = chap["path"]
        self.seal_state, self.seal = app._seal_state(chap)
        self.seal = self.seal or {}
        self.sealed = (self.seal_state == "封版")
        self.dirty = False
        self._job = None
        self.mtime0 = 0

        self.title("编辑 %s %s" % (self.key, self.cname))
        self.configure(bg=BG)
        w = min(1140, self.winfo_screenwidth() - 40)
        h = min(680, self.winfo_screenheight() - 80)
        self.geometry("%dx%d+%d+%d" % (w, h, max(10, (self.winfo_screenwidth() - w) // 2), 40))

        # 顶部
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=16, pady=(12, 6))
        left = tk.Frame(top, bg=BG)
        left.pack(side="left")
        tk.Label(left, text="%s  %s" % (self.key, self.cname or "（未命名）"),
                 font=("Microsoft YaHei UI", 14, "bold"), fg=INK, bg=BG).pack(anchor="w")
        self.lbl_seal = tk.Label(left, text="", font=("Microsoft YaHei UI", 8, "bold"),
                                 fg="#ffffff", bg=MUTED, padx=8, pady=1)
        self.lbl_seal.pack(anchor="w", pady=(3, 0))
        right = tk.Frame(top, bg=BG)
        right.pack(side="right")
        self.lbl_live = tk.Label(right, text="—", font=("Microsoft YaHei UI", 12, "bold"),
                                 fg=INK, bg=BG)
        self.lbl_live.pack(side="right", padx=(0, 4))
        tk.Label(right, text="本文字数", font=FONT_S, fg=MUTED, bg=BG).pack(side="right", padx=(0, 8))

        # 底部按钮
        foot = tk.Frame(self, bg=BG)
        foot.pack(side="bottom", fill="x", padx=16, pady=(6, 12))
        tk.Button(foot, text="保存", command=self.save, font=("Microsoft YaHei UI", 10, "bold"),
                  fg="#ffffff", bg=GREEN, activebackground="#175445", activeforeground="#ffffff",
                  relief="flat", bd=0, padx=18, pady=6, cursor="hand2").pack(side="left")
        ttk.Button(foot, text="保存并机检", command=lambda: self.save(then_check=True)).pack(side="left", padx=6)
        ttk.Button(foot, text="重新载入", command=self.reload).pack(side="left")
        ttk.Button(foot, text="用系统程序打开", command=self.external).pack(side="left", padx=6)
        tk.Label(foot, text="Ctrl+S 保存 · 保存前自动备份到 正文/_备份/", font=FONT_S,
                 fg=MUTED, bg=BG).pack(side="right")
        ttk.Button(foot, text="关闭", command=self.on_close).pack(side="right", padx=(0, 10))

        if self.seal_state == "封版":
            self.lbl_seal.configure(text="已封版 · %s" % (self.seal.get("监工名") or "已签名"), bg=GREEN)
        elif self.seal_state == "改过·待重签":
            self.lbl_seal.configure(text="改过封版章 · 需重签", bg=ORANGE)
        elif self.seal_state == "待签名":
            self.lbl_seal.configure(text="待签名", bg=ORANGE)
        else:
            self.lbl_seal.configure(text="在写", bg=MUTED)

        pan = tk.PanedWindow(self, orient="horizontal", bg=BG, sashwidth=8,
                             sashrelief="flat", bd=0, showhandle=False)
        pan.pack(fill="both", expand=True, padx=16, pady=(0, 4))

        # 左：正文
        lb = tk.Frame(pan, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        self.txt = tk.Text(lb, wrap="word", undo=True, font=("Microsoft YaHei UI", 12),
                           bg="#fffefb", fg=INK, relief="flat", bd=0,
                           padx=16, pady=12, spacing1=2, spacing2=6, insertbackground=INK,
                           selectbackground="#dcebe3")
        sb = ttk.Scrollbar(lb, orient="vertical", command=self.txt.yview)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.bind("<<Modified>>", self._on_mod)
        self.txt.bind("<Control-s>", lambda e: (self.save(), "break")[1])
        pan.add(lb, minsize=620, stretch="always")

        # 右：指标与章卡
        rb = tk.Frame(pan, bg=BG, width=300)
        pan.add(rb, minsize=290)

        c1 = tk.Frame(rb, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        c1.pack(fill="x")
        tk.Label(c1, text="这一章的账", font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w", padx=12, pady=(8, 4))
        g = tk.Frame(c1, bg=CARD)
        g.pack(fill="x", padx=8, pady=(0, 10))
        g.grid_columnconfigure(0, weight=1)
        g.grid_columnconfigure(1, weight=1)
        self.m = {}
        for i, (k, t) in enumerate([("hz", "汉字"), ("chr", "字符"), ("par", "段落"),
                                    ("dia", "对话占比"), ("sent", "均句长"), ("gap", "距下限")]):
            r, col = divmod(i, 2)
            cell = tk.Frame(g, bg=CARD)
            cell.grid(row=r, column=col, sticky="w", padx=6, pady=3)
            v = tk.Label(cell, text="—", font=("Microsoft YaHei UI", 12, "bold"), fg=INK, bg=CARD)
            v.pack(anchor="w")
            tk.Label(cell, text=t, font=("Microsoft YaHei UI", 8), fg=MUTED, bg=CARD).pack(anchor="w")
            self.m[k] = v

        c2 = tk.Frame(rb, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        c2.pack(fill="both", expand=True, pady=(10, 0))
        tk.Label(c2, text="章卡（只读，去场景卡改）", font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w", padx=12, pady=(8, 4))
        wrap = tk.Frame(c2, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=(12, 4), pady=(0, 10))
        self.card_cv = tk.Canvas(wrap, bg=CARD, highlightthickness=0, bd=0)
        csb = ttk.Scrollbar(wrap, orient="vertical", command=self.card_cv.yview)
        csb.pack(side="right", fill="y")
        self.card_cv.pack(side="left", fill="both", expand=True)
        self.card_cv.configure(yscrollcommand=csb.set)
        self.card_box = tk.Frame(self.card_cv, bg=CARD)
        self._card_win = self.card_cv.create_window((0, 0), window=self.card_box, anchor="nw")
        self.card_box.bind("<Configure>", lambda e: self.card_cv.configure(
            scrollregion=self.card_cv.bbox("all")))
        self.card_cv.bind("<Configure>", lambda e: self.card_cv.itemconfigure(
            self._card_win, width=e.width))
        self.card_cv.bind("<MouseWheel>", lambda e: self.card_cv.yview_scroll(
            int(-e.delta / 120), "units"))
        self._fill_card()

        self._load()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.lift()
        self.focus_force()
        self.txt.focus_set()

    # ---- 内容
    def _load(self):
        if self.path and os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception as e:
                text = ""
                messagebox.showwarning("读不出来", str(e))
        else:
            text = ""
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)
        self.txt.edit_modified(False)
        self.txt.edit_reset()
        self.dirty = False
        try:
            self.mtime0 = os.path.getmtime(self.path) if self.path and os.path.exists(self.path) else 0
        except Exception:
            self.mtime0 = 0
        self.refresh_stats()

    def reload(self):
        if self.dirty and not messagebox.askyesno("有未保存的改动", "重新载入会丢掉这些改动。继续？"):
            return
        self._load()
        self._fill_card()

    def _fill_card(self):
        for w in self.card_box.winfo_children():
            w.destroy()
        f = read_card_fields(self.book, self.key)
        order = ["推进点", "障碍", "转折", "信息增量", "人物变化", "章末钩子", "伏笔"]
        shown = 0
        for k in order:
            v = (f.get(k) or "").strip()
            if not v:
                continue
            tk.Label(self.card_box, text=k, font=("Microsoft YaHei UI", 8), fg=MUTED,
                     bg=CARD).pack(anchor="w")
            tk.Label(self.card_box, text=v, font=FONT_S, fg=INK, bg=CARD, justify="left",
                     anchor="w", wraplength=252).pack(anchor="w", pady=(0, 6), padx=(0, 6))
            shown += 1
        if not shown:
            tk.Label(self.card_box, text="这一章的章卡还空着。\n先回场景卡填推进点和钩子，\n再回来写正文。",
                     font=FONT_S, fg=MUTED, bg=CARD, justify="left").pack(anchor="w")

    def _on_mod(self, _=None):
        if self.txt.edit_modified():
            self.dirty = True
            self.txt.edit_modified(False)
            if self._job:
                try:
                    self.after_cancel(self._job)
                except Exception:
                    pass
            self._job = self.after(220, self.refresh_stats)

    def refresh_stats(self):
        self._job = None
        text = self.txt.get("1.0", "end-1c")
        hz = len(CN_RE.findall(text))
        chars = len(re.sub(r"\s", "", text))
        paras = [p for p in text.split("\n") if p.strip()]
        quotes = re.findall(r"[“\"]([^”\"]{1,400})[”\"]", text)
        dhz = sum(len(CN_RE.findall(q)) for q in quotes)
        sents = [s for s in re.split(r"[。！？…；]", text) if CN_RE.findall(s)]
        self.m["hz"].configure(text="%d" % hz)
        self.m["chr"].configure(text="%d" % chars)
        self.m["par"].configure(text="%d" % len(paras))
        self.m["dia"].configure(text="%.0f%%" % (dhz * 100.0 / hz if hz else 0))
        self.m["sent"].configure(text="%.1f" % (hz / len(sents) if sents else 0))
        floor = self.app_min_hanzi()
        self.m["gap"].configure(text=("%+d" % (hz - floor)) if floor else "—",
                                fg=(GREEN if hz >= floor else ORANGE) if floor else INK)
        self.lbl_live.configure(text="%d" % hz)

    def app_min_hanzi(self):
        p = os.path.join(self.book, "story-bible", "风格规格.md")
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                m = re.search(r"汉字下限\s*\|\s*(\d+)", f.read())
            if m:
                return int(m.group(1))
        except Exception:
            pass
        return 1850

    # ---- 存
    def save(self, then_check=False):
        text = self.txt.get("1.0", "end-1c")
        if not text.strip() and not messagebox.askyesno("空章", "正文是空的，也照样存？"):
            return
        if not self.path:
            prefix = (re.match(r"[CS]", self.key) or ["C"])[0]
            name = ("%s%d %s.md" % (prefix, self.num, self.cname)) if self.cname else ("%s%d.md" % (prefix, self.num))
            d = os.path.join(self.book, "正文")
            os.makedirs(d, exist_ok=True)
            self.path = os.path.join(d, name)
        if self.sealed:
            ok = messagebox.askyesno(
                "这一章已封版",
                "%s 已经有监工签名。\n\n改正文会让签名失效（复验会报「正文在盖章后被改」）。\n列表里这一章会变成「改过·待重签」，等重新监工盖章。\n\n继续保存？" % self.key)
            if not ok:
                return
        if self.path and os.path.exists(self.path) and self.mtime0:
            try:
                mt = os.path.getmtime(self.path)
            except Exception:
                mt = 0
            if mt > self.mtime0 + 1:
                if not messagebox.askyesno(
                        "别处改过这一章",
                        "这个文件在你打开之后被别处改过（可能是另一个窗口，或别的程序）。\n\n"
                        "现在保存会盖掉那边的改动。继续？"):
                    return
        old_hz = 0
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                    old_hz = len(CN_RE.findall(f.read()))
            except Exception:
                pass
            bak_dir = os.path.join(self.book, "正文", "_备份")
            os.makedirs(bak_dir, exist_ok=True)
            ts = time.strftime("%Y%m%d-%H%M%S")
            bak = os.path.join(bak_dir, "%s %s.md" % (self.key, ts))
            try:
                with open(bak, "w", encoding="utf-8", newline="\n") as f:
                    with open(self.path, "r", encoding="utf-8", errors="replace") as g:
                        f.write(g.read())
            except Exception:
                pass
        body = text.rstrip("\n") + "\n" if text.strip() else ""
        try:
            with open(self.path, "w", encoding="utf-8", newline="\n") as f:
                f.write(body)
        except Exception as e:
            messagebox.showerror("存不进去", "%s\n\n文件可能被别的程序占着。" % e)
            return
        self.dirty = False
        self.txt.edit_modified(False)
        try:
            self.mtime0 = os.path.getmtime(self.path)
        except Exception:
            self.mtime0 = 0
        new_hz = len(CN_RE.findall(body))
        self._log_edit(old_hz, new_hz)
        if self.sealed:
            self.sealed = False
            self.lbl_seal.configure(text="改过封版章 · 需重签", bg=ORANGE)
        self.refresh_stats()
        self.app.refresh()
        self.app.set_status("已保存 %s（%d 汉字，%+d）" % (self.key, new_hz, new_hz - old_hz))
        if then_check:
            self.app.run_cmd(["workbench.py", "check", self.book, self.key], "机检 %s" % self.key)
            self.app.lift()

    def _log_edit(self, old_hz, new_hz):
        p = os.path.join(self.book, "流水", "编辑记录.md")
        new_file = not os.path.exists(p)
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                if new_file:
                    f.write("# 编辑记录\n\n> 手改正文的流水，一行一条。封版章改动会记「签名失效」。\n\n")
                f.write("- %s %s 手改正文：%d → %d 汉字（%+d）%s\n" % (
                    time.strftime("%Y-%m-%d %H:%M"), self.key, old_hz, new_hz,
                    new_hz - old_hz, "，封版签名失效" if self.sealed else ""))
        except Exception:
            pass

    def external(self):
        if self.path and os.path.exists(self.path):
            os.startfile(self.path)

    def on_close(self):
        if self.dirty:
            r = messagebox.askyesnocancel("还没存", "这一章改了没存。关掉就丢。\n\n要保存吗？")
            if r is None:
                return
            if r:
                self.save()
                if self.dirty:
                    return
        self.destroy()


# ---------------------------------------------------------------- 续写窗口
class ContinueWin(tk.Toplevel):
    """填一次接口，就能按卷往下写：每章写完机检，不过就带问题重写。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.book = app.book
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.running = False
        self.title("续写一卷 · %s" % book_title(self.book))
        self.configure(bg=BG)
        w = 880
        h = min(660, self.winfo_screenheight() - 90)
        self.geometry("%dx%d+%d+%d" % (w, h, max(10, (self.winfo_screenwidth() - w) // 2), 40))
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        cfg = cw.api_cfg()
        self.v_url = tk.StringVar(value=cfg["base_url"])
        self.v_key = tk.StringVar(value=cfg["api_key"])
        self.v_model = tk.StringVar(value=cfg["model"])
        self.v_n = tk.StringVar(value="10")
        self.v_retry = tk.StringVar(value="1")
        self.v_from = tk.StringVar(value="")

        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 4))
        tk.Label(head, text="续写一卷", font=("Microsoft YaHei UI", 15, "bold"),
                 fg=INK, bg=BG).pack(anchor="w")
        todo = cw.pick_chapters(self.book, n=12)
        if todo:
            sub = "这本书待写：%s" % "、".join(c[0] for c in todo)
        else:
            sub = ("这本书场景卡规划了 %d 章，已经全有正文了。续写只往空位写；"
                   "要重写某一章，先在编辑器里改，或把那个章节文件删掉再来。"
                   % len(cw.scan_plan(self.book)))
        tk.Label(head, text=sub, font=FONT_S, fg=MUTED, bg=BG, wraplength=820,
                 justify="left").pack(anchor="w", pady=(2, 0))

        # 接口
        card = tk.Frame(self, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="x", padx=18, pady=(8, 0))
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="x", padx=12, pady=10)
        tk.Label(inner, text="接口（OpenAI 兼容：豆包方舟 / DeepSeek / 通义 / Kimi 都行，只存在这台机器上）",
                 font=FONT_S, fg=MUTED, bg=CARD).pack(anchor="w")
        r1 = tk.Frame(inner, bg=CARD)
        r1.pack(fill="x", pady=(4, 0))
        tk.Label(r1, text="地址", font=FONT_S, fg=MUTED, bg=CARD, width=5).pack(side="left")
        tk.Entry(r1, textvariable=self.v_url, font=FONT_S, bg="#ffffff", fg=INK, relief="flat",
                 highlightbackground=LINE, highlightthickness=1,
                 insertbackground=INK).pack(side="left", fill="x", expand=True, ipady=4)
        r2 = tk.Frame(inner, bg=CARD)
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="密钥", font=FONT_S, fg=MUTED, bg=CARD, width=5).pack(side="left")
        self.ent_key = tk.Entry(r2, textvariable=self.v_key, font=FONT_S, bg="#ffffff", fg=INK,
                                relief="flat", highlightbackground=LINE, highlightthickness=1,
                                insertbackground=INK, show="*")
        self.ent_key.pack(side="left", fill="x", expand=True, ipady=4)
        self.var_show = tk.BooleanVar(value=False)
        tk.Checkbutton(r2, text="显示", variable=self.var_show, command=self._toggle_key,
                       bg=CARD, fg=MUTED, font=FONT_S, activebackground=CARD,
                       selectcolor=CARD, bd=0).pack(side="left", padx=(6, 0))
        tk.Label(r2, text="模型", font=FONT_S, fg=MUTED, bg=CARD, width=5).pack(side="left", padx=(8, 0))
        tk.Entry(r2, textvariable=self.v_model, font=FONT_S, bg="#ffffff", fg=INK, relief="flat",
                 highlightbackground=LINE, highlightthickness=1, insertbackground=INK,
                 width=22).pack(side="left", ipady=4)

        r3 = tk.Frame(inner, bg=CARD)
        r3.pack(fill="x", pady=(8, 0))
        for t, var, wd in (("本次写几章", self.v_n, 5), ("每章最多重写", self.v_retry, 4),
                           ("从哪章起（可空）", self.v_from, 8)):
            tk.Label(r3, text=t, font=FONT_S, fg=MUTED, bg=CARD).pack(side="left", padx=(0, 4))
            tk.Entry(r3, textvariable=var, font=FONT_S, bg="#ffffff", fg=INK, relief="flat",
                     highlightbackground=LINE, highlightthickness=1, insertbackground=INK,
                     width=wd).pack(side="left", ipady=3, padx=(0, 12))
        ttk.Button(r3, text="测试接口", command=self.test_api, width=9).pack(side="left")
        ttk.Button(r3, text="保存设置", command=self.save_api, width=9).pack(side="left", padx=4)

        # 按钮
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=18, pady=(10, 0))
        self.btn_start = tk.Button(bar, text="开始续写", command=self.start,
                                   font=("Microsoft YaHei UI", 10, "bold"), fg="#ffffff", bg=GREEN,
                                   activebackground="#175445", activeforeground="#ffffff",
                                   relief="flat", bd=0, padx=20, pady=7, cursor="hand2")
        self.btn_start.pack(side="left")
        self.btn_stop = tk.Button(bar, text="中止", command=self.stop, state="disabled",
                                  font=FONT_S, relief="flat", bd=0, padx=14, pady=6,
                                  bg="#e9e3d6", fg=INK, cursor="hand2")
        self.btn_stop.pack(side="left", padx=6)
        self.lbl_state = tk.Label(bar, text="没在跑", font=FONT_S, fg=MUTED, bg=BG)
        self.lbl_state.pack(side="left", padx=10)

        # 日志
        box = tk.Frame(self, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="both", expand=True, padx=18, pady=(10, 14))
        self.log = tk.Text(box, bg="#fbf8f1", fg=INK, font=("Consolas", 9), relief="flat",
                           bd=0, wrap="word", padx=10, pady=8, state="disabled")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.log.yview)
        sb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.configure(yscrollcommand=sb.set)
        self.log.tag_configure("ok", foreground=GREEN)
        self.log.tag_configure("bad", foreground=ORANGE)
        self.log.tag_configure("dim", foreground=MUTED)

        self._write("接口填一次就记住了。密钥只写在本机的 .workbench_gui.json，不发到别处。\n")

    # ---- 小件
    def _toggle_key(self):
        self.ent_key.configure(show="" if self.var_show.get() else "*")

    def _write(self, s, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", s if s.endswith("\n") else s + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def save_api(self):
        try:
            cw.set_api_cfg(self.v_url.get(), self.v_key.get(), self.v_model.get())
            self._write("设置已保存。", "dim")
        except Exception as e:
            self._write("保存失败：%s" % e, "bad")

    def test_api(self):
        self.save_api()
        self._write("正在连接口…", "dim")

        def job():
            try:
                t = cw.call_api([{"role": "user", "content": "只回两个字：通了"}], max_tokens=16)
                self.q.put(("log", ("接口通了，模型回：%s" % t.strip()[:40], "ok")))
            except Exception as e:
                self.q.put(("log", ("接口不通：%s" % e, "bad")))

        threading.Thread(target=job, daemon=True).start()
        self.after(120, self._drain)

    def start(self):
        if self.running:
            return
        self.save_api()
        cfg = cw.api_cfg()
        if not (cfg["base_url"] and cfg["api_key"] and cfg["model"]):
            messagebox.showwarning("接口没填全", "地址、密钥、模型名三样都要填。")
            return
        try:
            n = max(1, min(50, int(self.v_n.get() or 10)))
            retry = max(0, min(3, int(self.v_retry.get() or 1)))
        except Exception:
            messagebox.showwarning("数字不对", "写几章、重写次数都填整数。")
            return
        start_key = (self.v_from.get() or "").strip() or None
        ok, why = cw.readiness(self.book, (cw.pick_chapters(self.book, n=1) or [("C1", "", 0)])[0][0])
        if not ok:
            messagebox.showwarning("还不能写", why)
            return
        self.running = True
        self.stop_evt.clear()
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.lbl_state.configure(text="在跑", fg=GREEN)
        self._write("\n开始：最多 %d 章，每章最多重写 %d 次。" % (n, retry), "dim")

        def job():
            try:
                cw.run(self.book, start_key, n, retry,
                       log=lambda s: self.q.put(("log", (s, None))), stop=self.stop_evt)
            except Exception as e:
                self.q.put(("log", ("出错了：%s" % e, "bad")))
            self.q.put(("done", None))

        threading.Thread(target=job, daemon=True).start()
        self.after(120, self._drain)

    def stop(self):
        self.stop_evt.set()
        self._write("已叫停，等当前这一章收尾。", "bad")

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    text, tag = payload
                    if not tag:
                        if text.strip().startswith("✓"):
                            tag = "ok"
                        elif text.strip().startswith("✗") or "没过" in text:
                            tag = "bad"
                        elif text.startswith("==="):
                            tag = "dim"
                    self._write(text, tag)
                else:
                    self.running = False
                    self.btn_start.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
                    self.lbl_state.configure(text="跑完了", fg=MUTED)
                    self.app.refresh()
                    self._write("—— 这一轮结束，已刷新看板。没过关的章在 正文/_未过/ 里。", "dim")
                    return
        except queue.Empty:
            pass
        if self.running:
            self.after(120, self._drain)

    def on_close(self):
        if self.running:
            if not messagebox.askokcancel("还在写", "现在关会停在这一章。确定关？"):
                return
            self.stop_evt.set()
        self.destroy()


# ---------------------------------------------------------------- 模型横评窗口
class BenchWin(tk.Toplevel):
    """同一章卡，几个模型各写一遍，用这本书的机检当尺子。"""
    COLS = (("label", "模型", 150), ("ok", "一遍过", 60), ("n", "遍数", 50),
            ("secs", "用时", 62), ("hanzi", "汉字", 60), ("dial", "对话", 52),
            ("sent", "均句", 50), ("verdict", "机检", 56), ("probs", "卡在哪", 320))

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.book = app.book
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.running = False
        self.rows = []
        self.title("模型横评 · %s" % book_title(self.book))
        self.configure(bg=BG)
        w, h = 940, min(700, self.winfo_screenheight() - 80)
        self.geometry("%dx%d+%d+%d" % (w, h, max(10, (self.winfo_screenwidth() - w) // 2), 36))
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 2))
        tk.Label(head, text="模型横评", font=("Microsoft YaHei UI", 15, "bold"), fg=INK,
                 bg=BG).pack(anchor="w")
        tk.Label(head, text="同一章卡各写一版，比谁一遍过机检。不写真书：在临时目录里复制 story-bible 当试验田，跑完删掉。",
                 font=FONT_S, fg=MUTED, bg=BG, wraplength=880, justify="left").pack(anchor="w", pady=(2, 0))

        # 参数
        bar = tk.Frame(self, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        bar.pack(fill="x", padx=18, pady=(8, 0))
        row = tk.Frame(bar, bg=CARD)
        row.pack(fill="x", padx=12, pady=9)
        tk.Label(row, text="拿哪一章的章卡", font=FONT_S, fg=MUTED, bg=CARD).pack(side="left")
        self.v_key = tk.StringVar(value=self._default_key())
        tk.Entry(row, textvariable=self.v_key, font=FONT_S, bg="#ffffff", fg=INK, relief="flat",
                 highlightbackground=LINE, highlightthickness=1, insertbackground=INK,
                 width=10).pack(side="left", padx=6, ipady=3)
        tk.Label(row, text="每模型最多重写", font=FONT_S, fg=MUTED, bg=CARD).pack(side="left", padx=(12, 0))
        self.v_retry = tk.StringVar(value="0")
        tk.Entry(row, textvariable=self.v_retry, font=FONT_S, bg="#ffffff", fg=INK, relief="flat",
                 highlightbackground=LINE, highlightthickness=1, insertbackground=INK,
                 width=4).pack(side="left", padx=6, ipady=3)
        tk.Label(row, text="（填 0 = 只比一遍过）", font=FONT_S, fg=MUTED, bg=CARD).pack(side="left")

        tk.Label(self, text="模型清单：一行一个。「只写模型名」用全局接口，「标签|模型名」给个短名，「标签|地址|密钥|模型名」跨平台用。",
                 font=FONT_S, fg=MUTED, bg=BG).pack(anchor="w", padx=20, pady=(8, 2))
        box = tk.Frame(self, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="x", padx=18)
        self.txt_models = tk.Text(box, height=5, bg="#fbf8f1", fg=INK, font=("Consolas", 9),
                                  relief="flat", bd=0, wrap="none", padx=8, pady=6)
        self.txt_models.pack(side="left", fill="x", expand=True)
        self.txt_models.insert("1.0", self._default_models())
        sb = ttk.Scrollbar(box, orient="vertical", command=self.txt_models.yview)
        sb.pack(side="right", fill="y")
        self.txt_models.configure(yscrollcommand=sb.set)

        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", padx=18, pady=(10, 0))
        self.btn_start = tk.Button(btns, text="开始横评", command=self.start,
                                   font=("Microsoft YaHei UI", 10, "bold"), fg="#ffffff", bg=GREEN,
                                   activebackground="#175445", activeforeground="#ffffff",
                                   relief="flat", bd=0, padx=20, pady=7, cursor="hand2")
        self.btn_start.pack(side="left")
        self.btn_stop = tk.Button(btns, text="中止", command=self.stop, state="disabled",
                                  font=FONT_S, relief="flat", bd=0, padx=14, pady=6,
                                  bg="#e9e3d6", fg=INK, cursor="hand2")
        self.btn_stop.pack(side="left", padx=6)
        self.btn_save = tk.Button(btns, text="存报告到 流水/", command=self.save_report, state="disabled",
                                  font=FONT_S, relief="flat", bd=0, padx=14, pady=6,
                                  bg="#e9e3d6", fg=INK, cursor="hand2")
        self.btn_save.pack(side="left")
        self.lbl_state = tk.Label(btns, text="填好清单再开始", font=FONT_S, fg=MUTED, bg=BG)
        self.lbl_state.pack(side="left", padx=10)

        # 结果 / 日志
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=18, pady=(10, 14))
        f1 = tk.Frame(self.nb, bg=CARD)
        f2 = tk.Frame(self.nb, bg=CARD)
        self.nb.add(f1, text="结果")
        self.nb.add(f2, text="日志")

        self.tree = ttk.Treeview(f1, columns=[c[0] for c in self.COLS], show="headings",
                                 selectmode="browse")
        for k, t, wd in self.COLS:
            self.tree.heading(k, text=t)
            self.tree.column(k, width=wd, anchor="w" if k in ("label", "probs") else "center")
        tsb = ttk.Scrollbar(f1, orient="vertical", command=self.tree.yview)
        tsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.bind("<Double-1>", self.show_text)
        self.tree.tag_configure("ok", foreground=GREEN)
        self.tree.tag_configure("bad", foreground=ORANGE)

        self.log = tk.Text(f2, bg="#fbf8f1", fg=INK, font=("Consolas", 9), relief="flat", bd=0,
                           wrap="word", padx=10, pady=8, state="disabled")
        lsb = ttk.Scrollbar(f2, orient="vertical", command=self.log.yview)
        lsb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.tag_configure("ok", foreground=GREEN)
        self.log.tag_configure("bad", foreground=ORANGE)
        self.log.tag_configure("dim", foreground=MUTED)

    # ---- 默认值
    def _default_key(self):
        pick = cw.pick_chapters(self.book, n=1)
        if pick:
            return pick[0][0]
        chs = scan_chapters(self.book)
        return chs[-1]["key"] if chs else "C1"

    def _default_models(self):
        cfg = cw.api_cfg()
        lines = ["# 一行一个。# 开头的行不算数",
                 "# 只写模型名 → 地址和密钥沿用「续写一卷」里填的那套",
                 "# 标签|模型名 → 结果表里显示短名",
                 "# 标签|地址|密钥|模型名 → 跨平台比（一个方舟一个 DeepSeek）"]
        if cfg["model"]:
            lines.append("%s|%s" % (cfg["model"], cfg["model"]))
        else:
            lines.append("# 还没填接口。先去「续写一卷」把地址和密钥填好，再回这里填模型名")
            lines.append("# 例：主写手|doubao-seed-1-6-250615")
        return "\n".join(lines)

    def _write(self, s, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", s if s.endswith("\n") else s + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---- 跑
    def start(self):
        if self.running:
            return
        lines = self.txt_models.get("1.0", "end").splitlines()
        models = mbench.parse_models(lines, cw.api_cfg())
        if not models:
            messagebox.showwarning("清单是空的", "一行一个模型名，至少填一个。")
            return
        key = (self.v_key.get() or "").strip().upper()
        if not re.match(r"^[CS]\d+$", key):
            messagebox.showwarning("章号不对", "写成 C243 这样。")
            return
        try:
            retry = max(0, min(3, int(self.v_retry.get() or 0)))
        except Exception:
            retry = 0
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        self.running = True
        self.stop_evt.clear()
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.btn_save.configure(state="disabled")
        self.lbl_state.configure(text="在跑", fg=GREEN)
        self.nb.select(1)
        self._write("横评 %s，%d 个模型，每模型最多重写 %d 次。" % (key, len(models), retry), "dim")
        self._write("注意：横评只跑机检，不跑跨章查重（单章跟谁比都没意义）。", "dim")

        def job():
            try:
                rows = mbench.bench(self.book, key, models, retry=retry,
                                    log=lambda s: self.q.put(("log", (s, None))),
                                    stop=self.stop_evt)
                self.q.put(("rows", rows))
            except Exception as e:
                self.q.put(("log", ("出错了：%s" % e, "bad")))
            self.q.put(("done", None))

        threading.Thread(target=job, daemon=True).start()
        self.after(120, self._drain)

    def stop(self):
        self.stop_evt.set()
        self._write("已叫停，等当前这个模型收尾。", "bad")

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    text, tag = payload
                    if not tag:
                        if text.startswith("====="):
                            tag = "dim"
                        elif "需改" in text:
                            tag = "bad"
                        elif "过，" in text:
                            tag = "ok"
                    self._write(text, tag)
                elif kind == "rows":
                    self.rows = payload or []
                    self._fill_tree()
                else:
                    self.running = False
                    self.btn_start.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
                    if self.rows:
                        self.btn_save.configure(state="normal")
                        self.lbl_state.configure(text="跑完了，双击行看正文", fg=MUTED)
                        self.nb.select(0)
                    else:
                        self.lbl_state.configure(text="没跑出结果", fg=MUTED)
                    return
        except queue.Empty:
            pass
        if self.running:
            self.after(120, self._drain)

    def _fill_tree(self):
        for r in self.rows:
            self.tree.insert("", "end", values=(
                "%s（%s）" % (r["label"], r["model"]),
                "是" if r["first_ok"] else "否",
                r["n"], "%ss" % r["secs"], r["hanzi"], "%d%%" % r["dial"],
                "%.1f" % r["sent"], r["verdict"],
                (r["probs"][0][:34] if r["probs"] else "—")),
                tags=("ok" if r["verdict"] == "过" else "bad",))

    def show_text(self, _evt=None):
        sel = self.tree.selection()
        if not sel or not self.rows:
            return
        idx = self.tree.index(sel[0])
        if idx >= len(self.rows):
            return
        r = self.rows[idx]
        win = tk.Toplevel(self)
        win.title("%s · %s · 第 %d 版" % (r["label"], r["model"], r["n"]))
        win.configure(bg=BG)
        win.geometry("760x600")
        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(top, text="机检：%s · 一遍过：%s · 汉字 %d · 对话 %d%% · 均句 %.1f" % (
            r["verdict"], "是" if r["first_ok"] else "否", r["hanzi"], r["dial"], r["sent"]),
            font=FONT_S, fg=INK, bg=BG).pack(side="left")
        ttk.Button(top, text="关", command=win.destroy, width=4).pack(side="right")
        box = tk.Frame(win, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="both", expand=True, padx=14, pady=10)
        t = tk.Text(box, bg="#fbf8f1", fg=INK, font=("Microsoft YaHei UI", 10), relief="flat",
                    bd=0, wrap="word", padx=12, pady=10)
        sb = ttk.Scrollbar(box, orient="vertical", command=t.yview)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.configure(yscrollcommand=sb.set)
        t.insert("1.0", r["text"])
        t.configure(state="disabled")

    def save_report(self):
        if not self.rows:
            return
        key = (self.v_key.get() or "").strip().upper()
        d = os.path.join(self.book, "流水")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "横评-%s-%s.md" % (key, time.strftime("%Y%m%d-%H%M")))
        with open(path, "w", encoding="utf-8") as f:
            f.write(mbench.report_md(self.book, key, self.rows))
        self._write("报告已存：%s" % path, "ok")
        messagebox.showinfo("存好了", path)

    def on_close(self):
        if self.running:
            if not messagebox.askokcancel("还在跑", "现在关会停在这个模型。确定关？"):
                return
            self.stop_evt.set()
        self.destroy()


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "--exec":
        paths.run_script(argv[1], argv[2:])
        return
    book, pos = None, None
    for i, a in enumerate(argv):
        if a == "--book" and i + 1 < len(argv):
            book = argv[i + 1]
        if a == "--pos" and i + 1 < len(argv):
            try:
                x, y = argv[i + 1].split(",")
                pos = (int(x), int(y))
            except Exception:
                pos = None
    if "--selftest" in argv:
        i = argv.index("--selftest")
        bk = argv[i + 1] if i + 1 < len(argv) else book
        key = argv[i + 2] if i + 2 < len(argv) else "C243"
        app = App(bk, pos)
        app.attributes("-topmost", True)
        app.after(1200, lambda: app.run_cmd(["workbench.py", "check", app.book, key], "机检选中章"))
        app.after(12000, app.destroy)
        app.mainloop()
        return
    app = App(book, pos)
    app.mainloop()


if __name__ == "__main__":
    main()







