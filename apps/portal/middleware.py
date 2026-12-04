"""Enruta el dominio principal (iesp-alfonsobarranteslingan.edu.pe) al portal.

Para cualquier otro host no hace nada: originalidad y aniversario siguen igual.
"""
from __future__ import annotations

from django.conf import settings
from django.utils.cache import patch_vary_headers

URLCONF_PORTAL = "apps.portal.urls_publicas"


def es_host_portal(request) -> bool:
    hosts = getattr(settings, "PORTAL_HOSTS", []) or []
    if not hosts:
        return False
    try:
        actual = request.get_host()
    except Exception:  # DisallowedHost: lo maneja Django más adelante.
        return False
    return actual.split(":")[0].lower() in hosts


class PortalHostMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        es_portal = es_host_portal(request)
        request.es_portal = es_portal
        if es_portal:
            request.urlconf = URLCONF_PORTAL
        response = self.get_response(request)
        if es_portal:
            # Permite videos de YouTube embebidos (mensaje de la directora).
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            patch_vary_headers(response, ("Host",))
        return response
