@echo off
rem KSM — запуск двойным щелчком (Windows).
rem Это окно — работающий KSM: пока оно открыто, приложение доступно в браузере. Закройте окно, чтобы остановить KSM.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Не найден Python 3.9 или новее.
  echo Скачайте установщик: https://www.python.org/downloads/
  echo При установке отметьте галочку "Add python.exe to PATH", затем снова откройте этот файл.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)
%PY% code\app.py --open %*
if errorlevel 1 (
  echo.
  echo KSM остановился с ошибкой: сообщение выше.
  pause
)
