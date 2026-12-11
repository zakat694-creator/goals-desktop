# -*- mode: python ; coding: utf-8 -*-
"""Сборка приложения «Цели и задачи».

Запуск вручную:  py -3 -m PyInstaller --noconfirm build.spec

Сборка одинаково работает на Windows и на macOS: система определяется
автоматически. На macOS собирается обычный бандль Goals.app (иконка .icns,
шрифты Inter лежат внутри), на Windows — переносимая папка Goals.exe.

В macOS-бандле данные пользователя лежат не внутри, а в
~/Library/Application Support/Goals/data.json — в бандле писать нельзя.
"""

import os
import sys

IS_MAC = sys.platform == "darwin"

# Модули Qt, которые приложению не нужны. Выкидываем их, чтобы сборка
# весила десятки мегабайт вместо двухсот.
excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtTest",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSerialPort",
    "PySide6.QtSensors",
    "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtHelp",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtWebChannel",
    "PySide6.QtSql",
]

# Ресурсы рядом с программой: иконка и шрифты.
# На macOS шрифты кладутся в Resources бандла, на Windows — рядом с .exe.
datas = [
    ("fonts", "fonts"),
]
if IS_MAC:
    datas.append(("app.icns", "."))
    datas.append(("app.png", "."))
else:
    datas.append(("app.ico", "."))

icon = "app.icns" if IS_MAC else "app.ico"

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Goals",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # приложение без чёрного окна консоли
    icon=icon,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Goals",
)

if IS_MAC:
    # Бандл .app: иконка в Dock, имя в меню «Программы».
    app = BUNDLE(
        coll,
        name="Goals.app",
        icon=icon,
        bundle_identifier="com.zakat.goals",
        version="1.0.1",
        info_plist={
            "CFBundleName": "Goals",
            "CFBundleDisplayName": "Цели и задачи",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",
            "NSRequiresAquaSystemAppearance": False,
        },
    )
