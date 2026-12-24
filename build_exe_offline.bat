@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if "%PYTHON_EXE%"=="" set "PYTHON_EXE=python"

echo ==============================================================
echo   АВТОНОМНАЯ сборка PoryadokServer.exe и PoryadokClient.exe v7.3.0 (НЕПОДПИСАННЫЙ ПИЛОТ)
echo   Целевые ОС: Windows 7 SP1 / 10 / 11 / Server 2019 (проверка обязательна)
echo ==============================================================
echo.

if not exist "widget_client.py" (
    echo [ОШИБКА] Файл widget_client.py не найден рядом с этим скриптом.
    if not defined NO_PAUSE pause
    exit /b 1
)
if not exist "storage.py" (
    echo [ОШИБКА] Файл storage.py не найден рядом с этим скриптом.
    if not defined NO_PAUSE pause
    exit /b 1
)

rem Одинаковая версия CPython для проверяемых x86/x64 релизов.
"%PYTHON_EXE%" -c "import sys; sys.exit(0 if sys.platform == 'win32' and sys.version_info[:3] == (3,8,10) else 1)"
if errorlevel 1 (
    echo [ОШИБКА] Требуется Windows Python 3.8.10 нужной разрядности.
    if not defined NO_PAUSE pause
    exit /b 1
)
set "ARCH="
set "ARCH_TMP=%TEMP%\poryadok_arch_%RANDOM%.txt"
"%PYTHON_EXE%" -c "import struct; print('x64' if struct.calcsize('P') == 8 else 'x86')" > "%ARCH_TMP%"
if errorlevel 1 (
    del /f /q "%ARCH_TMP%" >nul 2>nul
    exit /b 1
)
set /p "ARCH="<"%ARCH_TMP%"
del /f /q "%ARCH_TMP%" >nul 2>nul
if not "%ARCH%"=="x64" if not "%ARCH%"=="x86" exit /b 1
set "PYVER=3.8.10"
echo Используется Python: %PYVER% (%ARCH%)
if not exist "offline_wheels" (
    echo [ОШИБКА] Нет offline_wheels. Выполните prepare_pyinstaller_wheels.bat на подготовительном ПК.
    if not defined NO_PAUSE pause
    exit /b 1
)

rem Изолированный, очищенный venv исключает случайные системные зависимости.
"%PYTHON_EXE%" -m venv --clear ".venv-build-%ARCH%"
if errorlevel 1 exit /b 1
set "PYTHON_EXE=%CD%\.venv-build-%ARCH%\Scripts\python.exe"
echo [1/3] Проверка и установка фиксированных wheel без интернета...
"%PYTHON_EXE%" -m pip --isolated install --no-index --only-binary=:all: --find-links=offline_wheels --require-hashes --force-reinstall -r requirements-build.txt
if errorlevel 1 exit /b 1
"%PYTHON_EXE%" -m pip check
if errorlevel 1 exit /b 1

set "OUT_DIR=dist\%ARCH%"
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

echo.
echo [2/3] Сборка сервера (%OUT_DIR%\PoryadokServer.exe)...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --console ^
    --distpath "%OUT_DIR%" ^
    --workpath "build\%ARCH%\server" ^
    --specpath "build\%ARCH%" ^
    --hidden-import storage --hidden-import web_ui --hidden-import web_app --hidden-import web_styles ^
    --icon "%CD%\widget.ico" ^
    --version-file "%CD%\version_server.txt" ^
    --name PoryadokServer ^
    server.py
if errorlevel 1 (
    echo [ОШИБКА] Не удалось собрать PoryadokServer.exe
    if not defined NO_PAUSE pause
    exit /b 1
)

echo.
echo [3/3] Сборка клиента (%OUT_DIR%\PoryadokClient.exe)...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --distpath "%OUT_DIR%" ^
    --workpath "build\%ARCH%\client" ^
    --specpath "build\%ARCH%" ^
    --add-data "%CD%\widget.ico;." ^
    --icon "%CD%\widget.ico" ^
    --version-file "%CD%\version_client.txt" ^
    --name PoryadokClient ^
    widget_client.py
if errorlevel 1 (
    echo [ОШИБКА] Не удалось собрать PoryadokClient.exe
    if not defined NO_PAUSE pause
    exit /b 1
)

copy /y widget.ico "%OUT_DIR%\widget.ico" >nul
if errorlevel 1 exit /b 1
"%PYTHON_EXE%" check_pe.py "%OUT_DIR%" "%ARCH%"
if errorlevel 1 exit /b 1

echo.
echo ==============================================================
echo   ГОТОВО! Исполняемые файлы (%ARCH%, Python %PYVER%):
echo     - %OUT_DIR%\PoryadokServer.exe
echo     - %OUT_DIR%\PoryadokClient.exe
echo     - %OUT_DIR%\widget.ico
echo ==============================================================
if not defined NO_PAUSE pause

exit /b 0
