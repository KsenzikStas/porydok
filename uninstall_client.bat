@echo off
chcp 65001 >nul
setlocal EnableExtensions

echo ==============================================================
echo   Удаление клиента «Порядок»
echo ==============================================================
echo.

if "%INSTALL_DIR%"=="" set "INSTALL_DIR=C:\Poryadok"
if not exist "%INSTALL_DIR%\PoryadokClient.exe" (
    if exist "%LOCALAPPDATA%\Poryadok\PoryadokClient.exe" set "INSTALL_DIR=%LOCALAPPDATA%\Poryadok"
)
if not exist "%INSTALL_DIR%" (
    if exist "%LOCALAPPDATA%\Poryadok" set "INSTALL_DIR=%LOCALAPPDATA%\Poryadok"
)

if "%INSTALL_DIR%"=="" goto :done
if "%INSTALL_DIR%"=="C:\" goto :bad_dir
if "%INSTALL_DIR%"=="c:\" goto :bad_dir

taskkill /IM PoryadokClient.exe /F >nul 2>nul
ping -n 2 127.0.0.1 >nul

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

del /f /q "%INSTALL_DIR%\PoryadokClient.exe" >nul 2>nul
del /f /q "%INSTALL_DIR%\PoryadokClient.exe.old" >nul 2>nul
del /f /q "%INSTALL_DIR%\PoryadokClient.exe.new" >nul 2>nul
del /f /q "%INSTALL_DIR%\widget.ico" >nul 2>nul
del /f /q "%INSTALL_DIR%\widget_config.json" >nul 2>nul
del /f /q "%INSTALL_DIR%\tasks_cache.json" >nul 2>nul
del /f /q "%INSTALL_DIR%\client_error.log" >nul 2>nul

echo Удаляем папку программы и конфигурацию: %INSTALL_DIR%
set "TARGET_DIR=%INSTALL_DIR%"
cd /d "%TEMP%"
start "" /b cmd /c "ping -n 2 127.0.0.1 >nul & rd /s /q "%TARGET_DIR%" >nul 2>nul"

echo Ярлыки, конфиг пользователя и папка %INSTALL_DIR% удалены.
if "%SILENT_UNINSTALL%"=="1" goto :done
pause
goto :done

:bad_dir
echo [ОШИБКА] Недопустимая папка удаления: %INSTALL_DIR%
if not "%SILENT_UNINSTALL%"=="1" pause
exit /b 1

:done
endlocal
exit /b 0
