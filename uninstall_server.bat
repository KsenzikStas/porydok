@echo off
chcp 65001 >nul
setlocal EnableExtensions

echo ==============================================================
echo   Удаление сервера «Порядок»
echo ==============================================================
echo.

if "%INSTALL_DIR%"=="" set "INSTALL_DIR=C:\PoryadokServer"
if not exist "%INSTALL_DIR%\PoryadokServer.exe" (
    if exist "%LOCALAPPDATA%\PoryadokServer\PoryadokServer.exe" set "INSTALL_DIR=%LOCALAPPDATA%\PoryadokServer"
)
if not exist "%INSTALL_DIR%" (
    if exist "%LOCALAPPDATA%\PoryadokServer" set "INSTALL_DIR=%LOCALAPPDATA%\PoryadokServer"
)

if "%INSTALL_DIR%"=="" goto :done
if "%INSTALL_DIR%"=="C:\" goto :bad_dir
if "%INSTALL_DIR%"=="c:\" goto :bad_dir

taskkill /IM PoryadokServer.exe /F >nul 2>nul
ping -n 2 127.0.0.1 >nul

set "VBS_TMP=%TEMP%\poryadok_srv_rmlnk_%RANDOM%.vbs"
> "%VBS_TMP%" echo Set sh = CreateObject("WScript.Shell")
>>"%VBS_TMP%" echo Set fso = CreateObject("Scripting.FileSystemObject")
>>"%VBS_TMP%" echo appName = ChrW(1055) ^& ChrW(1086) ^& ChrW(1088) ^& ChrW(1103) ^& ChrW(1076) ^& ChrW(1086) ^& ChrW(1082) ^& " (" ^& ChrW(1057) ^& ChrW(1077) ^& ChrW(1088) ^& ChrW(1074) ^& ChrW(1077) ^& ChrW(1088) ^& ")"
>>"%VBS_TMP%" echo For Each fld In Array("Desktop", "Programs", "Startup")
>>"%VBS_TMP%" echo   p = sh.SpecialFolders(fld) ^& "\" ^& appName ^& ".lnk"
>>"%VBS_TMP%" echo   If fso.FileExists(p) Then fso.DeleteFile p, True
>>"%VBS_TMP%" echo Next
cscript //nologo "%VBS_TMP%"
del /f /q "%VBS_TMP%" >nul 2>nul

del /f /q "%INSTALL_DIR%\PoryadokServer.exe" >nul 2>nul
del /f /q "%INSTALL_DIR%\widget.ico" >nul 2>nul
del /f /q "%INSTALL_DIR%\server_config.json" >nul 2>nul

set "DEL_DATA=N"
if "%SILENT_UNINSTALL%"=="1" set "DEL_DATA=Y"
if not "%SILENT_UNINSTALL%"=="1" (
    set /p "DEL_DATA=Удалить также папку сервера, базу данных и вложения (%INSTALL_DIR%)? [y/N]: "
)

if /i "%DEL_DATA%"=="Y" goto :wipe_all
if /i "%DEL_DATA%"=="Д" goto :wipe_all

echo Исполняемый файл, конфиг и ярлыки сервера удалены из %INSTALL_DIR%.
echo База данных (server_tasks.db) и вложения (server_uploads\) сохранены.
if not "%SILENT_UNINSTALL%"=="1" pause
goto :done

:wipe_all
echo Удаляем папку сервера и данные: %INSTALL_DIR%
set "TARGET_DIR=%INSTALL_DIR%"
cd /d "%TEMP%"
start "" /b cmd /c "ping -n 2 127.0.0.1 >nul & rd /s /q "%TARGET_DIR%" >nul 2>nul"
echo Сервер и папка %INSTALL_DIR% удалены.
if not "%SILENT_UNINSTALL%"=="1" pause
goto :done

:bad_dir
echo [ОШИБКА] Недопустимая папка удаления: %INSTALL_DIR%
if not "%SILENT_UNINSTALL%"=="1" pause
exit /b 1

:done
endlocal
exit /b 0
