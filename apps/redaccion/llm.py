"""
Cliente mínimo del modelo de lenguaje (sin dependencias nuevas: usa requests).

Proveedores: "gemini" (Google AI Studio) y "anthropic" (Claude). Se elige con
REDACCION_LLM_PROVIDER y el modelo con REDACCION_LLM_MODEL; las claves vienen
del .env (GEMINI_API_KEY / ANTHROPIC_API_KEY).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import requests
from django.conf import settings

from apps.redaccion.exceptions import AssistantBusyError, AssistantProviderError

logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "anthropic": "claude-haiku-5-5",
}
# Modelo de respaldo si el principal está saturado (REDACCION_LLM_FALLBACK_MODEL
# lo cambia; vacío en "none" lo desactiva).
DEFAULT_FALLBACKS = {
    "gemini": "gemini-3.1-flash-lite",
    "anthropic": "claude-sonnet-5-5",
}
BUSY_MESSAGE = (
    "El servicio de sugerencias está saturado en este momento. Inténtalo de nuevo en unos minutos."
)


@dataclass(frozen=True)
class LlmAnswer:
    data: dict
    provider: str
    model: str


def provider_settings() -> tuple[str, str, str]:
    provider = (getattr(settings, "REDACCION_LLM_PROVIDER", "") or "gemini").strip().lower()
    if provider not in DEFAULT_MODELS:
        raise AssistantProviderError("El proveedor del asistente no está bien configurado.")
    model = (getattr(settings, "REDACCION_LLM_MODEL", "") or DEFAULT_MODELS[provider]).strip()
    key_name = "GEMINI_API_KEY" if provider == "gemini" else "ANTHROPIC_API_KEY"
    api_key = (getattr(settings, key_name, "") or "").strip()
    return provider, model, api_key


def is_configured() -> bool:
    try:
        return bool(provider_settings()[2])
    except AssistantProviderError:
        return False


def fallback_model(provider: str, model: str) -> str:
    configured = (getattr(settings, "REDACCION_LLM_FALLBACK_MODEL", "") or "").strip()
    if configured.lower() == "none":
        return ""
    fallback = configured or DEFAULT_FALLBACKS[provider]
    return "" if fallback == model else fallback


def _ask_once(provider: str, model: str, api_key: str, system: str, prompt: str, timeout: float) -> str:
    try:
        if provider == "gemini":
            return _ask_gemini(system, prompt, model, api_key, timeout)
        return _ask_anthropic(system, prompt, model, api_key, timeout)
    except requests.Timeout as exc:
        logger.warning("Asistente de redacción: %s (%s) no respondió en %ss", provider, model, timeout)
        raise AssistantBusyError(BUSY_MESSAGE) from exc
    except requests.RequestException as exc:
        logger.warning("Asistente de redacción: error de red con %s: %s", provider, exc)
        raise AssistantProviderError(
            "No se pudo contactar al servicio de sugerencias. Inténtalo en unos minutos."
        ) from exc


def ask_json(system: str, prompt: str) -> LlmAnswer:
    """
    Envía la consulta y devuelve el JSON del modelo. Si el modelo principal está
    saturado (429/500/503 o sin respuesta a tiempo), reintenta una vez con el
    modelo de respaldo; si también falla, avisa que el servicio está saturado.
    """
    provider, model, api_key = provider_settings()
    if not api_key:
        raise AssistantProviderError(
            "El asistente no tiene clave de API configurada. Avisa al administrador."
        )
    timeout = float(getattr(settings, "REDACCION_LLM_TIMEOUT", 40))

    used = model
    try:
        text = _ask_once(provider, model, api_key, system, prompt, timeout)
    except AssistantBusyError:
        backup = fallback_model(provider, model)
        if not backup:
            raise
        logger.warning("Asistente de redacción: %s saturado, reintento con %s", model, backup)
        text = _ask_once(provider, backup, api_key, system, prompt, timeout)
        used = backup

    return LlmAnswer(data=parse_json(text), provider=provider, model=used)


def _raise_for_status(response: requests.Response, provider: str) -> None:
    if response.status_code == 200:
        return
    logger.warning(
        "Asistente de redacción: %s respondió %s: %s",
        provider,
        response.status_code,
        response.text[:300],
    )
    if response.status_code in (429, 500, 502, 503, 504):
        raise AssistantBusyError(BUSY_MESSAGE)
    raise AssistantProviderError("El servicio de sugerencias no respondió correctamente.")


def _ask_gemini(system: str, prompt: str, model: str, api_key: str, timeout: float) -> str:
    response = requests.post(
        GEMINI_URL.format(model=model),
        headers={"x-goog-api-key": api_key},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
        },
        timeout=timeout,
    )
    _raise_for_status(response, "gemini")
    data = response.json()
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))


def _ask_anthropic(system: str, prompt: str, model: str, api_key: str, timeout: float) -> str:
    response = requests.post(
        ANTHROPIC_URL,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 1500,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=timeout,
    )
    _raise_for_status(response, "anthropic")
    data = response.json()
    return "".join(
        block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"
    )


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def parse_json(text: str) -> dict:
    """Acepta JSON puro o rodeado de texto/```json; falla con error controlado."""
    match = _JSON_BLOCK.search(text or "")
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            return data
    raise AssistantProviderError(
        "El servicio de sugerencias devolvió una respuesta no válida. Inténtalo de nuevo."
    )
