@echo off
REM 微信助手依赖一键安装（Windows）
REM 说明：winsdk 在 Python 3.12/3.13 无预编译包且源码构建失败，
REM       它只影响本项目用不到的 OCR 发送路径，因此分两步安装绕过。
chcp 65001 >nul
echo [1/2] 安装基础依赖...
python -m pip install uiautomation pywin32 pyperclip Pillow psutil colorama cryptography imageio-ffmpeg zstandard PyYAML requests
if errorlevel 1 goto :fail
echo [2/2] 安装 wechatauto-replica（跳过 winsdk）...
python -m pip install wechatauto-replica --no-deps
if errorlevel 1 goto :fail
echo.
echo 安装完成。运行自检：python main.py --check
pause
exit /b 0

:fail
echo.
echo 安装失败，请检查上方报错信息。
pause
exit /b 1
