"""Configuration helpers for the Obscura browser agent."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel

AGENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AGENT_DIR.parent
DEFAULT_OBSCURA_BIN = AGENT_DIR / "bin" / "obscura"

LLMProvider = Literal["google", "openrouter", "openai", "groq"]

DEFAULT_MODELS: dict[LLMProvider, str] = {
    "google": "gemini-2.5-flash",
    "openrouter": "openai/gpt-4o-mini",
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
}


def load_project_env() -> None:
    """Load environment variables from the project root .env if present."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)


def resolve_obscura_binary(explicit_path: str | Path | None = None) -> Path:
    """Locate the Obscura binary from explicit path, OBSCURA_BIN, agent/bin, or PATH."""
    candidates: list[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    env_bin = os.getenv("OBSCURA_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    candidates.append(DEFAULT_OBSCURA_BIN)

    for candidate in candidates:
        expanded = candidate.expanduser()
        if expanded.is_file() and os.access(expanded, os.X_OK):
            return expanded.resolve()

    which_path = shutil.which("obscura")
    if which_path:
        return Path(which_path).resolve()

    raise FileNotFoundError(
        "Obscura binary not found. Expected it at "
        f"'{DEFAULT_OBSCURA_BIN}', in OBSCURA_BIN, or on PATH. "
        "Download a release binary from https://github.com/h4ckf0r0day/obscura/releases"
    )


def detect_provider(preferred: str | None = None) -> LLMProvider:
    """Resolve the LLM provider from argument, AGENT_LLM_PROVIDER, or available API keys."""
    load_project_env()
    raw = (preferred or os.getenv("AGENT_LLM_PROVIDER") or "").strip().lower()
    if raw:
        if raw in ("google", "gemini"):
            return "google"
        if raw in ("openrouter", "openai", "groq"):
            return raw  # type: ignore[return-value]
        raise ValueError(
            f"Unsupported LLM provider '{raw}'. Choose from: google, openrouter, openai, groq."
        )

    if os.getenv("OPENROUTER_API_KEY"):
        return "openrouter"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    if os.getenv("GROQ_API_KEY"):
        return "groq"
    if os.getenv("GOOGLE_API_KEY"):
        return "google"

    raise RuntimeError(
        "No LLM API key found. Set GOOGLE_API_KEY, OPENROUTER_API_KEY, OPENAI_API_KEY, "
        "or GROQ_API_KEY in .env or environment variables."
    )


def create_llm(
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.0,
) -> BaseChatModel:
    """Instantiate a LangChain chat model configured for tool calling."""
    resolved_provider = detect_provider(provider)
    resolved_model = (
        model
        or os.getenv("AGENT_LLM_MODEL")
        or DEFAULT_MODELS[resolved_provider]
    )

    if resolved_provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is required when using the 'google' provider.")
        return ChatGoogleGenerativeAI(
            model=resolved_model,
            google_api_key=api_key,
            temperature=temperature,
        )

    if resolved_provider == "openrouter":
        from langchain_openai import ChatOpenAI

        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY is required when using the 'openrouter' provider.")
        return ChatOpenAI(
            model=resolved_model,
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=temperature,
        )

    if resolved_provider == "openai":
        from langchain_openai import ChatOpenAI

        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when using the 'openai' provider.")
        return ChatOpenAI(
            model=resolved_model,
            api_key=api_key,
            temperature=temperature,
        )

    from langchain_groq import ChatGroq

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is required when using the 'groq' provider.")
    return ChatGroq(
        model=resolved_model,
        groq_api_key=api_key,
        temperature=temperature,
    )
