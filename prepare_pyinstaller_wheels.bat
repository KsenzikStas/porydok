@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "offline_wheels" mkdir offline_wheels
python -m pip download pyinstaller -d offline_wheels
pause
