#!/bin/bash
# KSM — запуск двойным щелчком (macOS).
# Окно Терминала — это работающий KSM: пока оно открыто, приложение доступно в браузере.
# Закройте окно, чтобы остановить KSM. Данные сохраняются в data/state.
cd "$(dirname "$0")" || exit 1
PY=""
for c in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Не найден Python 3.9 или новее."
  echo "Скачайте установщик: https://www.python.org/downloads/ (кнопка «Download Python»),"
  echo "установите и снова откройте «KSM-start-macOS.command»."
  osascript -e 'display dialog "Для KSM нужен Python 3.9 или новее.\n\nСейчас откроется python.org: скачайте установщик, установите и снова откройте «KSM-start-macOS.command»." buttons {"OK"} with icon caution with title "KSM"' >/dev/null 2>&1
  open "https://www.python.org/downloads/"
  read -n 1 -s -r -p "Нажмите любую клавишу, чтобы закрыть окно…"
  exit 1
fi
"$PY" code/app.py --open "$@"
status=$?
if [ $status -ne 0 ]; then
  echo
  read -n 1 -s -r -p "KSM остановился с ошибкой (сообщение выше). Нажмите любую клавишу…"
fi
