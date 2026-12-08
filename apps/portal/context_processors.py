from pathlib import Path

from django.conf import settings


def _version_estaticos() -> int:
    """Cambia cuando cambian el CSS o el JS: evita que el navegador use copias viejas."""
    carpeta = Path(__file__).resolve().parent / "static" / "portal"
    return int(max((carpeta / n).stat().st_mtime for n in ("portal.css", "portal.js")))


def portal(request):
    """Menú y datos generales; solo se calculan en el host del portal o en /sitio/."""
    if not getattr(request, "es_portal", False) and not request.path.startswith("/sitio/"):
        return {}
    from . import services
    from .models import ConfiguracionSitio, EnlaceInteres, Plataforma

    import json

    from django.utils.safestring import mark_safe

    sitio = ConfiguracionSitio.actual()
    base = f"{request.scheme}://{request.get_host()}"
    datos = {
        "@context": "https://schema.org",
        "@type": "CollegeOrUniversity",
        "name": sitio.nombre,
        "url": base + "/",
        "telephone": sitio.telefono,
        "email": sitio.correo_direccion,
        "address": {
            "@type": "PostalAddress", "streetAddress": sitio.direccion,
            "addressLocality": "San Miguel", "addressRegion": "Cajamarca", "addressCountry": "PE",
        },
        "sameAs": [u for u in (sitio.facebook, sitio.youtube, sitio.tiktok) if u],
    }
    # Escapa < > & para que nada del panel pueda cerrar el <script>.
    ld = json.dumps(datos, ensure_ascii=False)
    for car, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        ld = ld.replace(car, esc)
    return {
        "url_base": base,
        "url_canonica": base + request.path,
        "ld_json": mark_safe(ld),
        "sitio": sitio,
        "menu": services.arbol_menu("principal"),
        "menu_superior": services.arbol_menu("superior"),
        "plataformas_pie": Plataforma.objects.filter(visible=True),
        "enlaces_interes": EnlaceInteres.objects.filter(visible=True),
        "plataformas": Plataforma.objects.filter(visible=True),
        "url_revista": next(
            (p.url for p in Plataforma.objects.filter(titulo__iexact="Revista")), "#"
        ),
        "version_estaticos": _version_estaticos(),
        "url_originalidad": settings.PORTAL_URL_ORIGINALIDAD,
    }
