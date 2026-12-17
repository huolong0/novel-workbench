#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""novel-workbench v0 —— AI 写小说的防崩执行器

只管三件事：状态外置、每章可判、账本可追。
不生成正文。正文由写作角色（人或 agent）写，本工具负责出交接单、做机检、抽事实、报漂移。

用法：
    python workbench.py plan   <书目录>
    python workbench.py brief  <书目录> S3        # 出交接单（六样）
    python workbench.py check  <书目录> [S3|--all]
    python workbench.py extract<书目录> S3        # 抽候选事实，写到 流水/facts-S3.md
    python workbench.py apply  <书目录> S3 [--write]
    python workbench.py dash   <书目录>
    python workbench.py report <书目录>
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ---------------------------------------------------------------- 口径

MODAL = "啊呢吧嘛呗呀哦"
BANNED = ["仿佛", "彷佛", "似乎", "一丝", "一抹", "像要", "好像要", "像是在",
          "不由得", "不禁", "隐隐", "莫名", "某种", "像在说", "像是要"]
ABSTRACT = ["命运", "人生", "孤独", "成长", "岁月", "宿命", "人性", "灵魂", "归宿",
            "沧桑", "尊严", "自由", "宿命感", "氛围", "气场"]

UNITS = "尺寸米公分块元万步间颗张把根斤杯岁天年月"

# 儿化：只查三类明确错用，宁可漏，不许吵。白名单里的“儿”不是儿化。
ERHUA_WHITE = ["儿童", "女儿", "婴儿", "孤儿", "幼儿园", "儿歌", "儿时", "患儿",
               "育儿", "儿科", "儿孙", "男儿", "健儿", "胎儿", "儿女", "儿戏",
               "儿化", "儿媳妇", "孤儿院"]
ERHUA_ADJ = ["高兴", "难受", "漂亮", "安静", "热闹", "暖和", "凉快", "干净",
             "舒服", "着急", "生气", "明白", "清楚", "认真", "仔细", "轻松", "痛快"]
ERHUA_ABS = ["紧张", "孤独", "沉默", "命运", "梦想", "气氛", "情绪", "心情",
             "回忆", "压抑", "兴奋", "失落", "自豪", "温柔", "痛苦", "幸福", "绝望"]

# 名词池：只数“可摸可数”的实物。命中/百字低于线，说明句子在空转。
NOUN_POOL = """铁架 铁皮 铁锹 铁盒 铁丝 麻线 搪瓷缸 铜片 铜板 角子 磅秤 拐杖 车灯 车轴
油纸 砖缝 青砖 门闩 木楔 砂纸 铆钉 螺丝 扳手 钳子 焊条 电瓶 灯泡 开关 电线 插头
轮胎 钢圈 链条 皮带 水管 阀门 垫片 轴承 漆皮 木屑 刨花 锯末 煤渣 炭 火柴 蜡烛
油灯 灯芯 灯罩 布条 胶布 麻袋 纸箱 报纸 账簿 账页 册页 砚台 印泥 毛笔 木牌 号牌
封条 朱砂 印章 存根 单据 收据 纸角 抽屉 柜底 柜门 锁 钥匙 凳子 板凳 长案 案面
桌沿 门槛 门框 门缝 巷口 墙根 后墙 棚屋 挡墙 屋檐 瓦 台阶 廊柱 柱子 神像 像座
底座 裂缝 接缝 缺耳 香火 供果 供桌 尸 棺材 薄棺 封土 碑 坑 土 灰呢子 大衣 袖口
布鞋 鞋底 脚印 日影 窗影 影子"""
NOUNS = [w for w in NOUN_POOL.split() if w]

TIC_CAP = 1          # 同一句口癖每章上限
DLG_AVG_MIN = 8      # 对话块平均字数下限（低于就是“碎对话”）
NOUN_MIN = 2.0       # 物件密度下限（每百字）

EXPLAIN_PAT = [r"他知道[，,]", r"他明白[，,]", r"他清楚[，,]", r"这意味着", r"也就是说",
               r"换句话说", r"不是因为[^。]{0,20}而是", r"这才是", r"说到底", r"本质上"]
TRIAD_PAT = r"第一[下针次回][，,][\s\S]{0,60}第二[下针次回]"

TIME_PAT = [
    (r"[一二三四五六七八九十]+月初[一二三四五六七八九十]+", "日期"),
    (r"第[一二三四五六七八九十]+天", "相对日"),
    (r"次[日早上下晚]", "相对日"),
    (r"前[天年]|昨[天日晚]|今[天早]|当天", "相对日"),
    (r"\d{1,2}[:：]\d{2}", "时刻"),
    (r"二十年前|三十年前|那年|当年|那阵子", "过去"),
]

# 身体部位词：只查「部位+动词」复用，不查词本身。设定锚点（掌心压神域、胸口纹、掌心刻号/朝上）不进计数。
BODY_PARTS = ("掌心", "指尖", "指节", "指腹", "虎口", "肘弯", "眉头", "喉咙", "后颈", "后脑", "耳根")
BODY_VERBS = ("搭", "碰", "压", "出", "蹭", "点", "捻", "捏", "敲", "停", "按", "收", "抹", "搓",
              "掂", "攥", "汗", "湿", "热", "麻", "松", "勾", "扣", "抵", "顶", "摩", "掐", "挠", "抓")
BODY_ANCHOR = re.compile(
    r"掌心(?:压上|按上|压在|按在|朝上|对着|刻|透出|铺开|出来|号)"
    r"|胸口(?:那道|纹|淡金|浅痕|裂缝|起伏|那片光)")
BODY_MOTION = re.compile(
    r"(" + "|".join(BODY_PARTS) + r")"
    r"(?:[^。！？\n，]{0,4})(" + "|".join(BODY_VERBS) + r")")
BODY_MOTION_CAP = 3   # 同一「部位+动词」搭配全书出现 ≥3 次即报（提示级）

def body_motion_hits(raw):
    """抓「部位+动词」复用，排除设定锚点。返回 {部位+动词: 次数}。"""
    txt = BODY_ANCHOR.sub(" ", raw)
    hits = {}
    for m in BODY_MOTION.finditer(txt):
        k = m.group(1) + m.group(2)
        hits[k] = hits.get(k, 0) + 1
    return hits

# 转述填表：整段把对话压成第三人称转述，无一句引号原话
SPEECH_VERB = re.compile(r"[说问答讲道]")
QUOTE_MARK = re.compile(r"[“”「」『』]")

DUMP_MIN = 40        # 转述填表：段落字数下限

def narration_dump(body):
    """段落 ≥DUMP_MIN 字、无引号、含 ≥3 个「说/问/答/道/讲」→ 疑似转述填表。"""
    out = []
    for pa in body.split("\n"):
        p = pa.strip()
        if len(p) < DUMP_MIN:
            continue
        if QUOTE_MARK.search(p):
            continue
        if len(SPEECH_VERB.findall(p)) >= 3:
            out.append(p[:40])
    return out

# 跨章逐字复用：连续 ≥18 字完全相同（神像段这类「固定陈设」最容易整段照搬）
DUP_WIN = 18
DUP_IGNORE = ("神像", "铁筐", "铜线", "铁锹", "泥金", "木楔", "底座", "麻绳")

def dup_scan(texts):
    """texts: [(sid, 清洗后正文body)] → [(片段, [章号...])]，只留跨章重复。"""
    seen = {}
    for sid, body in texts:
        b = clean(body)
        for i in range(0, len(b) - DUP_WIN + 1):
            sh = b[i:i + DUP_WIN]
            d = seen.setdefault(sh, [])
            if sid not in d:
                d.append(sid)
    hits = [(sh, sids) for sh, sids in seen.items() if len(sids) >= 3]
    hits.sort(key=lambda x: -len(x[1]))
    # 相邻片段合并：同一组长句被切成多个 shingle，只留代表
    out = []
    for sh, sids in hits:
        if any(sh[:10] in o[0] or o[0][:10] in sh for o in out):
            continue
        out.append((sh, sids))
    return out[:8]

# ---------------------------------------------------------------- 基础

def read(p):
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def clean(t):
    return re.sub(r"\s", "", t)


def body_of(raw):
    """去掉标题行、去掉 markdown 表格行，作为计字与检查口径。"""
    lines = [l for l in raw.splitlines() if not l.startswith("#") and not l.strip().startswith("|")]
    return "\n".join(lines)


def sentences(t):
    out = []
    for p in re.split(r"(?<=[。！？])|\n+", t):
        s = p.strip().strip("“").strip("”").strip()
        if s:
            out.append(s)
    return out


def words(t):
    return len(clean(t))


# ---------------------------------------------------------------- 账本 schema
# 表头即契约。列不对、键重复、场景不存在，ledger check 直接报错。

LEDGER = {
    "timeline": dict(file="时间线.csv", name="时间线", key="场景",
                     cols=["场景", "内文时间", "关键事件", "人物状态"]),
    "resources": dict(file="资源.csv", name="资源", key="项",
                      cols=["项", "现状"]),
    "knowledge": dict(file="知情范围.csv", name="知情范围", key="事实",
                      cols=["事实", "谁知道", "谁不知道", "起始章"]),
    "canon": dict(file="已用设定.csv", name="已用设定", key="设定",
                  cols=["设定", "首次出现章"]),
    "changes": dict(file="变更记录.csv", name="变更记录", key=None,
                    cols=["时间", "章", "改动", "原因"]),
}


class Book:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        if not os.path.isdir(self.root):
            die("书目录不存在：%s" % self.root)
        self.bible = os.path.join(self.root, "story-bible")
        self.flow = os.path.join(self.root, "流水")
        os.makedirs(self.flow, exist_ok=True)
        self.chapters = self._chapters()
        self.ledger = self._load_ledger()
        self.timeline = self._sec("timeline", "账本.md", "时间线")
        self.resources = self._sec("resources", "账本.md", "资源")
        self.knows = self._sec("knowledge", "账本.md", "知情范围")
        self.foreshadow = self._foreshadow()
        self.cast = self._cast()

    def _load_ledger(self):
        d = {}
        for sec, spec in LEDGER.items():
            p = os.path.join(self.bible, "ledger", spec["file"])
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8-sig", newline="") as f:
                    d[sec] = [r for r in csv.DictReader(f)]
        return d

    def _sec(self, sec, md, section):
        """结构化账本优先，没有才回落到 账本.md 的表格。"""
        if self.ledger.get(sec):
            return [[(r.get(c) or "") for c in LEDGER[sec]["cols"]] for r in self.ledger[sec]]
        return self._table(md, section)

    # ---- 章节
    def _chapters(self):
        chs = []
        card = os.path.join(self.bible, "场景卡.md")
        if os.path.exists(card):
            for m in re.finditer(r"^##\s+([SC]?\d+[^（(\n]*?)（约?\s*(\d+)\s*字）",
                                 read(card), re.M):
                chs.append(dict(id=m.group(1).strip(), title=m.group(1).strip(),
                                sid=re.match(r"[SC]?\d+", m.group(1).strip()).group(0),
                                target=int(m.group(2)), fields={}))
            # 抓每个章节下的表格字段
            text = read(card)
            blocks = re.split(r"^##\s+", text, flags=re.M)[1:]
            for b in blocks:
                head = b.splitlines()[0]
                m = re.match(r"([SC]?\d+[^（(\n]*?)（约?\s*(\d+)\s*字）", head)
                if not m:
                    continue
                cid = m.group(1).strip()
                fields = {}
                for line in b.splitlines():
                    mm = re.match(r"\|\s*([^|]+?)\s*\|\s*([^|]*)\|", line)
                    if mm and mm.group(1) not in ("字段", "---"):
                        fields[mm.group(1).strip()] = mm.group(2).strip()
                for c in chs:
                    if c["id"] == cid:
                        c["fields"] = fields
        return chs

    def chapter_file(self, cid):
        src = os.path.join(self.root, "正文")
        if not os.path.isdir(src):
            return None
        key = self.sid_of(cid)
        for p in glob.glob(os.path.join(src, "*.md")):
            if os.path.basename(p).startswith(key):
                return p
        return None

    def sid_of(self, cid):
        c = next((x for x in self.chapters if cid in (x["id"], x["sid"])), None)
        if c:
            return c["sid"]
        m = re.match(r"[SC]?\d+", str(cid))
        return m.group(0) if m else str(cid)

    def find(self, cid):
        return next((x for x in self.chapters if cid in (x["id"], x["sid"])), None)

    def prev_of(self, cid):
        sid = self.sid_of(cid)
        ids = [c["sid"] for c in self.chapters]
        if sid not in ids:
            return None
        i = ids.index(sid)
        return self.chapters[i - 1] if i > 0 else None

    # ---- 账本表格
    def _table(self, fname, section):
        p = os.path.join(self.bible, fname)
        if not os.path.exists(p):
            return []
        text = read(p)
        m = re.search(r"^##\s*%s\s*$([\s\S]*?)(?=^##\s|\Z)" % section, text, re.M)
        if not m:
            return []
        rows = []
        for line in m.group(1).splitlines():
            if line.strip().startswith("|") and not re.match(r"\|[-\s|:]+\|", line):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if cells and cells[0] not in ("场景", "项", "事实", "—"):
                    rows.append(cells)
        return rows

    def _foreshadow(self):
        p = os.path.join(self.bible, "伏笔表.csv")
        if not os.path.exists(p):
            return []
        with open(p, "r", encoding="utf-8-sig", newline="") as f:
            return [r for r in csv.DictReader(f) if (r.get("编号") or "").strip()]

    def _cast(self):
        p = os.path.join(self.bible, "人物卡.md")
        if not os.path.exists(p):
            return {}
        text = read(p)
        cast = {}
        for b in re.split(r"^##\s+", text, flags=re.M)[1:]:
            head = b.splitlines()[0].strip()
            name = re.sub(r"^\d+\s*[\.、]?\s*", "", head).split("（")[0].split("(")[0].strip()
            if not name or len(name) > 6 or " " in name:
                continue
            fps = []
            # 找 “### 语言指纹” 段
            sec = re.search(r"^###\s*语言指纹\s*$([\s\S]*?)(?=^###\s|\Z)", b, re.M)
            for line in (sec.group(1) if sec else b).splitlines():
                if not re.search(r"口癖|用词|必称|口头", line):
                    continue
                fps += re.findall(r"“([^”]{2,12})”", line)
                tail = re.split(r"[：:](?!//)", line, maxsplit=1)
                if len(tail) > 1 and not re.search(r"“", tail[1]):
                    for t in re.split(r"[、／/,]", tail[1]):
                        t = t.strip().strip("。")
                        if 2 <= len(t) <= 4 and re.fullmatch(r"[\u4e00-\u9fa5]+", t):
                            fps.append(t)
            cast[name] = [f for f in dict.fromkeys(fps) if f]
        return cast

    def target_total(self):
        return sum(c["target"] for c in self.chapters)


def die(msg):
    print("× " + msg)
    sys.exit(2)


# ---------------------------------------------------------------- plan

def cmd_plan(b):
    if not b.chapters:
        die("没解析到章节卡，检查 story-bible/场景卡.md 的标题格式：## S1 缘来（约 2200 字）")
    total = b.target_total()
    done = 0
    print("\n%-22s %8s %8s %s" % ("章", "目标", "实写", "状态"))
    for c in b.chapters:
        p = b.chapter_file(c["id"])
        n = words(body_of(read(p))) if p else 0
        done += n
        st = "未写" if not p else ("达标" if n >= c["target"] * 0.85 else "偏薄")
        print("%-22s %8d %8d %s" % (c["title"], c["target"], n, st))
    print("\n合计 %d / 目标 %d（%.0f%%）" % (done, total, done / total * 100 if total else 0))
    open_f = [r for r in b.foreshadow if (r.get("状态") or "").strip() != "已收"]
    print("未收伏笔 %d 条：%s" % (len(open_f), "、".join(r["编号"] for r in open_f) or "无"))


# ---------------------------------------------------------------- brief

def cmd_brief(b, cid, out=None):
    c = b.find(cid)
    if not c:
        die("没有这一章：%s" % cid)
    f = c["fields"]
    prev = b.prev_of(cid)
    prev_row = next((r for r in b.timeline if r[0].strip() == prev["sid"]), None) if prev else None

    L = []
    L.append("# 交接单 %s" % c["title"])
    L.append("")
    L.append("> 写之前只读这一页。写完不回看这里，改看监工报告。")
    L.append("")
    L.append("## 六样")
    L.append("")
    L.append("| 项 | 内容 |")
    L.append("|---|---|")
    for k in ("推进点", "障碍", "转折", "章末钩子", "伏笔", "人物变化"):
        if f.get(k):
            L.append("| %s | %s |" % (k, f[k]))
    L.append("| 目标字数 | %d（下限 %d）|" % (c["target"], int(c["target"] * 0.85)))
    L.append("")
    if prev_row:
        L.append("## 上一章收在哪里")
        L.append("")
        L.append("- 时间：%s" % (prev_row[1] if len(prev_row) > 1 else "—"))
        L.append("- 人物状态：%s" % (prev_row[3] if len(prev_row) > 3 else "—"))
        L.append("")
    if b.resources:
        L.append("## 可用物件（现状，不许改）")
        L.append("")
        for r in b.resources:
            L.append("- %s：%s" % (r[0], r[1] if len(r) > 1 else "—"))
        L.append("")
    if b.knows:
        L.append("## 谁知道什么（本章只能在这个范围内用）")
        L.append("")
        for r in b.knows:
            if len(r) >= 3:
                L.append("- %s → 知道：%s；不知道：%s" % (r[0], r[1], r[2]))
        L.append("")
    if b.cast:
        L.append("## 语言指纹（每人至少落地一处）")
        L.append("")
        for name, fps in b.cast.items():
            L.append("- %s：%s" % (name, "／".join(fps) if fps else "（卡里没写指纹）"))
        L.append("")
    L.append("## 落笔纪律")
    L.append("")
    L.append("1. 短句。单句逗号不超过 2 个。")
    L.append("2. 不写抽象名词（命运、岁月、孤独之类）。心理用动作写。")
    L.append("3. 禁词：仿佛／似乎／一丝／一抹／像要／不由得／莫名。")
    L.append("4. 问句用问号。引语中间只放“说”类提示语。冒号引原话必带引号。")
    L.append("5. 不解释人物动机，不替读者下结论。章末不升华。")
    L.append("6. 至少一处答非所问或说一半；至少一处具体数字。")
    L.append("")
    text = "\n".join(L)
    if out is None:
        out = os.path.join(b.flow, "brief-%s.md" % cid)
    open(out, "w", encoding="utf-8").write(text)
    print("交接单已写：%s" % out)
    print(text)


# ---------------------------------------------------------------- check

def erhua_hits(raw):
    """只认三类：动词重叠+儿、形容词+儿、抽象词+儿。白名单排除非儿化词。"""
    hits = []
    for m in re.finditer(r"([\u4e00-\u9fa5])\1儿", raw):
        if m.group(0) not in ERHUA_WHITE:
            hits.append(("动词重叠", m.group(0)))
    for w in ERHUA_ADJ:
        if w + "儿" in raw:
            hits.append(("形容词", w + "儿"))
    for w in ERHUA_ABS:
        if w + "儿" in raw:
            hits.append(("抽象词", w + "儿"))
    return hits


def load_address(b):
    """读 story-bible/称呼表.csv：人物,叙述,亲近,外人,敌意,禁用"""
    p = os.path.join(b.bible, "称呼表.csv")
    if not os.path.exists(p):
        return None
    rows = []
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if not (r.get("人物") or "").strip():
                continue
            rows.append({k: [t.strip() for t in (v or "").split("、") if t.strip()]
                         for k, v in r.items()})
    return rows


def address_hits(b, body, caster=None):
    """叙述层用了“外人/敌意/禁用”的叫法，就是越权。"""
    rows = load_address(b)
    if not rows:
        return []
    hits = []
    for s in sentences(body):
        if "“" in s or s.startswith("|"):
            continue
        for r in rows:
            bad = r.get("敌意", []) + r.get("禁用", [])
            good = r.get("叙述", [])
            for t in bad:
                if t and t in s and not any(g in s for g in good):
                    hits.append((r["人物"][0], t, good[0] if good else "?"))
    return hits

def analyze(b, c):
    """算一章的可数指标与问题清单。未写返回 None。"""
    p = b.chapter_file(c["id"])
    if not p:
        return None
    raw = read(p)
    body = body_of(raw)
    txt = clean(body)
    n = len(txt)
    quoted = "".join(re.findall(r"“([^”]*)”", raw))
    dlg = round(len(clean(quoted)) / n * 100, 1) if n else 0

    over = [(s.count("，"), s[:36]) for s in sentences(body)
            if not s.startswith("|") and s.count("，") > 2]
    modal = {w: raw.count(w) for w in MODAL if raw.count(w)}
    modal_n = sum(modal.values())
    ab = {w: raw.count(w) for w in ABSTRACT if raw.count(w)}
    ban = {w: raw.count(w) for w in BANNED if raw.count(w)}
    paren = re.findall(r"[（(][^）)\n]{0,40}[）)]", raw)
    colon = re.findall(r"(?:说|问|答|喊|叫|嚷|道)[：:](?!“)[^“”\n]{1,30}[。！？]", raw)
    qm = [s[:36] for s in sentences(body)
          if re.search(r"[吗呢]$", s.strip("”。")) and s.endswith("。")]
    abuse = re.findall(r"[！？]{2,}|…+[。]", raw)
    spec = len(re.findall(r"\d", txt)) + sum(txt.count(u) for u in UNITS)
    spec_d = round(spec / n * 100, 2) if n else 0
    fps = {name: sum(raw.count(f) for f in lst) for name, lst in b.cast.items() if lst}

    han = len(re.findall(r"[\u4e00-\u9fa5]", body))
    quotes = [clean(q) for q in re.findall(r"“([^”]*)”", raw)]
    quotes = [q for q in quotes if q]
    dlg_avg = round(sum(len(q) for q in quotes) / len(quotes), 1) if quotes else 0
    short = sum(1 for q in quotes if len(q) <= 4)
    frag = round(short / len(quotes) * 100) if quotes else 0
    digits = re.findall(r"[0-9]+(?:[.:：][0-9]+)?", body)
    noun_hits = sum(txt.count(w) for w in NOUNS)
    noun_d = round(noun_hits / n * 100, 2) if n else 0
    ticks = []
    for name, lst in b.cast.items():
        for f in lst:
            if len(f) < 4:
                continue
            k = raw.count(f)
            if k > TIC_CAP:
                ticks.append((name, f, k))
    explain = [s[:36] for s in sentences(body)
               if any(re.search(p, s) for p in EXPLAIN_PAT)]
    triad = len(re.findall(TRIAD_PAT, raw))
    addr = address_hits(b, body)

    probs = []
    if c["target"] and n < c["target"] * 0.85:
        probs.append(("B", "字数 %d，低于下限 %d" % (n, int(c["target"] * 0.85))))
    if over:
        probs.append(("B", "逗号>2 共 %d 处" % len(over)))
    if modal_n > 5:
        probs.append(("B", "语气词 %d，超配额 5" % modal_n))
    if ab:
        probs.append(("B", "抽象名词 %s" % ab))
    if ban:
        probs.append(("B", "禁词 %s" % ban))
    if paren:
        probs.append(("A", "括号内心独白 %d 处（硬禁）" % len(paren)))
    if colon:
        probs.append(("B", "冒号裸奔 %d 处" % len(colon)))
    if qm:
        probs.append(("B", "问句用了句号 %d 处" % len(qm)))
    if abuse:
        probs.append(("C", "标点连用 %d 处" % len(abuse)))
    if fps and sum(fps.values()) == 0:
        probs.append(("B", "语言指纹一处未落地"))
    if digits:
        probs.append(("B", "阿拉伯数字 %d 处：%s（正文数字一律写汉字）"
                      % (len(digits), "、".join(digits[:5]))))
    if dlg >= 35 and frag >= 25:
        probs.append(("B", "碎对话：短轮 %d/%d 占 %d%%（两三个字一问一答）" % (short, len(quotes), frag)))
    if dlg >= 40 and dlg_avg and dlg_avg < DLG_AVG_MIN:
        probs.append(("B", "碎对话：均长 %.1f 字/轮，低于 %d" % (dlg_avg, DLG_AVG_MIN)))
    if ticks:
        probs.append(("B", "口癖复读：%s（每章上限 %d）"
                      % ("；".join("%s「%s」%d 次" % t for t in ticks), TIC_CAP)))
    if noun_d < NOUN_MIN:
        probs.append(("C", "物件密度 %.1f/百字，低于 %.1f" % (noun_d, NOUN_MIN)))
    if explain:
        probs.append(("C", "解释句 %d 处：%s" % (len(explain), explain[0])))
    if triad:
        probs.append(("C", "三拍模板 %d 处（第一下/第二下/第三下）" % triad))
    if addr:
        probs.append(("B", "叙述层称呼越权 %d 处：%s（应为「%s」）"
                      % (len(addr), "、".join("%s→%s" % (t, n) for _, t, n in addr[:5]),
                         addr[0][2])))
    eh = erhua_hits(raw)
    if eh:
        probs.append(("C", "儿化误用 %d 处：%s" % (len(eh), "、".join(t for _, t in eh[:8]))))
    # C 门① 清单式开场：开头三段的静物罗列句 ≥3 句（见 08-text-failures.md「布景板」硬规）
    # 只数「静物放在某处」的句式，不数人物动作句：靠墙／立在／码在／摆在／搁在／扣在 等。
    head_paras = [x for x in body.split("\n") if x.strip()][:3]
    scene_marks = ("靠墙", "立在", "立门", "立当中", "立院子", "站院子当中", "码在",
                   "摆在", "搁在", "搁案", "扣在", "摞在", "压在")
    scene_hits, scene_ex = 0, ""
    for pa in head_paras:
        for s in re.split(r"(?<=[。！？])", pa):
            if "压在" in s and any(w in s for w in ("日头", "霜", "潮", "天光")):
                continue
            if any(m in s for m in scene_marks):
                scene_hits += 1
                if not scene_ex:
                    scene_ex = s[:24]
    if scene_hits >= 3:
        probs.append(("C", "清单式开场：开头三段里静物罗列句 %d 句（首句「%s」）。应以人在动或人在说话起手"
                      % (scene_hits, scene_ex)))
    # C 门② 字数区间提示：超 1800–3200 报 B（仅提示，不按作废处理）
    if n < 1800 or n > 3200:
        probs.append(("B", "字数 %d 超出 1800–3200 区间（仅提示，不作废）" % n))

    body_motion = body_motion_hits(raw)
    ndump = narration_dump(body)
    if ndump:
        probs.append(("C", "转述填表 %d 段：%s（整段无一句原话，把对话压成旁白）"
                      % (len(ndump), ndump[0])))

    return dict(path=p, raw=raw, n=n, han=han, dlg=dlg, dlg_avg=dlg_avg, frag=frag, spec_d=spec_d,
                noun_d=noun_d, digits=digits, ticks=ticks, explain=explain, triad=triad, addr=addr,
                body_motion=body_motion, ndump=ndump, over=over, modal=modal,
                modal_n=modal_n, ab=ab, ban=ban, paren=paren, colon=colon, qm=qm,
                abuse=abuse, fps=fps, erhua=eh, probs=probs,
                A=sum(1 for lv, _ in probs if lv == "A"),
                B=sum(1 for lv, _ in probs if lv == "B"),
                C=sum(1 for lv, _ in probs if lv == "C"))


def fingerprint(b, cid):
    p = b.chapter_file(cid)
    if not p:
        return ""
    return hashlib.sha256(read(p).encode("utf-8")).hexdigest()[:8]


def cmd_check(b, cid=None):
    targets = [c for c in b.chapters if cid in (None, "--all", c["id"], c["sid"])] if b.chapters else []
    if cid and cid not in ("--all",) and not targets:
        targets = [dict(id=cid, sid=b.sid_of(cid), title=cid, target=0, fields={})]
    if not targets:
        die("没有可查的章")
    total, fail_b, fail_a = 0, 0, 0
    ns = []
    book_body = {}
    dup_texts = []
    for c in targets:
        r = analyze(b, c)
        if not r:
            print("\n== %s  × 未写" % c["title"])
            fail_a += 1
            continue
        total += r["n"]
        ns.append(r["n"])
        for k, v in r["body_motion"].items():
            book_body[k] = book_body.get(k, 0) + v
        dup_texts.append((c["title"], r["raw"]))
        n, dlg, spec_d = r["n"], r["dlg"], r["spec_d"]
        print("\n== %s  字数 %d%s（汉字 %d）  对话 %.0f%%/均长 %.1f  物件 %.1f/百字"
              % (c["title"], n, "/%d" % c["target"] if c["target"] else "", r["han"],
                 dlg, r["dlg_avg"], r["noun_d"]))
        if r["fps"]:
            print("   指纹命中：%s" % "  ".join("%s %d" % (k, v) for k, v in r["fps"].items()))
        if r["over"]:
            print("   [逗号>2] %d 处" % len(r["over"]))
            for cnt, s in r["over"][:6]:
                print("      (%d) %s" % (cnt, s))
        for w, v in (("语气词", r["modal"]), ("抽象名词", r["ab"]), ("禁词", r["ban"])):
            if v:
                print("   [%s] %s" % (w, v))
        if r["paren"]:
            print("   [括号] %s" % r["paren"][:5])
        if r["colon"]:
            print("   [冒号裸奔] %s" % r["colon"][:4])
        if r["qm"]:
            print("   [问句用句号] %s" % r["qm"][:5])
        if r["abuse"]:
            print("   [标点连用] %s" % r["abuse"][:4])
        if r["erhua"]:
            print("   [儿化] %s" % "、".join("%s(%s)" % (t, k) for k, t in r["erhua"][:8]))
        if not r["probs"]:
            print("   机检：过")
        else:
            fail_a += r["A"]
            fail_b += (1 if r["B"] else 0)
            verdict = "打回" if r["A"] else ("需改" if r["B"] else "过")
            print("   机检：%s（A %d，B %d，C %d）" % (verdict, r["A"], r["B"], r["C"]))
            for lv, msg in r["probs"]:
                print("      %s · %s" % (lv, msg))
    if len(ns) > 1:
        mean = total / float(len(ns))
        var = sum((x - mean) ** 2 for x in ns) / len(ns)
        print("\n卷内字数 区间 %d–%d，均 %.0f，标准差 %.1f（禁等长：标准差过小视为可疑，人工判，不设硬阈值）"
              % (min(ns), max(ns), mean, var ** 0.5))
    if len(targets) > 1 and book_body:
        over_body = sorted(((k, v) for k, v in book_body.items() if v >= BODY_MOTION_CAP),
                           key=lambda x: -x[1])
        if over_body:
            print("\n[身体动作复用·全书] %s"
                  % "、".join("%s×%d" % (k, v) for k, v in over_body[:12]))
            print("    （同一部位+动作反复套用＝动作词汇池枯竭，见 08-text-failures.md 5.3）")
    if len(dup_texts) > 2:
        dups = dup_scan(dup_texts)
        if dups:
            print("\n[跨章逐字复用] %d 处（连续 %d 字以上、跨 ≥3 章）"
                  % (len(dups), DUP_WIN))
            for sh, sids in dups:
                print("    「%s」 → %s" % (sh, "、".join(sids[:6])))
    print("\n合计 %d 字；A 级 %d 项，B 级涉及 %d 章。" % (total, fail_a, fail_b))
    print("注意：机检只管文本层与人味数字。人设、吃书、推进点仍需监工角色过（见 07-supervisor.md）。")
    return 1 if fail_a else 0


# ---------------------------------------------------------------- stamp / status

STAMP_COLS = ["章", "封版时间", "字数", "指纹", "A", "B", "C", "监工",
              "监工名", "监工依据", "记录指纹", "签名"]


def _stamp_path(b):
    return os.path.join(b.bible, "封版表.csv")


def _load_stamps(b):
    p = _stamp_path(b)
    if not os.path.exists(p):
        return {}
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        return {r["章"]: r for r in csv.DictReader(f) if (r.get("章") or "").strip()}


def _norm(s):
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)


def _sig(fp, rec_fp, monitor):
    return hashlib.sha256(("%s|%s|%s" % (fp, rec_fp, monitor)).encode("utf-8")).hexdigest()[:10]


def cmd_stamp(b, cid, supervised=False, force=False, monitor=None, evidence=None):
    c = b.find(cid)
    if not c:
        die("没有这一章：%s" % cid)
    r = analyze(b, c)
    if not r:
        die("这一章还没写，没东西可封")
    if (r["A"] or r["B"]) and not force:
        print("× 机检未过，不盖章。先改，或加 --force 带瑕疵封版。")
        for lv, msg in r["probs"]:
            if lv in ("A", "B"):
                print("   %s · %s" % (lv, msg))
        return 1
    fp = fingerprint(b, cid)
    rec_fp = ev_path = ""
    if supervised:
        if not evidence or not os.path.exists(evidence):
            print("× 监工签名要依据：加 --evidence 指向监工记录文件。")
            return 1
        if not monitor:
            print("× 监工签名要署名：加 --monitor 监工名字。")
            return 1
        ev_text = read(evidence)
        if c["sid"] not in ev_text:
            print("× 这份记录没提到 %s，不能当这一章的依据。" % c["sid"])
            return 1
        body = _norm(body_of(r["raw"]))
        quotes = re.findall(r"[“\"]([^”\"]{6,40})[”\"]", ev_text)
        found = [q for q in quotes if _norm(q) in body]
        if len(found) < 4:
            print("× 依据里能在正文核实到原文的引句只有 %d 条，至少要 4 条（四查各一）。" % len(found))
            for q in quotes:
                if q not in found:
                    print("   找不到：%s" % q[:30])
            return 1
        rec_fp = hashlib.sha256(ev_text.encode("utf-8")).hexdigest()[:8]
        ev_path = os.path.relpath(evidence, b.root)
    rows = _load_stamps(b)
    rows[c["sid"]] = dict(
        章=c["sid"], 封版时间=time.strftime("%Y-%m-%d %H:%M"), 字数=str(r["n"]), 指纹=fp,
        A=str(r["A"]), B=str(r["B"]), C=str(r["C"]),
        监工="过" if supervised else "待",
        监工名=monitor or "",
        监工依据=ev_path, 记录指纹=rec_fp,
        签名=_sig(fp, rec_fp, monitor) if supervised else "",
    )
    os.makedirs(b.bible, exist_ok=True)
    with open(_stamp_path(b), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=STAMP_COLS, extrasaction="ignore")
        w.writeheader()
        for k in sorted(rows):
            w.writerow({k2: rows[k].get(k2, "") for k2 in STAMP_COLS})
    if supervised:
        print("%s 封版：%d 字 ｜ 指纹 %s ｜ 监工 %s ｜ 签名 %s"
              % (c["title"], r["n"], fp, monitor, _sig(fp, rec_fp, monitor)))
        print("   依据：%s（记录指纹 %s，正文可核引句 %d 条）" % (ev_path, rec_fp, len(found)))
    else:
        print("%s 记账：%d 字 ｜ 指纹 %s ｜ A %d B %d C %d ｜ 监工 待"
              % (c["title"], r["n"], fp, r["A"], r["B"], r["C"]))
        print("   这次只记机检。四查过完：stamp %s --supervised --monitor 名字 --evidence 记录.md" % c["sid"])
    if r["C"]:
        print("   遗留 C 级 %d 条（润色层，不阻断，记入待润）" % r["C"])
    return 0


def cmd_verify(b):
    rows = _load_stamps(b)
    ok, fail, pend = 0, [], 0
    print("\n%-10s %-10s %s" % ("章", "判定", "说明"))
    for c in b.chapters:
        row = rows.get(c["sid"])
        if not row:
            print("%-10s %-10s %s" % (c["sid"], "未封", "没有存证"))
            continue
        fp = fingerprint(b, c["sid"])
        if (row.get("监工") or "").strip() != "过":
            pend += 1
            print("%-10s %-10s %s" % (c["sid"], "待签名", "机检记过，监工未核"))
            continue
        ev = (row.get("监工依据") or "").strip()
        if not ev or not os.path.exists(os.path.join(b.root, ev)):
            fail.append(c["sid"])
            print("%-10s %-10s %s" % (c["sid"], "失效", "依据文件不见了：%s" % ev))
            continue
        rec = hashlib.sha256(read(os.path.join(b.root, ev)).encode("utf-8")).hexdigest()[:8]
        steps = []
        if row.get("签名") != _sig(row.get("指纹") or "", row.get("记录指纹") or "",
                                 row.get("监工名") or ""):
            steps.append("签名对不上（封版表被手改）")
        if row.get("指纹") != fp:
            steps.append("正文在盖章后被改（指纹 %s→%s）" % (row.get("指纹"), fp))
        if row.get("记录指纹") != rec:
            steps.append("监工记录被改（记录指纹 %s→%s）" % (row.get("记录指纹"), rec))
        if steps:
            fail.append(c["sid"])
            print("%-10s %-10s %s" % (c["sid"], "失效", "；".join(steps)))
        else:
            ok += 1
            print("%-10s %-10s %s" % (c["sid"], "有效", "依据 %s" % ev))
    print("\n有效 %d，失效 %d，待签名 %d。" % (ok, len(fail), pend))
    if fail:
        print("! 失效的章退回草稿：重写→机检→监工复核→重新盖章。")
        return 1
    return 0


def cmd_status(b):
    rows = _load_stamps(b)
    sealed, sealed_n, live_n, drafts = 0, 0, 0, []
    changed, A, B = [], 0, 0
    print("\n%-16s %7s %7s %-10s %s" % ("章", "目标", "实写", "关卡", "指纹/封版时间"))
    for c in b.chapters:
        r = analyze(b, c)
        row = rows.get(c["sid"])
        if not r:
            print("%-16s %7d %7s %-10s %s" % (c["title"], c["target"], "—", "未写", "—"))
            continue
        n = r["n"]
        live_n += n
        A += r["A"]
        B += r["B"]
        fp = fingerprint(b, c["sid"])
        if row and row.get("指纹") == fp:
            if (row.get("监工") or "").strip() == "过":
                gate = "封版"
                sealed += 1
                sealed_n += n
            else:
                gate = "待监工"
                drafts.append((c["sid"], "机检已过，监工未核"))
        elif row:
            gate = "封后改动"
            changed.append(c["sid"])
        elif r["A"] or r["B"]:
            gate = "草稿"
            drafts.append((c["sid"], "A%d B%d" % (r["A"], r["B"])))
        else:
            gate = "待封"
            drafts.append((c["sid"], "机检已过，没盖章"))
        print("%-16s %7d %7d %-10s %s" % (c["title"], c["target"], n, gate,
                                          (fp + " " + row.get("封版时间", "")) if row else fp))
    total_t = b.target_total()
    print("\n封版 %d/%d 章（%d 字）｜全稿 %d/%d 字（缺口 %d）｜机检 A %d、B %d"
          % (sealed, len(b.chapters), sealed_n, live_n, total_t, max(0, total_t - live_n), A, B))
    if changed:
        print("! 封版后被改动：%s —— 改动要么重新盖章，要么退回草稿" % "、".join(changed))
    if drafts:
        print("未封版：")
        for sid, why in drafts:
            print("   %s · %s" % (sid, why))
    if not changed and sealed == len(b.chapters):
        print("全部封版。可以出终检报告了。")


# ---------------------------------------------------------------- ledger

def _bullet_section(b, name):
    p = os.path.join(b.bible, "账本.md")
    if not os.path.exists(p):
        return []
    m = re.search(r"^##\s*%s\s*$([\s\S]*?)(?=^##\s|\Z)" % name, read(p), re.M)
    if not m:
        return []
    return [l.strip()[2:].strip() for l in m.group(1).splitlines() if l.strip().startswith("- ")]


def _ledger_migrate(b):
    out = {}
    c1 = LEDGER["timeline"]["cols"]
    out["timeline"] = [dict(zip(c1, (r + [""] * 4)[:4])) for r in b._table("账本.md", "时间线")]
    c2 = LEDGER["resources"]["cols"]
    out["resources"] = [dict(zip(c2, (r + [""] * 2)[:2])) for r in b._table("账本.md", "资源")]
    c3 = LEDGER["knowledge"]["cols"]
    kn = []
    default_sid = b.chapters[0]["sid"] if b.chapters else "C1"
    for r in b._table("账本.md", "知情范围"):
        first = ""
        for cell in ((r[1] if len(r) > 1 else ""), (r[2] if len(r) > 2 else "")):
            m = re.search(r"[SC]\d+", cell or "")
            if m:
                first = m.group(0)
                break
        kn.append(dict(zip(c3, [(r[0] if r else ""), (r[1] if len(r) > 1 else ""),
                                (r[2] if len(r) > 2 else ""), first or default_sid])))
    out["knowledge"] = kn
    out["canon"] = [dict(设定=t, 首次出现章="S1") for t in _bullet_section(b, "已用设定")]
    out["changes"] = [dict(时间="", 章=(r[0] if r else ""), 改动=(r[1] if len(r) > 1 else ""),
                           原因=(r[2] if len(r) > 2 else ""))
                      for r in b._table("账本.md", "变更记录")]
    return out


def cmd_ledger(b, action):
    ld = os.path.join(b.bible, "ledger")
    os.makedirs(ld, exist_ok=True)
    if action in ("init", "import"):
        data = _ledger_migrate(b)
        for sec, spec in LEDGER.items():
            p = os.path.join(ld, spec["file"])
            if os.path.exists(p) and action != "import":
                print("  跳过（已存在）：%s" % spec["file"])
                continue
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(spec["cols"])
                for r in data.get(sec, []):
                    w.writerow([r.get(c, "") for c in spec["cols"]])
            print("  写入 %s（%d 行）" % (spec["file"], len(data.get(sec, []))))
        print("账本已结构化：%s" % ld)
        return 0

    errs, warns = [], []
    sids = [c["sid"] for c in b.chapters]
    tl = []
    for sec, spec in LEDGER.items():
        p = os.path.join(ld, spec["file"])
        if not os.path.exists(p):
            errs.append("缺表：%s" % spec["file"])
            continue
        with open(p, "r", encoding="utf-8-sig", newline="") as f:
            allrows = list(csv.reader(f))
        header, body = (allrows[0] if allrows else []), allrows[1:]
        if header != spec["cols"]:
            errs.append("%s 表头不对：应为 %s，实为 %s" % (spec["file"], spec["cols"], header))
            continue
        req = {"timeline": ["场景", "内文时间", "关键事件"],
               "resources": ["项", "现状"],
               "knowledge": ["事实", "谁知道"],
               "canon": ["设定"],
               "changes": ["章", "改动", "原因"]}[sec]
        seen = set()
        for i, r in enumerate(body, 2):
            if len(r) != len(spec["cols"]):
                errs.append("%s 第 %d 行列数 %d≠%d" % (spec["file"], i, len(r), len(spec["cols"])))
                continue
            d = dict(zip(spec["cols"], r))
            for col in req:
                if not (d.get(col) or "").strip():
                    errs.append("%s 第 %d 行 %s 为空" % (spec["file"], i, col))
            if spec["key"]:
                k = (d.get(spec["key"]) or "").strip()
                if k in seen:
                    errs.append("%s 第 %d 行重复：%s" % (spec["file"], i, k))
                seen.add(k)
            if sec == "timeline":
                if (d["场景"] or "").strip() not in sids:
                    errs.append("时间线第 %d 行场景不存在：%s" % (i, d["场景"]))
                tl.append((d["场景"] or "").strip())
            if sec == "knowledge" and (d.get("起始章") or "").strip() not in sids:
                errs.append("知情范围第 %d 行起始章不存在：%s" % (i, d.get("起始章")))
            if sec == "changes" and (d.get("时间") or "").strip() and not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}(\s+\d{2}:\d{2})?", d["时间"].strip()):
                errs.append("变更记录第 %d 行时间应写成 YYYY-MM-DD：%s" % (i, d["时间"]))
        print("  %-10s %2d 行" % (spec["name"], len(body)))
    miss = [s for s in sids if s not in tl]
    if miss and tl:
        warns.append("时间线缺章：%s" % "、".join(miss))
    for w in warns:
        print("  ! " + w)
    if errs:
        print("\n× %d 处不合格：" % len(errs))
        for e in errs[:20]:
            print("   " + e)
        return 1
    print("\n√ 五张表结构合格（%d 章时间线齐全）。" % len(tl))


# ---------------------------------------------------------------- extract

def cmd_extract(b, cid):
    sid = b.sid_of(cid)
    p = b.chapter_file(cid)
    if not p:
        die("这一章还没写：%s" % cid)
    raw = read(p)
    lines = raw.splitlines()
    facts = []

    # 时间词
    for i, line in enumerate(lines, 1):
        for pat, tag in TIME_PAT:
            for m in re.finditer(pat, line):
                facts.append(dict(kind=tag, text=m.group(0), line=i, ctx=line.strip()[:60]))

    # 数字＋单位（尺寸/钱/时间）
    for i, line in enumerate(lines, 1):
        for m in re.finditer(r"(\d{1,3}|[一二三四五六七八九十百千两]+)(%s)" % UNITS, line):
            facts.append(dict(kind="数+单位", text=m.group(0), line=i, ctx=line.strip()[:60]))

    # 人物卡外的新人（老X／小X／X师傅）
    for i, line in enumerate(lines, 1):
        for m in re.finditer(r"[老小][\u4e00-\u9fa5]{1,2}|[\u4e00-\u9fa5]{2,3}(?:师傅|老师|老板|主任)", line):
            name = m.group(0)
            if any(name in k or k in name for k in b.cast):
                continue
            facts.append(dict(kind="新人名", text=name, line=i, ctx=line.strip()[:60]))

    # 伏笔关键词（从伏笔表内容里的书名号/引号取词）
    for r in b.foreshadow:
        keys = re.findall(r"“([^”]{2,12})”", r.get("内容", ""))
        for k in keys:
            if k in raw:
                facts.append(dict(kind="伏笔触点 %s" % r["编号"], text=k,
                                  line=raw[:raw.index(k)].count("\n") + 1, ctx="命中伏笔原文"))
                break

    # 日期冲突初筛
    row = next((r for r in b.timeline if r[0].strip() == sid), None)
    verdict = []
    if row:
        want = row[1] if len(row) > 1 else ""
        got = sorted({f["text"] for f in facts if f["kind"] == "日期"})
        if want and got:
            tok = re.findall(r"[一二三四五六七八九十]+月初[一二三四五六七八九十]+", want)
            if tok and any(g != tok[0] for g in got):
                verdict.append("疑似吃书：账本记「%s」，本章出现 %s" % (want, "、".join(got)))
        verdict.append("账本时间线：%s" % want)

    out = os.path.join(b.flow, "facts-%s.md" % sid)
    L = ["# 候选事实 %s" % cid, "", "> 抽出来的是线索，不是结论。确认后勾 `[x]`，再跑 apply。", ""]
    if verdict:
        L.append("## 冲突初筛")
        L.append("")
        for v in verdict:
            L.append("- %s" % v)
        L.append("")
    L.append("## 候选（%d）" % len(facts))
    L.append("")
    L.append("| 确认 | 类别 | 原文 | 行 | 上下文 |")
    L.append("|---|---|---|---|---|")
    seen = set()
    for f in facts:
        key = (f["kind"], f["text"])
        if key in seen:
            continue
        seen.add(key)
        L.append("| [ ] | %s | %s | %d | %s |" % (f["kind"], f["text"], f["line"], f["ctx"].replace("|", "／")))
    open(out, "w", encoding="utf-8").write("\n".join(L))
    print("候选事实已写：%s（%d 条）" % (out, len(seen)))
    for v in verdict:
        print(" ! " + v)


def cmd_apply(b, cid, write=False):
    p = os.path.join(b.flow, "facts-%s.md" % b.sid_of(cid))
    if not os.path.exists(p):
        die("先跑 extract：%s" % p)
    picked = []
    for line in read(p).splitlines():
        m = re.match(r"\|\s*\[[xX]\]\s*\|\s*([^|]+)\|\s*([^|]+)\|", line)
        if m:
            picked.append((m.group(1).strip(), m.group(2).strip()))
    if not picked:
        print("没有勾选的事实。在 %s 里把确认的 `[ ]` 改成 `[x]`。" % p)
        return
    block = ["", "## 流水追加（%s）" % cid, ""]
    for kind, text in picked:
        block.append("- %s · %s" % (kind, text))
    text = "\n".join(block) + "\n"
    if not write:
        print("（预演，未写入。加 --write 才落盘）")
        print(text)
        return
    p2 = os.path.join(b.bible, "账本.md")
    with open(p2, "a", encoding="utf-8") as f:
        f.write(text)
    print("已追加 %d 条到 %s" % (len(picked), p2))


# ---------------------------------------------------------------- dash

def cmd_dash(b):
    if not b.chapters:
        die("没解析到章节卡")
    done = 0
    thin = []
    print("\n字数进度")
    for c in b.chapters:
        p = b.chapter_file(c["id"])
        n = words(body_of(read(p))) if p else 0
        done += n
        bar = "█" * int(n / 200) if n else ""
        print("  %-14s %5d/%-5d %s" % (c["title"], n, c["target"], bar))
        if p and n < 1800:
            thin.append(c["title"])
    total = b.target_total()
    print("\n  合计 %d / %d（%.0f%%）" % (done, total, done / total * 100 if total else 0))
    if len(thin) >= 2:
        print("  ! 连续偏薄：%s —— 补细节，不补抒情" % "、".join(thin))

    print("\n伏笔")
    for r in b.foreshadow:
        st = (r.get("状态") or "").strip()
        mark = "√" if st == "已收" else ("·" if st else "?")
        print("  %s %s 埋 %s → 收 %s ｜ %s" % (mark, r["编号"], r.get("埋设场景", ""),
                                              r.get("计划回收场景", ""), r.get("内容", "")[:22]))
    open_f = [r["编号"] for r in b.foreshadow if (r.get("状态") or "").strip() != "已收"]
    print("  未收 %d 条" % len(open_f))

    print("\n人物出场（按章统计，0 处即为断线）")
    if b.cast:
        ids = [c["id"] for c in b.chapters]
        head = "  %-8s %s" % ("人物", " ".join("%4s" % i for i in ids))
        print(head)
        for name in b.cast:
            cells = []
            for c in b.chapters:
                p = b.chapter_file(c["id"])
                cells.append("%4d" % (read(p).count(name) if p else 0))
            print("  %-8s %s" % (name, " ".join(cells)))


# ---------------------------------------------------------------- report

def cmd_report(b):
    if not b.chapters:
        die("没解析到章节卡")
    rows, total = [], 0
    for c in b.chapters:
        p = b.chapter_file(c["id"])
        raw = read(p) if p else ""
        n = words(body_of(raw)) if p else 0
        total += n
        rows.append((c["id"], c["target"], n, raw.count("\n\n")))
    print("# 终检报告（workbench 机检部分）\n")
    print("| 章 | 目标 | 实写 | 达标 | 段数 |")
    print("|---|---|---|---|---|")
    for cid, t, n, paras in rows:
        print("| %s | %d | %d | %s | %d |" % (cid, t, n, "√" if n >= t * 0.85 else "×", paras))
    print("\n合计 %d 字，目标 %d 字。\n" % (total, b.target_total()))
    open_f = [r for r in b.foreshadow if (r.get("状态") or "").strip() != "已收"]
    print("未收伏笔：%s" % ("、".join("%s(%s)" % (r["编号"], r.get("内容", "")[:18]) for r in open_f) or "无"))
    miss = [c["title"] for c in b.chapters if not b.chapter_file(c["id"])]
    print("未写章节：%s" % ("、".join(miss) or "无"))
    print("\n仍须人工过：人设崩塌、吃书、推进点达成（07-supervisor.md 四查的 1—3 项）。")


# ---------------------------------------------------------------- main

def cmd_dup(b, cid=None):
    """跨章逐字复用报告。cid 可给 "C41-C50" 限定范围；默认全书。
    标准：卷内 15 字以上、跨 ≥2 章 = 0 处（新卷硬口径）；全书 18 字、跨 ≥3 章 = 历史欠账。
    """
    lo, hi = None, None
    if cid and "-" in cid:
        p = [x.strip() for x in cid.split("-")]
        lo, hi = int(re.sub(r"\D", "", p[0])), int(re.sub(r"\D", "", p[1]))
    rows = []
    for c in b.chapters:
        n = int(re.sub(r"\D", "", c["sid"]) or 0)
        if lo is None or (lo <= n <= hi):
            rows.append(c)
    if len(rows) < 2:
        die("dup 至少要两章")
    texts = []
    for c in rows:
        r = analyze(b, c)
        if not r:
            continue
        raw = r["raw"].split("\n", 1)[-1]
        texts.append((c["sid"], clean(raw)))
    for win, need, label in ((15, 2, "卷内"), (18, 3, "全书")):
        seen = {}
        for sid, t in texts:
            for i in range(len(t) - win + 1):
                d = seen.setdefault(t[i:i + win], [])
                if sid not in d:
                    d.append(sid)
        hits = [(s, ids) for s, ids in seen.items() if len(ids) >= need]
        hits.sort(key=lambda x: (-len(x[1]), x[0]))
        out = []
        for s, ids in hits:
            if any(s[:8] in o[0] or o[0][:8] in s for o in out):
                continue
            out.append((s, ids))
        print("\n[%s] ≥%d 字、跨 ≥%d 章：%d 处" % (label, win, need, len(out)))
        for s, ids in out[:20]:
            print("    「%s」 → %s" % (s, "、".join(ids)))
    return 0

def main():
    ap = argparse.ArgumentParser(prog="workbench")
    ap.add_argument("cmd", choices=["plan", "brief", "check", "extract", "apply",
                                    "dash", "report", "stamp", "status", "ledger",
                                    "verify", "dup"])
    ap.add_argument("book")
    ap.add_argument("chapter", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--supervised", action="store_true")
    ap.add_argument("--monitor")
    ap.add_argument("--evidence")
    a = ap.parse_args()
    b = Book(a.book)
    if a.cmd == "plan":
        cmd_plan(b)
    elif a.cmd == "brief":
        if not a.chapter:
            die("brief 需要章号，例如 S3")
        cmd_brief(b, a.chapter)
    elif a.cmd == "check":
        return cmd_check(b, a.chapter)
    elif a.cmd == "extract":
        if not a.chapter:
            die("extract 需要章号")
        cmd_extract(b, a.chapter)
    elif a.cmd == "apply":
        if not a.chapter:
            die("apply 需要章号")
        cmd_apply(b, a.chapter, a.write)
    elif a.cmd == "dash":
        cmd_dash(b)
    elif a.cmd == "report":
        cmd_report(b)
    elif a.cmd == "stamp":
        if not a.chapter:
            die("stamp 需要章号")
        return cmd_stamp(b, a.chapter, a.supervised, a.force, a.monitor, a.evidence)
    elif a.cmd == "status":
        cmd_status(b)
    elif a.cmd == "ledger":
        return cmd_ledger(b, (a.chapter or "check").lower())
    elif a.cmd == "verify":
        return cmd_verify(b)
    elif a.cmd == "dup":
        return cmd_dup(b, a.chapter)
    return 0


if __name__ == "__main__":
    sys.exit(main())

