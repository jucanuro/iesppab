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

from apps.redaccion.exceptions import AssistantProviderError

logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"

DEFAULT_MODELS = {
    "gemini": "gemini-3.6-flash",
    "anthropic": "claude-haiku-5-5",
}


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


def ask_json(system: str, prompt: str) -> LlmAnswer:
    """Envía la consulta y devuelve el JSON que respondió el modelo."""
    provider, model, api_key = provider_settings()
    if not api_key:
        raise AssistantProviderError(
            "El asistente no tiene clave de API configurada. Avisa al administrador."
        )
    timeout = float(getattr(settings, "REDACCION_LLM_TIMEOUT", 60))

    try:
        if provider == "gemini":
            text = _ask_gemini(system, prompt, model, api_key, timeout)
        else:
            text = _ask_anthropic(system, prompt, model, api_key, timeout)
    except requests.RequestException as exc:
        logger.warning("Asistente de redacción: error de red con %s: %s", provider, exc)
        raise AssistantProviderError(
            "No se pudo contactar al servicio de sugerencias. Inténtalo en unos minutos."
        ) from exc

    return LlmAnswer(data=parse_json(text), provider=provider, model=model)


def _raise_for_status(response: requests.Response, provider: str) -> None:
    if response.status_code == 200:
        return
    logger.warning(
        "Asistente de redacción: %s respondió %s: %s",
        provider,
        response.status_code,
        response.text[:300],
    )
    if response.status_code == 429:
        raise AssistantProviderError(
            "El servicio de sugerencias alcanzó su cuota. Inténtalo más tarde."
        )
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
