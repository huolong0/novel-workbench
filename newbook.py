#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新书开机：按问卷填空，生成一本新书的 story-bible 骨架。

玩法：先答问卷，再生成文件。生成的每一样都能手改，改完再跑 workbench 校验。

用法：
  python newbook.py <新书目录> --from-json 答案.json      # 按答案生成（GUI 用这条）
  python newbook.py <新书目录>                            # 命令行一问一答
  python newbook.py --dump-template 答案.json             # 导出空白问卷
"""
import argparse
import csv
import json
import os
import sys
import time

STAMP_HEADER = ["章", "封版时间", "字数", "指纹", "A", "B", "C",
                "监工", "监工名", "监工依据", "记录指纹", "签名"]
FORESHADOW_HEADER = ["编号", "埋设场景", "内容", "指向", "计划回收场景", "状态", "回收方式"]
LEDGER = [
    ("时间线.csv", ["场景", "内文时间", "关键事件", "人物状态"]),
    ("资源.csv", ["项", "现状"]),
    ("知情范围.csv", ["事实", "谁知道", "谁不知道", "起始章"]),
    ("已用设定.csv", ["设定", "首次出现章"]),
    ("变更记录.csv", ["时间", "章", "改动", "原因"]),
]
ILLEGAL = '\\/:*?"<>|\r\n\t'


def safe(s):
    s = str(s or "")
    for ch in ILLEGAL:
        s = s.replace(ch, "")
    return s.strip()


def blank_answer():
    return {
        "title": "",
        "genre": "",
        "oneliner": "",
        "goal": "",
        "emotion": "",
        "total_chapters": 120,
        "vol_size": 10,
        "target_words": 2400,
        "min_hanzi": 1850,
        "max_sentence": 10.6,
        "protagonist": {"name": "", "age": "", "role": "",
                        "ability": "", "rules": ["", "", ""], "quirk": "", "fingerprint": ""},
        "side_characters": [{"name": "", "role": "", "note": ""}],
        "redlines": [
            "主要配角不死",
            "主角不靠预判、改命、斗法解决问题",
            "玄学不解决问题，最终靠证据、人情、旧账",
            "主角不辩解，代价自己付",
        ],
        "irreversible": ["", "", ""],
        "vol1_titles": [],
        "vol1_arc": "",
    }


# ---------------------------------------------------------------- 结构生成
def build(root, ans):
    root = os.path.abspath(root)
    bible = os.path.join(root, "story-bible")
    flow = os.path.join(root, "流水")
    body = os.path.join(root, "正文")
    ledger = os.path.join(bible, "ledger")
    for d in (bible, flow, body, ledger):
        os.makedirs(d, exist_ok=True)

    title = safe(ans.get("title")) or os.path.basename(root)
    total = int(ans.get("total_chapters") or 0) or 120
    vol_size = int(ans.get("vol_size") or 0) or 10
    target = int(ans.get("target_words") or 0) or 2400
    min_hanzi = int(ans.get("min_hanzi") or 0) or int(target * 0.77)
    max_sent = ans.get("max_sentence") or 10.6
    p = ans.get("protagonist") or {}
    written = []

    def w(rel, text):
        p_ = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p_), exist_ok=True)
        with open(p_, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.append(rel)

    # 宪法
    red = [x for x in (ans.get("redlines") or []) if str(x).strip()]
    node = [x for x in (ans.get("irreversible") or []) if str(x).strip()]
    L = ["# 宪法", "",
         "> 开机生成于 %s。这一份是事实层，只追加不覆盖；正文与它打架时，以它为准。" %
         time.strftime("%Y-%m-%d %H:%M"), "",
         "## 一句话故事", "", str(ans.get("oneliner") or "（待填：谁，因为什么，付出什么代价，最后变成什么人）"), "",
         "## 题材", "", str(ans.get("genre") or "（待填）"), "",
         "## 主角目标（全书唯一，一条，可判定）", "", str(ans.get("goal") or "（待填）"), "",
         "## 红线（写了就废）", ""]
    if red:
        for i, x in enumerate(red, 1):
            L.append("%d. %s" % (i, x))
    else:
        L.append("1. （待填）")
    L += ["", "## 情绪落点", "", str(ans.get("emotion") or "（待填：读者读完该有什么感觉）"), "",
          "## 不可逆节点", ""]
    if node:
        for x in node:
            L.append("- %s" % x)
    else:
        L.append("- （待填：全书三到四处，过了就回不去）")
    L += ["", "## 硬线（机检口径，细节见 story-bible/风格规格.md）", "",
          "- 每章汉字 ≥ %d（标题行不计）" % min_hanzi,
          "- 单句平均长度 ≤ %s 字" % max_sent,
          "- 卷内 15 字跨章复用必须为 0",
          "- 正文不出现阿拉伯数字（章节标题的编号不算）",
          "- 每章至少一处人物手上的实在动作，不许整段空对空", ""]
    w(os.path.join("story-bible", "宪法.md"), "\n".join(L))

    # 人物卡
    L = ["# 人物卡", "",
         "> 行为写「情境→他会怎么做」，不写形容词。语言指纹决定他说话的样子。", "",
         "## 1 %s（%s，%s）" % (safe(p.get("name")) or "主角名", safe(p.get("role")) or "身份待填",
                                (str(p.get("age") or "") + " 岁") if p.get("age") else "年龄待填"), "",
         "### 行为规则"]
    rules = [x for x in (p.get("rules") or []) if str(x).strip()]
    if rules:
        for x in rules:
            L.append("- %s" % x)
    else:
        L += ["- （情境）他会（动作）", "- （被逼到墙角）他会（动作）", "- （有人示好）他会（动作）"]
    L += ["", "### 语言指纹",
          "- 句长：%s" % (p.get("fingerprint") or "短句为主，一次只说一件事"),
          "- 用词：", "- 口癖：“%s”" % (safe(p.get("quirk")) or ""),
          "", "### 能力与资源边界", "", str(p.get("ability") or "（待填：他能做什么、不能做什么、代价是什么）"),
          "", "### 关系矩阵", "", "| 对谁 | 关系 | 欠/被欠 |", "|---|---|---|", "| | | |",
          "", "### 弧光（从__到__）", "", "从（开头的处境）到（结尾的处境）", ""]
    sides = [s for s in (ans.get("side_characters") or []) if safe(s.get("name"))]
    for i, s in enumerate(sides, 2):
        L += ["## %d %s（%s）" % (i, safe(s.get("name")), safe(s.get("role")) or "身份待填"), "",
              "### 行为规则", "- （情境）他会（动作）", "",
              "### 语言指纹", "- 句长：", "- 口癖：“”", "",
              "### 与主角的关系", str(s.get("note") or "（待填）"), "",
              "### 退场方式（何时、为什么、留下什么）", "", ""]
    if not sides:
        L += ["## 2 （配角，可留空）", ""]
    w(os.path.join("story-bible", "人物卡.md"), "\n".join(L))

    # 场景卡
    titles = [safe(x) for x in (ans.get("vol1_titles") or [])]
    L = ["# 场景卡", "",
         "> 每章一节。写前填满，写后过三问。标题格式固定：## C<章号> <章名>（约 N 字）",
         "> 章名里不要出现括号，脚本靠括号里的字数认章。", ""]
    vols = (total + vol_size - 1) // vol_size
    for i in range(1, total + 1):
        v = (i - 1) // vol_size + 1
        if (i - 1) % vol_size == 0:
            L += ["<!-- ===== 第%s卷 =====" % num_cn(v), ""]
        name = titles[i - 1] if i - 1 < len(titles) else ""
        head = ("## C%d %s（约 %d 字）" % (i, name, target)) if name else ("## C%d（约 %d 字）" % (i, target))
        L += [head, "",
              "| 字段 | 内容 |", "|---|---|",
              "| 推进点 | |", "| 障碍 | |", "| 转折 | |",
              "| 信息增量 | |", "| 人物变化 | |", "| 章末钩子 | |", "| 伏笔 | |",
              "",
              "**离题三问**",
              "1. 唯一推进：",
              "2. 删掉受损：",
              "3. 状态变化：", ""]
    w(os.path.join("story-bible", "场景卡.md"), "\n".join(L))

    # 风格规格
    L = ["# 风格规格", "",
         "> 机检口径的来源。改这里等于改验收标准，改之前先想清楚。", "",
         "## 字数与句长", "",
         "| 项 | 值 |", "|---|---|",
         "| 每章目标字数（含标点） | %d |" % target,
         "| 每章汉字下限 | %d |" % min_hanzi,
         "| 单句平均长度上限 | %s |" % max_sent,
         "| 卷内 15 字跨章复用 | 0 |", "",
         "## 文风硬线", "",
         "- 第二段不许写静态报景（风、光、影、声音都算）",
         "- 伤势整句描述，全卷只许落在两章里，其余章节只写轻重",
         "- 每章对话占比 18%–45%，对话平均每轮不少于 8 字",
         "- 口癖按落位表分散，一句不删；写手与监工都无权删豁免句",
         "- 纸件、账页这类道具先列白名单再写，白名单外的新物件走例外条款登记", "",
         "## 禁用", "",
         "- 现代工业件（轴承、焊条、电瓶、灯泡、电线一类）不入稿",
         "- 四字词排比、伪经验句、替读者下结论的句子",
         "- 通篇由物对物连排撑密度的段落，密度只回填进真工序段", ""]
    w(os.path.join("story-bible", "风格规格.md"), "\n".join(L))

    # 伏笔表
    w(os.path.join("story-bible", "伏笔表.csv"),
      ",".join(FORESHADOW_HEADER) + "\nF-01,C1,,,C%d,未收,\n" % total)

    # 账本
    L = ["# 账本", "",
         "> 给人看的视图。机器读 story-bible/ledger/ 下五张表。", "",
         "## 时间线", "", "| 场景 | 内文时间 | 关键事件 | 人物状态 |", "|---|---|---|---|", "",
         "## 资源", "", "| 项 | 现状 |", "|---|---|", "",
         "## 知情范围", "", "| 事实 | 谁知道 | 谁不知道 |", "|---|---|---|", "",
         "## 已用设定", "", "- ", "",
         "## 变更记录", "", "| 场景 | 改动 | 原因 |", "|---|---|---|", ""]
    w(os.path.join("story-bible", "账本.md"), "\n".join(L))

    # 五表
    for fn, cols in LEDGER:
        p_ = os.path.join(ledger, fn)
        with open(p_, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerow(cols)
        written.append(os.path.join("story-bible", "ledger", fn))

    # 封版表
    p_ = os.path.join(bible, "封版表.csv")
    with open(p_, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerow(STAMP_HEADER)
    written.append(os.path.join("story-bible", "封版表.csv"))

    # 待拍板
    w("待拍板.md", "# 待拍板\n\n> 需要作者本人拍板的岔口，一条一条列。拍完写进「拍板记录」。\n\n（暂无）\n")

    # 产线断点
    with open(os.path.join(flow, "产线状态.json"), "w", encoding="utf-8") as f:
        json.dump({"vol": 1, "stage": "骨架",
                   "next": "第一卷骨架与口径（章卡填空 → 派写手）",
                   "done": [], "updated": int(time.time())}, f, ensure_ascii=False, indent=2)
    written.append(os.path.join("流水", "产线状态.json"))

    # 开机单
    L = ["# 开机单 ·《%s》" % title, "",
         "生成时间：%s" % time.strftime("%Y-%m-%d %H:%M"), "",
         "## 你填的", "",
         "| 项 | 内容 |", "|---|---|",
         "| 书名 | %s |" % title,
         "| 题材 | %s |" % (ans.get("genre") or ""),
         "| 一句话故事 | %s |" % (ans.get("oneliner") or ""),
         "| 主角目标 | %s |" % (ans.get("goal") or ""),
         "| 情绪落点 | %s |" % (ans.get("emotion") or ""),
         "| 总章数 | %d 章（每卷 %d 章，共 %d 卷）|" % (total, vol_size, vols),
         "| 每章目标 | %d 字（汉字下限 %d）|" % (target, min_hanzi),
         "| 第一卷主线 | %s |" % (ans.get("vol1_arc") or "（待填）"), "",
         "## 主角", "",
         "- 名：%s" % (safe(p.get("name")) or "（待填）"),
         "- 身份：%s" % (safe(p.get("role")) or "（待填）"),
         "- 能力与代价：%s" % (p.get("ability") or "（待填）"),
         "- 口癖：%s" % (p.get("quirk") or "（待填）"), "",
         "## 接下来四条命令", "",
         "```",
         'cd D:\\Desktop\\skill\\novel-workbench',
         'python workbench.py plan "%s"          # 看每章目标与实写' % root,
         'python workbench.py brief "%s" C1      # 出第一章交接单' % root,
         'python workbench.py check "%s" C1      # 写完机检' % root,
         'python pipeline.py "%s" show           # 看断点' % root,
         "```", "",
         "## 提醒", "",
         "- 场景卡里每章的推进点、障碍、转折、钩子必须先填，空着就别开写。",
         "- 章名里不要用括号，脚本靠括号里的「约 N 字」认章。",
         "- 改了宪法或人物卡，回头在账本「变更记录」里留一行，别让事实层悄悄漂移。", ""]
    w("新书开机单.md", "\n".join(L))

    return written


def num_cn(n):
    d = "零一二三四五六七八九"
    if n <= 10:
        return "十" if n == 10 else d[n]
    if n < 20:
        return "十" + d[n % 10]
    if n < 100:
        s = d[n // 10] + "十"
        return s + (d[n % 10] if n % 10 else "")
    return str(n)


# ---------------------------------------------------------------- 命令行问答
def ask(q, default=""):
    tip = ("［%s］" % default) if default not in ("", None) else ""
    try:
        v = input("%s%s： " % (q, tip)).strip()
    except EOFError:
        v = ""
    return v or (default if default not in ("", None) else "")


def interactive():
    a = blank_answer()
    print("\n=== 新书开机问卷 ===")
    print("一次只问一样，回车用默认值。生成的每一样之后都能手改。\n")
    a["title"] = ask("书名")
    a["genre"] = ask("题材（如 全民神祇／废土拾荒／悬疑）")
    a["oneliner"] = ask("一句话故事（谁，因为什么，付出什么代价，最后变成什么人）")
    a["goal"] = ask("主角目标（全书唯一，一条，能判定有没有做到）")
    a["emotion"] = ask("情绪落点（读者读完该有什么感觉）")
    a["total_chapters"] = ask("总章数", "120")
    a["vol_size"] = ask("每卷几章", "10")
    a["target_words"] = ask("每章目标字数", "2400")
    print("\n--- 主角 ---")
    a["protagonist"]["name"] = ask("主角名字")
    a["protagonist"]["age"] = ask("年龄")
    a["protagonist"]["role"] = ask("身份／职业")
    a["protagonist"]["ability"] = ask("能力与代价（能做什么、不能做什么、要付什么）")
    a["protagonist"]["quirk"] = ask("口癖（一句，正文里逐字用）")
    print("\n--- 第一卷 ---")
    a["vol1_arc"] = ask("第一卷主线一句话")
    names = ask("前十章章名（逗号分隔，可留空后补）")
    a["vol1_titles"] = [x.strip() for x in names.replace("，", ",").split(",") if x.strip()]
    return a


def main():
    ap = argparse.ArgumentParser(prog="newbook")
    ap.add_argument("root", nargs="?")
    ap.add_argument("--from-json")
    ap.add_argument("--dump-template")
    ap.add_argument("--force", action="store_true")
    x = ap.parse_args()

    if x.dump_template:
        with open(x.dump_template, "w", encoding="utf-8") as f:
            json.dump(blank_answer(), f, ensure_ascii=False, indent=2)
        print("已导出空白问卷：%s" % x.dump_template)
        return 0

    if not x.root:
        print("用法：python newbook.py <新书目录> [--from-json 答案.json]")
        return 2

    if x.from_json:
        with open(x.from_json, "r", encoding="utf-8") as f:
            ans = json.load(f)
        base = blank_answer()
        base.update({k: v for k, v in ans.items() if v not in (None, "")})
        if ans.get("protagonist"):
            base["protagonist"].update(ans["protagonist"])
        ans = base
    else:
        ans = interactive()

    if not safe(ans.get("title")):
        print("× 书名不能空。")
        return 2

    root = os.path.abspath(x.root)
    bible = os.path.join(root, "story-bible", "宪法.md")
    if os.path.exists(bible) and not x.force:
        print("× 这个目录里已经有宪法了：%s" % bible)
        print("  换一个目录，或者加 --force 覆盖（会盖掉已有事实层）。")
        return 2

    files = build(root, ans)
    print("\n已生成《%s》：%s" % (ans["title"], root))
    for f in files:
        print("  + %s" % f)
    print("\n下一步：填 story-bible/场景卡.md 的章卡，然后")
    print('  python workbench.py plan "%s"' % root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
