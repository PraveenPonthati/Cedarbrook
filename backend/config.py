"""Which LLM provider and keys this deployment uses. Stdlib only, shared by the API, the voice worker,
the text harness and run.py, so there is one place that decides.

Set ONE of these in .env:
  GROQ_API_KEY=gsk_...      -> Groq, openai/gpt-oss-120b
  OPENAI_API_KEY=sk-...     -> OpenAI, gpt-4.1-mini
(An OPENAI_API_KEY that starts with gsk_ is treated as a Groq key, for older .env files.)
Any other OpenAI-compatible provider: set OPENAI_API_KEY plus OPENAI_BASE_URL and LLM_MODEL.
"""
from __future__ import annotations

import os

GROQ_URL = "https://api.groq.com/openai/v1"
OPENAI_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = {"groq": "openai/gpt-oss-120b", "openai": "gpt-4.1-mini"}
# The simulated caller in tests/harness.py; on Groq a different model uses a separate rate-limit bucket.
DEFAULT_CALLER_MODEL = {"groq": "openai/gpt-oss-20b", "openai": "gpt-4.1-mini"}


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def llm_config() -> dict:
    """{'provider', 'api_key', 'base_url', 'model', 'caller_model'}; api_key is '' when none is set."""
    groq, oai, base = _env("GROQ_API_KEY"), _env("OPENAI_API_KEY"), _env("OPENAI_BASE_URL")
    if groq:
        key, provider = groq, "groq"
    elif oai.startswith("gsk_"):
        key, provider = oai, "groq"
    else:
        key, provider = oai, "openai"
    if base:
        if "groq.com" in base:
            provider = "groq"
        elif "api.openai.com" not in base:
            provider = "custom"
    else:
        base = GROQ_URL if provider == "groq" else OPENAI_URL
    model = _env("LLM_MODEL") or DEFAULT_MODEL.get(provider, DEFAULT_MODEL["openai"])
    caller = _env("CALLER_MODEL") or DEFAULT_CALLER_MODEL.get(provider, model)
    return {"provider": provider, "api_key": key, "base_url": base, "model": model, "caller_model": caller}


# What the voice line needs. The API and staff console run without any of these.
VOICE_KEYS = {
    "LIVEKIT_URL": "LiveKit Cloud project URL (wss://....livekit.cloud)",
    "LIVEKIT_API_KEY": "LiveKit Cloud -> Settings -> API keys",
    "LIVEKIT_API_SECRET": "LiveKit Cloud -> Settings -> API keys",
    "DEEPGRAM_API_KEY": "speech-to-text, console.deepgram.com",
    "CARTESIA_API_KEY": "text-to-speech, play.cartesia.ai",
    "CARTESIA_VOICE_ID": "voice id copied from the Cartesia playground (pick an Indian English / Hindi voice)",
}


def missing_voice_keys() -> list[str]:
    missing = [k for k in VOICE_KEYS if not _env(k)]
    if not llm_config()["api_key"]:
        missing.append("GROQ_API_KEY or OPENAI_API_KEY")
    return missing
