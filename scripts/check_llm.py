"""Check the configured LLM with one tiny structured call (and optionally list the models your key can use).

    backend\\.venv\\Scripts\\python.exe scripts\\check_llm.py          # one structured test call
    backend\\.venv\\Scripts\\python.exe scripts\\check_llm.py --list   # list models
The provider (FORGE_LLM_PROVIDER) and its key are read from .env / the environment by the backend's settings; the key is never printed.
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.errors import LLMError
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
        print(f"No LLM is configured. {settings.llm_setup_hint}")
        return 2
    llm = get_llm_client()
    if args.list:
        for model in llm._client.models.list():  # type: ignore[attr-defined]  # every provider's SDK has models.list()
            actions = getattr(model, "supported_actions", None) or []  # Gemini also lists models that cannot write text
            if not actions or "generateContent" in actions:
                print(getattr(model, "id", None) or model.name)
        return 0
    usage = UsageTracker(on_retry=lambda _step, message: print(message))
    try:
        result = llm.generate_structured(
            system="Reply with JSON only.", prompt='Return {"ok": true, "word": "forge"}.', schema=Ping, step="check", usage=usage
        )
    except LLMError as exc:
        print(f"provider={settings.llm_provider} model={settings.llm_model} FAILED: {exc.message}")
        return 1
    print(f"provider={settings.llm_provider} model={settings.llm_model} ok={result.ok} word={result.word} tokens={usage.summary()['total_tokens']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
