@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if "%PYTHON_EXE%"=="" set "PYTHON_EXE=python"
"%PYTHON_EXE%" -c "import sys; sys.exit(0 if sys.platform == 'win32' and sys.version_info[:3] == (3,8,10) else 1)"
if errorlevel 1 (
    echo [ОШИБКА] Требуется Windows Python 3.8.10 нужной разрядности.
    if not defined NO_PAUSE pause
    exit /b 1
)
if not exist "offline_wheels" mkdir "offline_wheels"
"%PYTHON_EXE%" -m pip --isolated download --only-binary=:all: --require-hashes --index-url https://pypi.org/simple -r requirements-build.txt -d offline_wheels
if errorlevel 1 (
    if not defined NO_PAUSE pause
    exit /b 1
)
if not defined NO_PAUSE pause
exit /b 0
