"""Configuration loading."""

from __future__ import annotations

from pathlib import Path

from app.core.config import Settings


def test_blank_values_in_env_file_mean_unset(tmp_path: Path) -> None:
    # .env.example ships optional settings as blank lines; copying it to .env must not break startup.
    env = tmp_path / ".env"
    env.write_text("FORGE_PRICE_INPUT_PER_MTOK=\nFORGE_PRICE_OUTPUT_PER_MTOK=\nFORGE_MAX_FILES=\nFORGE_GEMINI_MODEL=gemini-test\n", encoding="utf-8")
    settings = Settings(_env_file=env)
    assert settings.price_input_per_mtok is None and settings.price_output_per_mtok is None
    assert settings.max_files == 5000 and settings.gemini_model == "gemini-test"


def test_tests_never_see_a_real_api_key() -> None:
    from app.core.config import get_settings

    assert get_settings().llm_configured is False
