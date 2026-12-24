@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ==============================================================
echo   Установка клиента «Порядок»
echo   Целевая папка: C:\Poryadok
echo ==============================================================
echo.

set "SRC_DIR=%~dp0"
if not exist "%SRC_DIR%PoryadokClient.exe" (
    echo [ОШИБКА] Файл PoryadokClient.exe не найден рядом со скриптом.
    echo          Запустите install_client.bat из папки x64 или x86.
    pause
    exit /b 1
)

if "%INSTALL_DIR%"=="" set "INSTALL_DIR=C:\Poryadok"

rem Проверяем возможность создания/записи в целевую папку (без прав админа откатываемся в LocalAppData)
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%" >nul 2>nul
echo ok > "%INSTALL_DIR%\.write_test" 2>nul
if errorlevel 1 (
    echo [ИНФО] Нет прав на запись в %INSTALL_DIR%, устанавливаем в %LOCALAPPDATA%\Poryadok
    set "INSTALL_DIR=%LOCALAPPDATA%\Poryadok"
    if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%" >nul 2>nul
) else (
    del /f /q "%INSTALL_DIR%\.write_test" >nul 2>nul
)

rem Если клиент уже запущен — аккуратно завершаем перед заменой exe
tasklist /FI "IMAGENAME eq PoryadokClient.exe" 2>nul | find /I "PoryadokClient.exe" >nul
if not errorlevel 1 (
    echo [1/4] Остановка запущенного PoryadokClient.exe...
    taskkill /IM PoryadokClient.exe /F >nul 2>nul
    ping -n 2 127.0.0.1 >nul
)

echo [2/4] Копирование файлов в %INSTALL_DIR%...
copy /y "%SRC_DIR%PoryadokClient.exe" "%INSTALL_DIR%\PoryadokClient.exe" >nul
if errorlevel 1 (
    echo [ОШИБКА] Не удалось скопировать PoryadokClient.exe в %INSTALL_DIR%.
    pause
    exit /b 1
)
if exist "%SRC_DIR%widget.ico" (
    copy /y "%SRC_DIR%widget.ico" "%INSTALL_DIR%\widget.ico" >nul
)
if exist "%SRC_DIR%uninstall_client.bat" (
    copy /y "%SRC_DIR%uninstall_client.bat" "%INSTALL_DIR%\uninstall_client.bat" >nul
)
rem Если рядом с установщиком есть готовый widget_config.json и в целевой папке его ещё нет — копируем
if exist "%SRC_DIR%widget_config.json" (
    if not exist "%INSTALL_DIR%\widget_config.json" (
        copy /y "%SRC_DIR%widget_config.json" "%INSTALL_DIR%\widget_config.json" >nul
    )
)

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
