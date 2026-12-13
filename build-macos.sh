#!/bin/bash
# Сборка macOS-версии «Цели и задачи» прямо на Mac.
# Нужен установленный Python 3.11+ (python.org) или brew.
# Запуск: ./build-macos.sh   (или двойной клик по build-macos.command)

set -e
cd "$(dirname "$0")"

PY=python3
echo "==> Python: $($PY --version)"

echo "==> Создаём окружение"
$PY -m venv .venv-build

echo "==> Ставим зависимости (PySide6 + PyInstaller)"
./.venv-build/bin/python -m pip install --upgrade pip
./.venv-build/bin/python -m pip install -r requirements-dev.txt

echo "==> Проверка (selftest)"
./.venv-build/bin/python selftest.py

echo "==> Собираем .app"
./.venv-build/bin/python -m PyInstaller --noconfirm --clean build.spec

ARCH=$(uname -m)
NAME="Goals-macos-${ARCH}-$(date +%Y%m%d).zip"

echo "==> Упаковываем в zip"
ditto -c -k --sequesterRsrc --keepParent dist/Goals.app "$NAME"

echo
echo "Готово."
echo "  Бандл:  dist/Goals.app"
echo "  Архив:  $NAME"
echo
echo "Проверить, что приложение стартует:  open dist/Goals.app"
