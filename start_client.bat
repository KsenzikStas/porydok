@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist "%~dp0PoryadokClient.exe" (
    start "" "%~dp0PoryadokClient.exe"
    exit /b 0
)
if exist "%~dp0widget_client.py" (
    start "" pythonw "%~dp0widget_client.py"
    exit /b 0
)
echo [ОШИБКА] Не найден PoryadokClient.exe.
if not defined NO_PAUSE pause
exit /b 1
