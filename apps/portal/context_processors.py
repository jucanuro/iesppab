from django.conf import settings


def portal(request):
    """Menú y datos generales; solo se calculan en el host del portal o en /sitio/."""
    if not getattr(request, "es_portal", False) and not request.path.startswith("/sitio/"):
        return {}
    from . import services
    from .models import ConfiguracionSitio, Plataforma

    return {
        "sitio": ConfiguracionSitio.actual(),
        "menu": services.arbol_menu("principal"),
        "menu_superior": services.arbol_menu("superior"),
        "plataformas_pie": Plataforma.objects.filter(visible=True),
        "url_originalidad": settings.PORTAL_URL_ORIGINALIDAD,
    }
