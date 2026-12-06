"""Check the Gemini configuration with one tiny structured call (and optionally list available models).

    backend\\.venv\\Scripts\\python.exe scripts\\check_gemini.py          # one structured test call
    backend\\.venv\\Scripts\\python.exe scripts\\check_gemini.py --list   # list generateContent-capable models
The key is read from .env / the environment by the backend's settings; it is never printed.
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm.client import UsageTracker, get_llm_client


class Ping(BaseModel):
    ok: bool
    word: str


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.llm_configured:
        print("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
        return 2
    if args.list:
        from google import genai

        client = genai.Client(api_key=settings.gemini_api_key.get_secret_value())  # type: ignore[union-attr]
        for model in client.models.list():
            actions = getattr(model, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                print(model.name)
        return 0
    usage = UsageTracker()
    result = get_llm_client().generate_structured(
        system="Reply with JSON only.", prompt='Return {"ok": true, "word": "forge"}.', schema=Ping, step="check", usage=usage
    )
    print(f"model={settings.gemini_model} ok={result.ok} word={result.word} tokens={usage.summary()['total_tokens']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
