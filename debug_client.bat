@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Запуск клиента в режиме отладки (ошибки появятся в этом окне)...
python widget_client.py
echo.
pause
