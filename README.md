# 小说防崩工作台（novel-workbench）

一个本地桌面工具，配套一套「markdown + csv」小说产线：**不管生成，管状态**。把每章该写什么交接清楚、把写完的章机检一遍、把新出现的事实追加进账本，防止长篇写到后面靠模型猜、猜着猜着就崩设定。

图形界面基于 Python 标准库 `tkinter`，不装第三方依赖；续写/横评接你自己的 OpenAI 兼容接口（豆包方舟、DeepSeek、通义、Kimi、本地 Ollama 等均可）。

> 机检过了 ≠ 这章能用。脚本只筛「便宜的那一半」：字数、句长、禁词、对话占比、物件密度、跨章复用、称呼越权等；推进点是否达成、人物是否崩、伏笔自不自然，仍要人来判断。

## 下载

- **免安装 exe（Windows）**：夸克网盘 https://pan.quark.cn/s/6bcc941abc64 （分享口令 `/~15ff3d3ISm~:/`，登录夸克后下载 `novel-workbench-v0.3-win64.zip`；解压后整个文件夹一起保留，`_internal` 是零件目录）
- **源码**：本仓库右上角 **Code → Download ZIP**，或见下方 Releases。

## 环境要求

- Windows（当前只在 Windows 本机实测过）
- Python 3.10+（源码跑需要；打包好的 exe 免装 Python）
- 标准库 `tkinter`（官方 Python 安装包默认带）

## 快速开始

```bash
# 源码运行
py -3 novel_gui.py
# 或双击 启动工作台.bat
```

首次打开是空书库：点「选目录」打开一本已有稿件，或点「＋ 新建一本书」按问卷从零生成骨架。

API（续写/横评用，可选）在「续写一卷」窗口里填，配置只存在本机 `.workbench_gui.json`，不向任何第三方上传；可参照 `.workbench_gui.example.json`。

## 目录结构

```
novel-workbench/
├── novel_gui.py          # 主程序：看板 / 书库 / 章节编辑器 / 新书向导 / 续写窗口 / 横评窗口
├── continue_writer.py    # 续写引擎：拼提示词 → 落盘 → 机检 → 不过带问题重写
├── model_bench.py        # 模型横评引擎：同一章卡多模型各写一版，比谁一遍过机检
├── newbook.py            # 新书骨架生成（问卷填空，15 个文件）
├── paths.py              # 源码 / 打包双模式路径与子进程分发（--exec）
├── workbench.py          # 产线命令：brief/check/extract/apply/dash/report/stamp/status/verify/ledger/dup
├── review.py             # 复验四门：签名、指纹、引句可核
├── pipeline.py           # 产线断点记录
├── stylebase.py          # 机检词表与口径
├── templates/            # 人工审阅参考样例（点验单、伏笔预算、bible 骨架）
├── tests/                # 七个自检脚本（原位或 tests/ 下均可运行）
└── NovelWorkbench.spec   # PyInstaller 打包配置
```

## 一本书的文件结构

```
书名/
├── story-bible/
│   ├── 宪法.md        红线、主角目标、不可逆节点
│   ├── 人物卡.md      行为规则 + 语言指纹（情境→行为，不写形容词）
│   ├── 场景卡.md      每章：推进点/障碍/转折/钩子/伏笔/目标字数
│   ├── 风格规格.md    机检口径：汉字下限、句长、复用上限等
│   ├── 伏笔表.csv
│   ├── 账本.md       时间线、资源、知情范围、已用设定、变更记录
│   ├── ledger/        机器读的五张结构化表
│   └── 封版表.csv     章/字数/指纹/A·B·C/监工/签名
├── 正文/
│   └── C1 章名.md    文件名以章号开头（C 或 S 前缀均可，一本里别混用）
└── 流水/             交接单、候选事实、编辑记录、横评报告等中间层
```

## 功能一览

- **看板**：产线断点、已写/封版章数、汉字与字符数、每章状态与监工；机检结果直接出在输出区。
- **多本书**：书库下拉记最近 8 本；可多进程独立开窗，两本互不阻塞。
- **章节编辑器**：左正文右账本（汉字/字符/段落/对话占比/均句长/距下限），`Ctrl+S` 存盘，存前备份到 `正文/_备份/`；封版章保存先拦一道；每次手改进 `流水/编辑记录.md`。
- **新书向导**：五页问卷填空，生成全部骨架；每章卡可之后手动改。
- **续写一卷**：接自填接口，一次默认十章；只读宪法/人物卡/风格规格/本章卡/在途伏笔/上一章尾段；机检不过带问题清单重写，重试耗尽的草稿挪 `正文/_未过/`，已有章绝不覆盖。
- **模型横评**：同一章卡让多个模型各写一版，在系统临时目录复制试验田，不碰真书正文；结果表给一遍过/遍数/用时/汉字/对话%/均句/机检结论与主要问题，可导出 md 到 `流水/`。
- **命令行产线**（GUI 之外仍可直接用）：

| 命令 | 作用 |
|---|---|
| `python workbench.py plan <书>` | 章节进度 |
| `python workbench.py brief <书> C3` | 出本章交接单 |
| `python workbench.py check <书> C3\|--all` | 机检，A 级返回非 0 |
| `python workbench.py extract <书> C3` | 抽候选事实 |
| `python workbench.py apply <书> C3 --write` | 勾选后回写账本 |
| `python workbench.py dash <书>` | 看板：字数、未收伏笔、断线告警 |
| `python workbench.py stamp <书> C3 [--supervised --monitor 名字 --evidence 记录.md]` | 封版盖章 |
| `python workbench.py verify <书>` | 复验所有签名与指纹 |
| `python workbench.py ledger <书> init\|check` | 结构化账本迁移/校验 |
| `python review.py <书>` | 复验四门 |
| `python continue_writer.py <书> --n 10 [--from C243] [--retry 1] [--dry]` | 命令行续写 |
| `python model_bench.py <书> --key C3 --models 清单.txt --retry 1 --save 流水/横评.md` | 命令行横评 |

## 封版与存证

一章只有五个状态，**只有封版计入进度**：未写 → 草稿 → 机检过 → 监工过 → 封版。

封版留三样：字数、正文 SHA256 前 8 位指纹、关卡结果（机检 A/B/C 各几项、监工是否核过）。封版后若正文被改，`verify` 比对指纹会标「改过·待重签」。监工签名要过四道门：署名、依据文件提到本章、引句可在正文核到至少 4 条、签名由正文指纹+记录指纹+监工名算出。

## 打包成 exe

```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name NovelWorkbench --icon 图标.ico ^
  --add-data "workbench.py;." --add-data "review.py;." --add-data "pipeline.py;." novel_gui.py
```

打包后 `_internal` 零件目录要跟 exe 放在一起；exe 别放 `C:\Program Files`（配置写不进去）。`paths.py` 已处理打包后的子进程调用：打包态用 `exe --exec <脚本>` 在进程内跑产线脚本，源码态仍走正常 Python 调用。

## 自检

`tests/` 下七个脚本覆盖：新书生成、章节编辑、多书切换、续写引擎全链路、续写窗口、横评窗口、收尾拦截。临时书落在系统临时目录，跑完自动清理并还原配置。

```bash
py -3 tests/自检-新书生成.py
```

其中「续写窗口」「横评窗口」两个脚本会留证截图，需要可选依赖 Pillow（`pip install pillow`）；没装时自动跳过截图，其余断言照常。

## 已知限制

- 只在 Windows 本机实测；其他系统未验证。
- 续写不带跨章长记忆：每章上下文是「宪法 + 人物卡 + 本章卡 + 上一章尾段」，跨卷走向靠场景卡里的推进点撑着；章卡写虚了会串味。
- 接口配置全局一份，换书不换接口；密钥明文存在本机配置里，分享文件夹前先清掉 `api` 段。
- 封版、断点状态不在 GUI 内一键操作：封版仍走 `stamp`，断点走 `pipeline.py set/done`——这是故意留的闸门。
- PyInstaller 包偶尔被杀软误报，加信任区即可；软件除你自己填的 API 地址外不联网上传。

## 与写作规则的关系

本仓库是「守的工具」：把防崩规则里能自动化的部分做成命令与界面；写的时候守什么（宪法、闸门、人味、标点、崩塌模式）、谁在守（监工四查、打回规则）属于配套的写作规则文档，不在本仓库内。
