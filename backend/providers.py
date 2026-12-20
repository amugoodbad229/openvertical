"""BYOS / BYOK provider registry for OpenVertical.

The same provider IDs are mirrored in:
  * config/bots.json
  * ui/src/lib/studio.ts
  * ui/src/components/SubscriptionModal.tsx

API keys are read only from backend environment variables and are never sent
to the browser. Subscription OAuth modes rely on the locally authenticated
provider CLI/session; local endpoint modes target OpenAI-compatible servers.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

DEFAULT_PROVIDER_ID = "fireworks-nexus-auto"

AUTH_MODES = ("subscription_oauth", "api_key", "local_endpoint")


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    vendor: str
    label: str
    short_label: str
    mode: str
    description: str
    auth_hint: str
    env_var: Optional[str] = None
    base_url_env: Optional[str] = None
    default_base_url: Optional[str] = None
    accent: str = "#34d399"


PROVIDER_SPECS: List[ProviderSpec] = [
    # --- Subscription OAuth -------------------------------------------------
    ProviderSpec(
        id="claude-pro-max-oauth",
        vendor="Anthropic",
        label="Claude Pro / Max",
        short_label="Claude Pro/Max",
        mode="subscription_oauth",
        description="Use an existing Claude Pro or Max subscription through the local Claude OAuth session.",
        auth_hint="Claude Pro/Max OAuth session",
        accent="#f59e0b",
    ),
    ProviderSpec(
        id="chatgpt-plus-pro-oauth",
        vendor="OpenAI",
        label="ChatGPT Plus / Pro",
        short_label="ChatGPT Plus/Pro",
        mode="subscription_oauth",
        description="Use a ChatGPT Plus or Pro subscription through the local Codex / ChatGPT OAuth session.",
        auth_hint="ChatGPT OAuth session",
        accent="#10b981",
    ),
    ProviderSpec(
        id="antigravity-agy",
        vendor="Google Antigravity",
        label="Antigravity (AGY) Subscription",
        short_label="AGY Subscription",
        mode="subscription_oauth",
        description="Use the Antigravity (AGY) subscription session for agentic routing and worktree orchestration.",
        auth_hint="AGY OAuth / CLI session",
        accent="#8b5cf6",
    ),
    ProviderSpec(
        id="opencode-subscription",
        vendor="OpenCode",
        label="OpenCode Subscription",
        short_label="OpenCode Sub",
        mode="subscription_oauth",
        description="Use an authenticated OpenCode subscription session (opencode auth login).",
        auth_hint="opencode auth login session",
        accent="#f472b6",
    ),
    # --- API key modes ------------------------------------------------------
    ProviderSpec(
        id="anthropic-api-key",
        vendor="Anthropic",
        label="Claude API Key",
        short_label="Anthropic API",
        mode="api_key",
        description="Route through the Anthropic API with a key stored in the backend environment.",
        auth_hint="ANTHROPIC_API_KEY",
        env_var="ANTHROPIC_API_KEY",
        base_url_env="ANTHROPIC_BASE_URL",
        default_base_url="https://api.anthropic.com",
        accent="#f59e0b",
    ),
    ProviderSpec(
        id="openai-api-key",
        vendor="OpenAI",
        label="OpenAI API Key",
        short_label="OpenAI API",
        mode="api_key",
        description="Route through the OpenAI API (or an OpenAI-compatible gateway) using an API key.",
        auth_hint="OPENAI_API_KEY",
        env_var="OPENAI_API_KEY",
        base_url_env="OPENAI_BASE_URL",
        default_base_url="https://api.openai.com/v1",
        accent="#10b981",
    ),
    ProviderSpec(
        id="antigravity-api-key",
        vendor="Google Antigravity",
        label="Antigravity (AGY) API Key",
        short_label="AGY API",
        mode="api_key",
        description="Use an Antigravity API key for headless AGY dispatch without an interactive subscription session.",
        auth_hint="ANTIGRAVITY_API_KEY",
        env_var="ANTIGRAVITY_API_KEY",
        base_url_env="ANTIGRAVITY_BASE_URL",
        default_base_url=None,
        accent="#8b5cf6",
    ),
    ProviderSpec(
        id="deepseek-api-key",
        vendor="DeepSeek",
        label="DeepSeek API Key",
        short_label="DeepSeek",
        mode="api_key",
        description="OpenAI-compatible DeepSeek chat and reasoner routing using an API key.",
        auth_hint="DEEPSEEK_API_KEY",
        env_var="DEEPSEEK_API_KEY",
        base_url_env="DEEPSEEK_BASE_URL",
        default_base_url="https://api.deepseek.com/v1",
        accent="#38bdf8",
    ),
    ProviderSpec(
        id="opencode-api-key",
        vendor="OpenCode",
        label="OpenCode API Key",
        short_label="OpenCode API",
        mode="api_key",
        description="Route through OpenCode using an API key (optionally with OPENCODE_BASE_URL).",
        auth_hint="OPENCODE_API_KEY",
        env_var="OPENCODE_API_KEY",
        base_url_env="OPENCODE_BASE_URL",
        default_base_url=None,
        accent="#f472b6",
    ),
    ProviderSpec(
        id="openrouter-api-key",
        vendor="OpenRouter",
        label="OpenRouter API Key",
        short_label="OpenRouter",
        mode="api_key",
        description="Route across OpenRouter-hosted models with a single OpenRouter API key.",
        auth_hint="OPENROUTER_API_KEY",
        env_var="OPENROUTER_API_KEY",
        base_url_env="OPENROUTER_BASE_URL",
        default_base_url="https://openrouter.ai/api/v1",
        accent="#f97316",
    ),
    ProviderSpec(
        id="fireworks-nexus-auto",
        vendor="Fireworks",
        label="Fireworks Nexus Auto",
        short_label="Fireworks Nexus",
        mode="api_key",
        description="Automatic model routing through Fireworks Nexus (blueprint default routing).",
        auth_hint="FIREWORKS_API_KEY",
        env_var="FIREWORKS_API_KEY",
        base_url_env="FIREWORKS_BASE_URL",
        default_base_url="https://api.fireworks.ai/inference/v1",
        accent="#ec4899",
    ),
    # --- Local OpenAI-compatible endpoints ---------------------------------
    ProviderSpec(
        id="ollama-local",
        vendor="Local",
        label="Ollama (Local)",
        short_label="Ollama Local",
        mode="local_endpoint",
        description="Local Ollama OpenAI-compatible endpoint. No cloud key is required by default.",
        auth_hint="OLLAMA_BASE_URL (default http://localhost:11434/v1)",
        env_var="OLLAMA_API_KEY",
        base_url_env="OLLAMA_BASE_URL",
        default_base_url="http://localhost:11434/v1",
        accent="#22d3ee",
    ),
    ProviderSpec(
        id="lmstudio-local",
        vendor="Local",
        label="LM Studio (Local)",
        short_label="LM Studio",
        mode="local_endpoint",
        description="Local LM Studio OpenAI-compatible server endpoint. No cloud key is required by default.",
        auth_hint="LMSTUDIO_BASE_URL (default http://localhost:1234/v1)",
        env_var="LMSTUDIO_API_KEY",
        base_url_env="LMSTUDIO_BASE_URL",
        default_base_url="http://localhost:1234/v1",
        accent="#a78bfa",
    ),
]

PROVIDER_BY_ID: Dict[str, ProviderSpec] = {spec.id: spec for spec in PROVIDER_SPECS}

# Backwards-compatible aliases from earlier blueprint / UI drafts.
PROVIDER_ALIASES: Dict[str, str] = {
    "fireworks-nexus-api": "fireworks-nexus-auto",
    "claude-pro-max": "claude-pro-max-oauth",
    "chatgpt-plus-pro": "chatgpt-plus-pro-oauth",
    "antigravity": "antigravity-agy",
    "deepseek": "deepseek-api-key",
    "openrouter": "openrouter-api-key",
    "opencode": "opencode-subscription",
    "ollama": "ollama-local",
    "lmstudio": "lmstudio-local",
}


def normalize_provider_id(provider_id: Optional[str]) -> Optional[str]:
    if not provider_id:
        return None
    key = str(provider_id).strip().lower()
    key = PROVIDER_ALIASES.get(key, key)
    return key if key in PROVIDER_BY_ID else None


def resolve_provider(provider_id: Optional[str] = None) -> Dict[str, Any]:
    """Returns routing + credential configuration for a provider id."""
    if provider_id is not None and str(provider_id).strip():
        normalized = normalize_provider_id(provider_id)
        if normalized is None:
            valid = ", ".join(PROVIDER_BY_ID.keys())
            raise ValueError(f"Unknown auth_provider {provider_id!r}. Supported providers: {valid}")
    else:
        normalized = DEFAULT_PROVIDER_ID
    spec = PROVIDER_BY_ID.get(normalized)
    if spec is None:
        valid = ", ".join(PROVIDER_BY_ID.keys())
        raise ValueError(f"Unknown auth_provider {provider_id!r}. Supported providers: {valid}")

    base_url: Optional[str] = None
    if spec.base_url_env:
        base_url = os.environ.get(spec.base_url_env) or spec.default_base_url
    elif spec.default_base_url:
        base_url = spec.default_base_url

    env_var = spec.env_var
    key_present = bool(env_var and os.environ.get(env_var))

    if spec.mode == "subscription_oauth":
        configured = True
        credential_source = "oauth_session"
        missing: List[str] = []
        warning: Optional[str] = None
    elif spec.mode == "local_endpoint":
        configured = bool(base_url)
        credential_source = "local_endpoint"
        missing = []
        warning = (
            None
            if base_url
            else f"Set {spec.base_url_env or 'the endpoint URL'} to an OpenAI-compatible server."
        )
    else:  # api_key
        configured = key_present
        credential_source = "environment" if key_present else "missing"
        missing = [] if key_present else ([env_var] if env_var else [])
        warning = (
            None
            if key_present
            else (
                f"{env_var} is not set in the backend environment. "
                "External provider calls are disabled; the local autonomous orchestrator fallback will run."
            )
        )

    payload = asdict(spec)
    payload.update(
        {
            "configured": configured,
            "credential_source": credential_source,
            "missing": missing,
            "base_url": base_url,
            "api_key_present": key_present,
            "warning": warning,
        }
    )
    return payload


def list_providers() -> List[Dict[str, Any]]:
    return [resolve_provider(spec.id) for spec in PROVIDER_SPECS]
