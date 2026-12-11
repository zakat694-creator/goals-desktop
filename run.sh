#!/bin/bash
# Запуск «Цели и задачи» на macOS из исходников.
#
# Нужен Python 3.10+ с PySide6:
#   python3 -m pip install -r requirements.txt
#
# Двойным кликом не запустится — сперва сделай его исполняемым:
#   chmod +x run.sh

cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 not found. Install it from python.org and run this file again."
  read -r -p "Press Enter to close..."
  exit 1
fi

python3 main.py

if [ $? -ne 0 ]; then
  read -r -p "Press Enter to close..."
fi
