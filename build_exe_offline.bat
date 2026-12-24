@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if "%PYTHON_EXE%"=="" set "PYTHON_EXE=python"

echo ==============================================================
echo   АВТОНОМНАЯ сборка PoryadokServer.exe и PoryadokClient.exe v7.2.0
echo   Поддержка ОС: Windows 7 SP1 / 10 / 11 / Server 2019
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

set "PYINFO_TMP=%TEMP%\poryadok_pyinfo_%RANDOM%.txt"
"%PYTHON_EXE%" -c "import sys,struct; a='x64' if struct.calcsize('P')*8==64 else 'x86'; v='.'.join(map(str,sys.version_info[:3])); w='OK' if sys.version_info[:2]<=(3,8) else 'NO_WIN7'; print(a+'|'+v+'|'+w)" > "%PYINFO_TMP%" 2>nul
if errorlevel 1 (
    del /f /q "%PYINFO_TMP%" >nul 2>nul
    echo [ОШИБКА] Не удалось запустить интерпретатор Python: %PYTHON_EXE%
    if not defined NO_PAUSE pause
    exit /b 1
)
for /f "usebackq tokens=1-3 delims=|" %%A in ("%PYINFO_TMP%") do (
    set "ARCH=%%A"
    set "PYVER=%%B"
    set "WIN7_OK=%%C"
)
del /f /q "%PYINFO_TMP%" >nul 2>nul

echo Используется Python: %PYVER% (%ARCH%)
if "%WIN7_OK%"=="NO_WIN7" (
    echo [ВНИМАНИЕ] Python %PYVER% не поддерживается на Windows 7!
    echo            Для совместимости с Windows 7/10/11/Server 2019 собирайте на Python 3.7 или 3.8.
    echo            Задайте PYTHON_EXE=путь\к\python38\python.exe перед запуском.
    echo.
)

"%PYTHON_EXE%" -m PyInstaller --version >nul 2>nul
if not errorlevel 1 goto :build

if exist "offline_wheels" (
    echo [1/3] Установка PyInstaller из offline_wheels\ без интернета...
    "%PYTHON_EXE%" -m pip install --no-index --find-links=offline_wheels pyinstaller
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось установить PyInstaller из offline_wheels\.
        if not defined NO_PAUSE pause
        exit /b 1
    )
    goto :build
)

echo [ОШИБКА] PyInstaller не установлен и папка offline_wheels\ не найдена.
if not defined NO_PAUSE pause
exit /b 1

:build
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

echo.
echo ==============================================================
echo   ГОТОВО! Исполняемые файлы (%ARCH%, Python %PYVER%):
echo     - %OUT_DIR%\PoryadokServer.exe
echo     - %OUT_DIR%\PoryadokClient.exe
echo     - %OUT_DIR%\widget.ico
echo ==============================================================
if not defined NO_PAUSE pause
