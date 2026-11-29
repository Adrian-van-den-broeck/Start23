"""Shared pytest configuration for the backend test suite."""

import os
from collections.abc import Iterator

import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings_from_local_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Keep every test hermetic from a developer's local configuration.

    Tests build ``Settings(...)`` directly. Without this fixture pydantic-settings
    would also read ``backend/.env`` and any exported ``START23_*`` variables, so
    a local OpenAI or Supabase key would make tests call live services and turn
    the deterministic fallback paths into nondeterministic LLM output.
    """
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in list(os.environ):
        if name.upper().startswith("START23_"):
            monkeypatch.delenv(name)
    yield
