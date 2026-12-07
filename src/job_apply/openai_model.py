"""Direct OpenAI model binding for the local Resume Studio."""

from __future__ import annotations

import os

from dotenv import dotenv_values, find_dotenv
from langchain_openai import ChatOpenAI


class OpenAIModelConfigurationError(ValueError):
    """A required local OpenAI setting is missing or still a placeholder."""


def build_openai_chat_model() -> ChatOpenAI:
    """Build a model for the JD-led graph without using Foundry credentials."""

    # A stale machine-level key must not override this project's local key.
    dotenv_path = find_dotenv(usecwd=True)
    local_settings = dotenv_values(dotenv_path) if dotenv_path else {}
    api_key = (
        local_settings.get("OPENAI_API_KEY")
        if "OPENAI_API_KEY" in local_settings
        else os.getenv("OPENAI_API_KEY", "")
    ) or ""
    model = (
        local_settings.get("OPENAI_MODEL")
        if "OPENAI_MODEL" in local_settings
        else os.getenv("OPENAI_MODEL", "")
    ) or ""
    api_key = api_key.strip()
    model = model.strip()
    if not api_key or api_key.casefold().startswith("your_"):
        raise OpenAIModelConfigurationError("OPENAI_API_KEY is not configured for Resume Studio.")
    if not model or model.casefold().startswith("your_"):
        raise OpenAIModelConfigurationError("OPENAI_MODEL is not configured for Resume Studio.")

    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url="https://api.openai.com/v1",
        store=False,
        max_retries=0,
    )
