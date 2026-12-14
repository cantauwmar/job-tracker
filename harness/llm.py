from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional, Type, TypeVar

import requests
from pydantic import BaseModel

try:
    from harness.paths import has_real_api_key
except ImportError:
    from paths import has_real_api_key

T = TypeVar("T", bound=BaseModel)

PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "gemini": {
        "label": "Google Gemini",
        "protocol": "gemini",
        "base_url": "",
        "fast_model": "gemini-3.5-flash-lite",
        "pro_model": "gemini-3.5-flash",
        "fallback_models": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
        "key_url": "https://aistudio.google.com/apikey",
        "key_label": "aistudio.google.com/apikey",
        "placeholder": "AIza...",
    },
    "openai": {
        "label": "OpenAI (GPT)",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "fast_model": "gpt-4o-mini",
        "pro_model": "gpt-4o",
        "key_url": "https://platform.openai.com/api-keys",
        "key_label": "platform.openai.com/api-keys",
        "placeholder": "sk-...",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "fast_model": "claude-haiku-4-5-20251001",
        "pro_model": "claude-sonnet-4-6",
        "key_url": "https://console.anthropic.com/settings/keys",
        "key_label": "console.anthropic.com/settings/keys",
        "placeholder": "sk-ant-...",
    },
    "mistral": {
        "label": "Mistral AI (EU)",
        "protocol": "openai",
        "base_url": "https://api.mistral.ai/v1",
        "fast_model": "mistral-small-latest",
        "pro_model": "mistral-large-latest",
        "key_url": "https://console.mistral.ai/api-keys",
        "key_label": "console.mistral.ai/api-keys",
        "placeholder": "...",
    },
    "deepseek": {
        "label": "DeepSeek",
        "protocol": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "fast_model": "deepseek-chat",
        "pro_model": "deepseek-chat",
        "key_url": "https://platform.deepseek.com/api_keys",
        "key_label": "platform.deepseek.com/api_keys",
        "placeholder": "sk-...",
    },
    "openrouter": {
        "label": "OpenRouter",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "fast_model": "google/gemini-2.5-flash-lite",
        "pro_model": "anthropic/claude-sonnet-4.5",
        "key_url": "https://openrouter.ai/keys",
        "key_label": "openrouter.ai/keys",
        "placeholder": "sk-or-...",
    },
    "custom": {
        "label": "Benutzerdefiniert (Ollama / OpenAI-kompatibel)",
        "protocol": "openai",
        "base_url": "http://localhost:11434/v1",
        "fast_model": "llama3.2",
        "pro_model": "llama3.2",
        "key_url": "",
        "key_label": "",
        "placeholder": "Optional (bei lokalem Ollama leer lassen)",
    },
}


def get_provider() -> str:
    p = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()
    return p if p in PROVIDER_PRESETS else "gemini"


def _resolve_api_key(provider: str, tier: str = "fast", api_key: Optional[str] = None) -> str:
    if api_key is not None and api_key.strip():
        return api_key.strip()
    generic = (os.getenv("LLM_API_KEY") or "").strip()
    if provider == "gemini":
        gem_std = (os.getenv("GEMINI_API_KEY") or "").strip()
        gem_pro = (os.getenv("GEMINI_PRO_API_KEY") or "").strip()
        if tier == "pro":
            return gem_pro or generic or gem_std
        return generic or gem_std
    return generic


def has_llm_configured() -> bool:
    provider = get_provider()
    if provider == "custom":
        return bool((os.getenv("LLM_BASE_URL") or "").strip())
    if provider == "gemini":
        return (
            has_real_api_key(os.getenv("LLM_API_KEY"))
            or has_real_api_key(os.getenv("GEMINI_API_KEY"))
            or has_real_api_key(os.getenv("GEMINI_PRO_API_KEY"))
        )
    return has_real_api_key(os.getenv("LLM_API_KEY"))


def _resolve_model(provider: str, tier: str = "fast") -> str:
    preset = PROVIDER_PRESETS[provider]
    if tier == "pro":
        override = (os.getenv("LLM_PRO_MODEL") or os.getenv("LLM_MODEL") or "").strip()
        return override or preset["pro_model"]
    override = (os.getenv("LLM_MODEL") or "").strip()
    return override or preset["fast_model"]


def _extract_json_text(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    if not text.startswith("{") and not text.startswith("["):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text


def _call_openai_compat(
    provider: str,
    prompt: str,
    *,
    tier: str = "fast",
    temperature: float = 0.2,
    timeout: int = 25,
    api_key: Optional[str] = None,
    json_mode: bool = False,
) -> str:
    preset = PROVIDER_PRESETS[provider]
    base_url = (os.getenv("LLM_BASE_URL") or preset["base_url"] or "").strip().rstrip("/")
    if not base_url:
        raise ValueError("LLM_BASE_URL ist nicht konfiguriert (siehe /settings).")
    key = _resolve_api_key(provider, tier=tier, api_key=api_key)
    if not key:
        if provider == "custom":
            key = "ollama"
        else:
            raise ValueError(f"Kein API-Key für {preset['label']} konfiguriert (siehe /settings).")

    model = _resolve_model(provider, tier=tier)
    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    if json_mode and provider != "custom":
        payload["response_format"] = {"type": "json_object"}

    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code == 400 and "response_format" in payload:
                payload.pop("response_format", None)
                resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in (429, 502, 503, 504) and attempt == 0:
                time.sleep(1.5)
                continue
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "").strip()
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.0)
                continue
            raise
    raise RuntimeError(f"{preset['label']} Aufruf fehlgeschlagen: {last_err}")


def _call_anthropic(
    prompt: str,
    *,
    tier: str = "fast",
    temperature: float = 0.2,
    timeout: int = 25,
    api_key: Optional[str] = None,
) -> str:
    preset = PROVIDER_PRESETS["anthropic"]
    key = _resolve_api_key("anthropic", tier=tier, api_key=api_key)
    if not key:
        raise ValueError("Kein API-Key für Anthropic (Claude) konfiguriert (siehe /settings).")

    model = _resolve_model("anthropic", tier=tier)
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": model,
        "max_tokens": 4096,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    }

    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in (429, 502, 503, 504, 529) and attempt == 0:
                time.sleep(1.5)
                continue
            resp.raise_for_status()
            data = resp.json()
            blocks = data.get("content") or []
            return "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.0)
                continue
            raise
    raise RuntimeError(f"Anthropic Aufruf fehlgeschlagen: {last_err}")


def _gemini_models_for_call(tier: str, models: Optional[List[str]]) -> List[str]:
    override = (os.getenv("LLM_PRO_MODEL") if tier == "pro" else os.getenv("LLM_MODEL")) or ""
    override = override.strip()
    base = list(models) if models else (
        ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
        if tier == "pro"
        else list(PROVIDER_PRESETS["gemini"]["fallback_models"])
    )
    if override and override not in base:
        return [override] + base
    return base


def _call_gemini(
    prompt: str,
    *,
    schema: Optional[Type[T]] = None,
    tier: str = "fast",
    temperature: float = 0.2,
    timeout: int = 25,
    api_key: Optional[str] = None,
    client: Any = None,
    models: Optional[List[str]] = None,
) -> Any:
    from google import genai
    from google.genai.types import HttpOptions, HttpRetryOptions

    keys_to_try: List[str] = []
    if client is None:
        primary_key = _resolve_api_key("gemini", tier=tier, api_key=api_key)
        if not primary_key:
            raise ValueError("GEMINI_API_KEY ist nicht gesetzt (siehe /settings).")
        keys_to_try.append(primary_key)
        if api_key is None:
            for extra in (
                (os.getenv("GEMINI_API_KEY") or "").strip(),
                (os.getenv("GEMINI_PRO_API_KEY") or "").strip(),
            ):
                if extra and extra not in keys_to_try:
                    keys_to_try.append(extra)
    else:
        keys_to_try.append("")

    cfg: Dict[str, Any] = {"temperature": temperature}
    if schema is not None:
        cfg["response_mime_type"] = "application/json"
        cfg["response_schema"] = schema

    last_err: Optional[Exception] = None
    model_list = _gemini_models_for_call(tier, models)
    for k_idx, key in enumerate(keys_to_try):
        active_client = client or genai.Client(
            api_key=key,
            http_options=HttpOptions(
                timeout=max(5000, int(timeout * 1000)),
                retry_options=HttpRetryOptions(attempts=1),
            ),
        )
        for model_name in model_list:
            for attempt in range(2):
                try:
                    res = active_client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=cfg,
                    )
                    if schema is not None:
                        return schema.model_validate_json(res.text)
                    return (res.text or "").strip()
                except Exception as e:
                    last_err = e
                    err_msg = str(e)
                    if attempt == 0 and ("503" in err_msg or "UNAVAILABLE" in err_msg or "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg):
                        time.sleep(2.0)
                        continue
                    break
        if k_idx + 1 < len(keys_to_try):
            time.sleep(1.0)

    err_str = str(last_err or "")
    if "503" in err_str or "UNAVAILABLE" in err_str:
        raise RuntimeError(
            "Gemini ist aktuell überlastet (503 UNAVAILABLE) — bitte kurz warten und erneut versuchen "
            "oder in /settings#keys auf einen anderen KI-Anbieter (z. B. OpenAI/Claude/Mistral) wechseln."
        )
    raise RuntimeError(f"Gemini Aufruf fehlgeschlagen: {last_err}")


def generate_text(
    prompt: str,
    *,
    tier: str = "fast",
    temperature: float = 0.2,
    timeout: int = 25,
    api_key: Optional[str] = None,
    client: Any = None,
    models: Optional[List[str]] = None,
) -> str:
    provider = "gemini" if client is not None else get_provider()
    protocol = PROVIDER_PRESETS[provider]["protocol"]
    if protocol == "gemini":
        return _call_gemini(
            prompt, schema=None, tier=tier, temperature=temperature, timeout=timeout,
            api_key=api_key, client=client, models=models,
        )
    if protocol == "anthropic":
        return _call_anthropic(prompt, tier=tier, temperature=temperature, timeout=timeout, api_key=api_key)
    return _call_openai_compat(provider, prompt, tier=tier, temperature=temperature, timeout=timeout, api_key=api_key)


def generate_json(
    prompt: str,
    schema: Type[T],
    *,
    tier: str = "fast",
    temperature: float = 0.2,
    timeout: int = 25,
    api_key: Optional[str] = None,
    client: Any = None,
    models: Optional[List[str]] = None,
) -> T:
    provider = "gemini" if client is not None else get_provider()
    protocol = PROVIDER_PRESETS[provider]["protocol"]
    if protocol == "gemini":
        return _call_gemini(
            prompt, schema=schema, tier=tier, temperature=temperature, timeout=timeout,
            api_key=api_key, client=client, models=models,
        )

    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    json_prompt = (
        f"{prompt}\n\n"
        "ANTWORTE AUSSCHLIESSLICH ALS VALIDES JSON-OBJEKT GEMÄSS FOLGENDEM JSON-SCHEMA "
        "(kein Markdown-Block, keine Erklärungen):\n"
        f"{schema_json}"
    )
    if protocol == "anthropic":
        raw = _call_anthropic(json_prompt, tier=tier, temperature=temperature, timeout=timeout, api_key=api_key)
    else:
        raw = _call_openai_compat(
            provider, json_prompt, tier=tier, temperature=temperature, timeout=timeout,
            api_key=api_key, json_mode=True,
        )
    return schema.model_validate_json(_extract_json_text(raw))
