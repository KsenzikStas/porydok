@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion

echo ==============================================================
echo   Установка клиента «Порядок»
echo   Целевая папка: %LOCALAPPDATA%\Poryadok
echo ==============================================================
echo.

set "SRC_DIR=%~dp0"
if not exist "%SRC_DIR%PoryadokClient.exe" (
    echo [ОШИБКА] Файл PoryadokClient.exe не найден рядом со скриптом.
    echo          Запустите install_client.bat из папки x64 или x86.
    pause
    exit /b 1
)

if "%INSTALL_DIR%"=="" (
    if exist "C:\Poryadok\PoryadokClient.exe" if not exist "%LOCALAPPDATA%\Poryadok\PoryadokClient.exe" (
        echo [ОШИБКА] Обнаружена прежняя общая установка C:\Poryadok.
        echo Перенесите её по инструкции RELEASE.md или явно задайте INSTALL_DIR для обновления.
        if not defined SILENT_INSTALL pause
        exit /b 1
    )
    set "INSTALL_DIR=%LOCALAPPDATA%\Poryadok"
)

rem Do not silently relocate an upgrade to an empty data directory.
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%" >nul 2>nul
set "WRITE_TEST=%INSTALL_DIR%\.write_test_%RANDOM%"
echo ok > "%WRITE_TEST%" 2>nul
if errorlevel 1 (
    echo [ОШИБКА] Нет права записи в %INSTALL_DIR%.
    echo Выберите разрешённый каталог явно через INSTALL_DIR.
    if not defined SILENT_INSTALL pause
    exit /b 1
)
del /q "%WRITE_TEST%" >nul 2>nul

rem Never force-kill: the running process can be writing SQLite/cache.
rem The operator must stop it normally before any executable is replaced.
set "TASKS_TMP=%TEMP%\poryadok_client_tasks_%RANDOM%.txt"
tasklist /FI "IMAGENAME eq PoryadokClient.exe" /NH /FO CSV > "%TASKS_TMP%" 2>nul
if errorlevel 1 (
    del /q "%TASKS_TMP%" >nul 2>nul
    echo [ОШИБКА] Не удалось проверить запущенные процессы.
    if not defined SILENT_INSTALL pause
    exit /b 1
)
find /I "PoryadokClient.exe" "%TASKS_TMP%" >nul
if not errorlevel 1 (
    del /q "%TASKS_TMP%" >nul 2>nul
    echo [ОШИБКА] Сначала завершите PoryadokClient.exe штатно и повторите установку.
    if not defined SILENT_INSTALL pause
    exit /b 1
)
del /q "%TASKS_TMP%" >nul 2>nul

echo [2/4] Копирование файлов в %INSTALL_DIR%...
rem Stage and verify copy before replacing; keep one previous executable.
set "DEST_EXE=%INSTALL_DIR%\PoryadokClient.exe"
set "STAGED_EXE=%INSTALL_DIR%\PoryadokClient.exe.new"
set "PREV_EXE=%INSTALL_DIR%\PoryadokClient.exe.previous"
if /I "%SRC_DIR%PoryadokClient.exe"=="%DEST_EXE%" goto :binary_ready
copy /b /y "%SRC_DIR%PoryadokClient.exe" "%STAGED_EXE%" >nul
if errorlevel 1 goto :binary_error
fc /b "%SRC_DIR%PoryadokClient.exe" "%STAGED_EXE%" >nul
if errorlevel 1 goto :binary_error
if exist "%DEST_EXE%" (
    copy /b /y "%DEST_EXE%" "%PREV_EXE%" >nul
    if errorlevel 1 goto :binary_error
    fc /b "%DEST_EXE%" "%PREV_EXE%" >nul
    if errorlevel 1 goto :binary_error
)
move /y "%STAGED_EXE%" "%DEST_EXE%" >nul
if errorlevel 1 goto :binary_error
fc /b "%SRC_DIR%PoryadokClient.exe" "%DEST_EXE%" >nul
if errorlevel 1 (
    if exist "%PREV_EXE%" copy /b /y "%PREV_EXE%" "%DEST_EXE%" >nul
    goto :binary_error
)
goto :binary_ready

:binary_error
if not exist "%DEST_EXE%" if exist "%PREV_EXE%" copy /b /y "%PREV_EXE%" "%DEST_EXE%" >nul
if exist "%STAGED_EXE%" del /q "%STAGED_EXE%" >nul 2>nul
echo [ОШИБКА] Не удалось заменить EXE. Предыдущая копия (если существовала): %PREV_EXE%
if not defined SILENT_INSTALL pause
exit /b 1

:binary_ready
if exist "%SRC_DIR%widget.ico" (
    copy /y "%SRC_DIR%widget.ico" "%INSTALL_DIR%\widget.ico" >nul
)
if exist "%SRC_DIR%uninstall_client.bat" (
    copy /y "%SRC_DIR%uninstall_client.bat" "%INSTALL_DIR%\uninstall_client.bat" >nul
)
if exist "%SRC_DIR%start_client.bat" (
    copy /y "%SRC_DIR%start_client.bat" "%INSTALL_DIR%\start_client.bat" >nul
)
if exist "%SRC_DIR%widget_config.example.json" (
    if not exist "%INSTALL_DIR%\widget_config.example.json" copy /y "%SRC_DIR%widget_config.example.json" "%INSTALL_DIR%\widget_config.example.json" >nul
)
rem Never copy a real config/session token from the distribution.
rem Existing destination configuration is left unchanged.

echo [3/4] Создание ярлыка «Порядок» на Рабочем столе и в меню Пуск...
set "VBS_TMP=%TEMP%\poryadok_mklnk_%RANDOM%.vbs"
> "%VBS_TMP%" echo Set sh = CreateObject("WScript.Shell")
>>"%VBS_TMP%" echo appName = ChrW(1055) ^& ChrW(1086) ^& ChrW(1088) ^& ChrW(1103) ^& ChrW(1076) ^& ChrW(1086) ^& ChrW(1082)
>>"%VBS_TMP%" echo targetDir = WScript.Arguments(0)
>>"%VBS_TMP%" echo addStartup = (WScript.Arguments.Count ^> 1 And WScript.Arguments(1) = "1")
>>"%VBS_TMP%" echo Sub MakeLink(folderPath)
>>"%VBS_TMP%" echo   Dim lnk
>>"%VBS_TMP%" echo   Set lnk = sh.CreateShortcut(folderPath ^& "\" ^& appName ^& ".lnk")
>>"%VBS_TMP%" echo   lnk.TargetPath = targetDir ^& "\PoryadokClient.exe"
>>"%VBS_TMP%" echo   lnk.WorkingDirectory = targetDir
>>"%VBS_TMP%" echo   lnk.IconLocation = targetDir ^& "\widget.ico,0"
>>"%VBS_TMP%" echo   lnk.Description = appName
>>"%VBS_TMP%" echo   lnk.Save
>>"%VBS_TMP%" echo End Sub
>>"%VBS_TMP%" echo MakeLink sh.SpecialFolders("Desktop")
>>"%VBS_TMP%" echo MakeLink sh.SpecialFolders("Programs")
>>"%VBS_TMP%" echo If addStartup Then MakeLink sh.SpecialFolders("Startup")

set "ADD_STARTUP=0"
if /I "%AUTOSTART%"=="1" set "ADD_STARTUP=1"
if /I "%SILENT_INSTALL%"=="1" goto :run_lnk

set /p "ANS_AUTO=Добавить «Порядок» в автозапуск при входе в Windows? [Y/N, по умолчанию Y]: "
if "%ANS_AUTO%"=="" set "ANS_AUTO=Y"
if /I "%ANS_AUTO%"=="Y" set "ADD_STARTUP=1"
if /I "%ANS_AUTO%"=="Д" set "ADD_STARTUP=1"

:run_lnk
cscript //nologo "%VBS_TMP%" "%INSTALL_DIR%" "%ADD_STARTUP%"
set "LNK_RC=%ERRORLEVEL%"
del /f /q "%VBS_TMP%" >nul 2>nul
if not "%LNK_RC%"=="0" (
    echo [ВНИМАНИЕ] Не удалось автоматически создать ярлык ^(код %LNK_RC%^).
)

echo.
echo [4/4] Готово!
echo   Установлено в: %INSTALL_DIR%\PoryadokClient.exe
echo   Ярлык создан:  Рабочий стол\Порядок.lnk
if "%ADD_STARTUP%"=="1" echo   Автозапуск:    включён
echo ==============================================================

if /I "%SILENT_INSTALL%"=="1" exit /b 0

set /p "ANS_RUN=Запустить «Порядок» сейчас? [Y/N, по умолчанию Y]: "
if "%ANS_RUN%"=="" set "ANS_RUN=Y"
if /I "%ANS_RUN%"=="Y" start "" "%INSTALL_DIR%\PoryadokClient.exe"
if /I "%ANS_RUN%"=="Д" start "" "%INSTALL_DIR%\PoryadokClient.exe"
endlocal
exit /b 0
