@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/2] 检查 Python...
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] 未找到 python，请先安装 Python 3.10+（安装时勾选 Add to PATH）。
  pause
  exit /b 1
)
echo [2/2] 打包 v1.5.3 ...
python build_web.py
if errorlevel 1 (
  echo [ERROR] 打包失败，请把上面的报错发出来。
  pause
  exit /b 1
)
echo.
echo 完成：dist\JMComicDownloader.exe
pause
