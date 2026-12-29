# -*- mode: python ; coding: utf-8 -*-


import sys
sys.path.insert(0, SPECPATH)
from release import STATIC, NOTICES
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
a = Analysis(
    ['desktop.py'],
    pathex=[],
    binaries=collect_dynamic_libs('pypdfium2_raw'),
    datas=[('static/'+name, 'static') for name in STATIC.split()]
          + [('static/licenses/'+name, 'static/licenses') for name in NOTICES]
          + collect_data_files('pypdfium2_raw') + collect_data_files('pypdfium2'),
    hiddenimports=['winrt.windows.media.ocr','winrt.windows.media.speechsynthesis',
                   'winrt.windows.graphics.imaging','winrt.windows.globalization',
                   'winrt.windows.foundation.collections','winrt.windows.storage.streams',
                   'win32com.client.dynamic','pythoncom'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['playwright','pymupdf','fitz'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='OpenTutor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app.ico'],
)
