@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    start "" py -3w "novel_gui.py"
    goto :eof
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "novel_gui.py"
    goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
    start "" python "novel_gui.py"
    goto :eof
)
echo 没找到 Python：请先安装 Python 3.10+ 并勾选 Add to PATH。
pause
