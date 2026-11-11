from __future__ import annotations

from app.config import Settings, get_settings
from app.providers.base import LLMProvider


def get_provider(name: str | None = None, settings: Settings | None = None) -> LLMProvider:
    settings = settings or get_settings()
    name = name or settings.llm_provider
    if name == "mock":
        from app.providers.mock import MockProvider

        return MockProvider()
    if name == "anthropic":
        from app.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings)
    raise ValueError(f"unknown LLM provider: {name}")
