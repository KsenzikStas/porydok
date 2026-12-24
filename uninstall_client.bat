@echo off
chcp 65001 >nul
setlocal EnableExtensions

echo ==============================================================
echo   Удаление клиента «Порядок»
echo ==============================================================
echo.

rem Prefer the explicit target or the installer directory. Never recurse/wipe user data.
if "%INSTALL_DIR%"=="" if exist "%~dp0PoryadokClient.exe" set "INSTALL_DIR=%~dp0"
if "%INSTALL_DIR%"=="" set "INSTALL_DIR=%LOCALAPPDATA%\Poryadok"
if not exist "%INSTALL_DIR%\PoryadokClient.exe" goto :bad_dir

set "TASKS_TMP=%TEMP%\poryadok_client_uninstall_%RANDOM%.txt"
tasklist /FI "IMAGENAME eq PoryadokClient.exe" /NH /FO CSV > "%TASKS_TMP%" 2>nul
if errorlevel 1 (
    del /q "%TASKS_TMP%" >nul 2>nul
    echo [ОШИБКА] Не удалось проверить запущенные процессы.
    if not "%SILENT_UNINSTALL%"=="1" pause
    exit /b 1
)
find /I "PoryadokClient.exe" "%TASKS_TMP%" >nul
if not errorlevel 1 (
    del /q "%TASKS_TMP%" >nul 2>nul
    echo [ОШИБКА] Завершите приложение штатно и повторите удаление.
    if not "%SILENT_UNINSTALL%"=="1" pause
    exit /b 1
)
del /q "%TASKS_TMP%" >nul 2>nul

set "VBS_TMP=%TEMP%\poryadok_rmlnk_%RANDOM%.vbs"
> "%VBS_TMP%" echo Set sh = CreateObject("WScript.Shell")
>>"%VBS_TMP%" echo Set fso = CreateObject("Scripting.FileSystemObject")
>>"%VBS_TMP%" echo appName = ChrW(1055) ^& ChrW(1086) ^& ChrW(1088) ^& ChrW(1103) ^& ChrW(1076) ^& ChrW(1086) ^& ChrW(1082)
>>"%VBS_TMP%" echo For Each fld In Array("Desktop", "Programs", "Startup")
>>"%VBS_TMP%" echo   p = sh.SpecialFolders(fld) ^& "\" ^& appName ^& ".lnk"
>>"%VBS_TMP%" echo   If fso.FileExists(p) Then fso.DeleteFile p, True
>>"%VBS_TMP%" echo Next
cscript //nologo "%VBS_TMP%"
del /f /q "%VBS_TMP%" >nul 2>nul

rem Delete only application files; preserve database, credentials, config, cache, backups.
del /q "%INSTALL_DIR%\PoryadokClient.exe" >nul 2>nul
if exist "%INSTALL_DIR%\PoryadokClient.exe" (
    echo [ОШИБКА] Не удалось удалить EXE.
    if not "%SILENT_UNINSTALL%"=="1" pause
    exit /b 1
)
del /q "%INSTALL_DIR%\PoryadokClient.exe.old" >nul 2>nul
del /q "%INSTALL_DIR%\PoryadokClient.exe.new" >nul 2>nul
del /q "%INSTALL_DIR%\PoryadokClient.exe.previous" >nul 2>nul
del /q "%INSTALL_DIR%\widget.ico" >nul 2>nul

echo Программа удалена из %INSTALL_DIR%.
echo Рабочие данные, конфигурация и резервные копии сохранены.
if not "%SILENT_UNINSTALL%"=="1" pause
goto :done

:bad_dir
echo [ОШИБКА] Недопустимая папка удаления: %INSTALL_DIR%
if not "%SILENT_UNINSTALL%"=="1" pause
exit /b 1

:done
endlocal
exit /b 0
