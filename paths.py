# -*- coding: utf-8 -*-
"""路径与解释器：源码跑和打包成 exe 跑，两种情况下都用这一套。

- APP_DIR：配置文件、书库清单放哪。打包后是 exe 所在目录（可写）。
- RES_DIR：workbench.py 这些脚本在哪。打包后是 PyInstaller 的解包目录。
- script_cmd()：跑脚本需要的命令前缀。打包后是「exe 自己 + --exec」，靠 main() 分发。
"""
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))
_SELF = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else _SELF
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
CONFIG = os.path.join(APP_DIR, ".workbench_gui.json")


def interp():
    """跑脚本用的解释器；pythonw 下换成 python，好抓输出。"""
    exe = sys.executable
    if not FROZEN and exe.lower().endswith("pythonw.exe"):
        c = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(c):
            return c
    return exe


def win_interp():
    """另开窗口用的解释器；打包后就是 exe 自己。"""
    if FROZEN:
        return sys.executable
    exe = sys.executable
    c = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return c if os.path.exists(c) else exe


def script_cmd(script):
    if FROZEN:
        return [sys.executable, "--exec", script]
    return [interp(), os.path.join(RES_DIR, script)]


def fix_streams():
    """windowed 打包的进程没有 stdout，print 会炸；接到真实句柄上。"""
    for name, fd in (("stdout", 1), ("stderr", 2)):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, os.fdopen(fd, "w", encoding="utf-8",
                                             errors="replace", buffering=1))
            except Exception:
                try:
                    setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
                except Exception:
                    pass


def run_script(script, argv):
    """--exec 分支：在进程里跑某个脚本，效果等同命令行。"""
    import runpy
    fix_streams()
    if RES_DIR not in sys.path:
        sys.path.insert(0, RES_DIR)
    sys.argv = [script] + list(argv)
    try:
        runpy.run_path(os.path.join(RES_DIR, script), run_name="__main__")
    except SystemExit as e:
        code = e.code
        sys.exit(code if isinstance(code, int) else (0 if code is None else 1))
