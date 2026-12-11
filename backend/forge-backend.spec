# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build of the FORGE backend for the desktop app (ADR-029).
#
#   python -m venv .venv-build                                         (clean: no PyTorch in it)
#   .venv-build\Scripts\python -m pip install -r backend\requirements-build.txt
#   cd backend
#   ..\.venv-build\Scripts\pyinstaller forge-backend.spec --noconfirm
#
# Output: backend/dist/forge-backend/ (picked up by desktop/package.json -> extraResources).
# The models are not bundled: FORGE downloads the pinned ONNX files on first use into HF_HOME.
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas, binaries, hiddenimports = [], [], []
# Packages that ship native libraries or data files that static analysis cannot see.
for package in ("onnxruntime", "tokenizers", "faiss", "tree_sitter", "tree_sitter_python",
                "tree_sitter_javascript", "tree_sitter_typescript"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
# Imported by name at runtime (uvicorn's protocol/loop choices; FORGE's own task registry and routes).
hiddenimports += collect_submodules("uvicorn") + collect_submodules("app")

a = Analysis(
    ["desktop_main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # WHY: models_runtime imports torch / sentence-transformers inside functions for the optional torch
    # runtime. PyInstaller follows imports in function bodies too, so exclude them explicitly.
    excludes=["torch", "sentence_transformers", "transformers", "tensorflow", "matplotlib", "tkinter",
              "IPython", "notebook", "pytest", "scipy", "sklearn"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="forge-backend",
    console=True,  # Electron starts it hidden (windowsHide) and reads its output for the log
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="forge-backend")
