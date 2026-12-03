# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.hooks import copy_metadata

datas = [('module_1/*.ui', 'module_1/'), ('module_2/*.ui', 'module_2/'), ('module_2/*.txt', 'module_2/'), ('module_2/*.log', 'module_2/'), ('module_3/*.ui', 'module_3/'), ('module_3/*.pt', 'module_3/'), ('module_3/assert', 'module_3/assert/'), ('module_4/hik_vision/core/*.ui', 'module_4/hik_vision/core/'), ('module_4/hik_vision/MVS/Runtime', 'module_4/hik_vision/MVS/Runtime/'), ('module_5/*.ui', 'module_5/'), ('Administrator/*.json', 'Administrator/'), ('Administrator/database/*.ui', 'Administrator/database/'), ('_source/training/*.ui', '_source/training/'), ('_source/v5/hubconf.py', '_source/v5/'), ('_source/v5/models', '_source/v5/models/'), ('_source/v5/utils', '_source/v5/utils/'), ('_source/v5/data', '_source/v5/data/'), ('workspace_weights', 'workspace_weights/')]
binaries = []
hiddenimports = []
datas += collect_data_files('ultralytics')
datas += copy_metadata('torch')
datas += copy_metadata('torchvision')
tmp_ret = collect_all('mysql')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypylon')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['module_2\\run.py'],
    pathex=['.', 'module_4/hik_vision', 'module_4/basler_pylon', '_source/training', '_source/v8/ultralytics'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [('O', None, 'OPTION'), ('O', None, 'OPTION')],
    exclude_binaries=True,
    name='VisionProInspector',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['module_3\\assert\\icon\\artificial-intelligence.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='VisionProInspector',
)
