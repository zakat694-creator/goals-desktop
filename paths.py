# -*- coding: utf-8 -*-
"""
Где что лежит: папка с ресурсами программы и файл с данными.

На Windows всё рядом: программа, шрифты, иконки и data.json — в одной папке.

На macOS так не выйдет: собранное приложение живёт в бандле .app, а писать
внутрь него нельзя (и macOS запрещает менять подписанный бандл). Поэтому:

  * данные  → ~/Library/Application Support/Goals/data.json
  * шрифты   → fonts/ внутри бандла (Contents/Resources)
  * иконки   → app.icns / app.png внутри бандла

В папку с данными программа пишет сама: создаёт её при первом запуске.
"""

import os
import sys

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"


def _script_dir():
    """Папка, где лежат исходники (или ресурсы собранной программы)."""
    return os.path.dirname(os.path.abspath(__file__))


def _exe_dir():
    """Папка исполняемого файла собранной программы."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return _script_dir()


def _resource_candidates():
    """
    Папки, где могут лежать ресурсы (шрифты, иконки).

    В собранном приложении на macOS ресурсы бандла лежат внутри .app — в
    Contents/Frameworks (туда PyInstaller складывает собранные файлы) или в
    Contents/Resources, а на Windows — рядом с .exe. Проверяем все варианты
    и берём тот, где нужный файл действительно нашёлся.
    """
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(meipass)
        exe_dir = _exe_dir()
        candidates.append(exe_dir)
        # .app: Contents/MacOS/Goals -> Contents/Resources и Contents/Frameworks
        contents = os.path.dirname(exe_dir)
        candidates.append(os.path.join(contents, "Resources"))
        candidates.append(os.path.join(contents, "Frameworks"))
    candidates.append(_script_dir())
    return candidates


def resource_path(*parts):
    """
    Путь к файлу ресурса (шрифт, иконка).

    Возвращает первый существующий вариант; если ничего не нашлось —
    путь в папке программы (файл может появиться позже).
    """
    name = os.path.join(*parts)
    candidates = _resource_candidates()
    for base in candidates:
        path = os.path.join(base, name)
        if os.path.exists(path):
            return path
    return os.path.join(candidates[0], name)


def resource_dir():
    """Папка, в которой ищем ресурсы (fonts/, иконки)."""
    candidates = _resource_candidates()
    for base in candidates:
        if os.path.isdir(os.path.join(base, "fonts")):
            return base
    return candidates[0]


def icon_file():
    """
    Иконка приложения для окна.

    На Windows это .ico (Qt читает все кадры), на macOS — .png: формат PNG
    поддерживается всегда, без дополнительных плагинов. .icns нужен самому
    бандлу .app (его подхватывает система при установке), в окне он не
    обязателен.
    """
    name = "app.png" if IS_MAC else "app.ico"
    path = resource_path(name)
    return path if os.path.exists(path) else ""


def data_dir():
    """Папка, где лежит data.json."""
    if IS_MAC:
        return os.path.join(os.path.expanduser("~"), "Library",
                            "Application Support", "Goals")
    return _exe_dir()


def data_file():
    """Путь к файлу с данными."""
    return os.path.join(data_dir(), "data.json")


def ensure_data_dir():
    """Создаёт папку для данных, если её ещё нет."""
    folder = data_dir()
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    return folder
