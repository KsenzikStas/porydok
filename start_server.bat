@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist "%~dp0PoryadokServer.exe" goto :run_exe
if exist "%~dp0server.py" goto :run_source
echo [ОШИБКА] Не найден PoryadokServer.exe.
if not defined NO_PAUSE pause
exit /b 1

:run_exe
"%~dp0PoryadokServer.exe"
goto :finish
:run_source
python "%~dp0server.py"
:finish
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" if not defined NO_PAUSE pause
exit /b %RC%
