"""Entry point of the desktop build (PyInstaller freezes this file; ADR-029).

The Electron shell starts it with:
    FORGE_PORT          a free port it picked on 127.0.0.1
    FORGE_API_TOKEN     a random per-launch token (see core/request_guard.py)
    FORGE_DATA_DIR, HF_HOME, FORGE_FRONTEND_DIR
    FORGE_LLM_PROVIDER, the chosen provider's API key and model (from Settings; the shell decrypts the key)
and stops it when the window closes. It binds 127.0.0.1 only.
"""

from __future__ import annotations

import os

import uvicorn

from app.main import app  # imported directly (not "app.main:app") so PyInstaller sees the whole import graph


def main() -> None:
    port = int(os.environ.get("FORGE_PORT", "8000"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
