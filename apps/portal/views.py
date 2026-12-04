from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.utils.html import escape
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from . import services
from .exceptions import MensajeInvalidoError
from .models import (
    Beneficio, CategoriaNoticia, Cifra, Diapositiva, Etapa, FotoGaleria, Hito, Noticia,
    Pagina, Persona,
)


def inicio(request):
    return render(request, "portal/inicio.html", {
        "diapositivas": Diapositiva.objects.filter(activa=True),
        "beneficios": Beneficio.objects.all(),
        "etapas": Etapa.objects.all(),
        "cifras": Cifra.objects.all(),
        "galeria": FotoGaleria.objects.filter(visible=True)[:7],
        "noticias": Noticia.objects.filter(publicada=True).select_related("categoria")[:4],
    })


@require_http_methods(["GET", "POST"])
def pagina(request, slug):
    pag = get_object_or_404(Pagina, slug=slug, publicada=True)
    if request.method == "POST" and pag.plantilla in ("contacto", "mesa_partes"):
        tipo = "tramite" if pag.plantilla == "mesa_partes" else "contacto"
        try:
            services.registrar_mensaje(request.POST, request.FILES.get("adjunto"), tipo=tipo)
        except MensajeInvalidoError as exc:
            messages.error(request, str(exc))
            return render(request, "portal/pagina.html", _ctx_pagina(pag, datos=request.POST), status=400)
        messages.success(request, "¡Recibido! Te responderemos al correo indicado.")
        return redirect(pag.get_absolute_url())
    return render(request, "portal/pagina.html", _ctx_pagina(pag))


def _ctx_pagina(pag, **extra):
    raiz, lateral = services.hermanos_de(pag)
    ctx = {
        "pagina": pag,
        "raiz": raiz,
        "lateral": lateral,
        "documentos": pag.documentos.filter(publicado=True),
        **extra,
    }
    if pag.plantilla == "directorio":
        visibles = Persona.objects.filter(visible=True)
        ctx["autoridades"] = visibles.filter(tipo="autoridad")
        ctx["docentes"] = visibles.filter(tipo="docente")
        ctx["administrativos"] = visibles.filter(tipo="administrativo")
    elif pag.plantilla == "historia":
        ctx["hitos"] = Hito.objects.all()
    elif pag.plantilla == "organigrama":
        ctx["autoridades"] = Persona.objects.filter(visible=True, tipo="autoridad")
    return ctx


def noticias(request):
    qs = Noticia.objects.filter(publicada=True).select_related("categoria")
    cat = request.GET.get("categoria", "")
    if cat:
        qs = qs.filter(categoria__slug=cat)
    if request.GET.get("tipo") == "eventos":
        qs = qs.filter(es_evento=True)
    pagina_obj = Paginator(qs, 9).get_page(request.GET.get("p"))
    return render(request, "portal/noticias.html", {
        "noticias": pagina_obj,
        "categorias": CategoriaNoticia.objects.all(),
        "cat": cat,
    })


def noticia(request, slug):
    n = get_object_or_404(Noticia.objects.select_related("categoria"), slug=slug, publicada=True)
    otras = Noticia.objects.filter(publicada=True).exclude(pk=n.pk)[:3]
    return render(request, "portal/noticia.html", {"n": n, "otras": otras})


def buscar(request):
    q = request.GET.get("q", "")
    return render(request, "portal/buscar.html", {"q": q, "resultados": services.buscar(q)})


def robots(request):
    base = f"{request.scheme}://{request.get_host()}"
    return HttpResponse(
        f"User-agent: *\nDisallow: /admin/\nDisallow: /buscar/\nSitemap: {base}/sitemap.xml\n",
        content_type="text/plain",
    )


def sitemap(request):
    base = f"{request.scheme}://{request.get_host()}"
    urls = [("/", None), ("/noticias/", None)]
    urls += [(p.get_absolute_url(), p.actualizado.date()) for p in Pagina.objects.filter(publicada=True)]
    urls += [(n.get_absolute_url(), n.fecha) for n in Noticia.objects.filter(publicada=True)]
    cuerpo = "".join(
        f"<url><loc>{escape(base + u)}</loc>{f'<lastmod>{f.isoformat()}</lastmod>' if f else ''}</url>"
        for u, f in urls
    )
    return HttpResponse(
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{cuerpo}</urlset>',
        content_type="application/xml",
    )


def no_encontrado(request, exception=None):
    return render(request, "portal/404.html", status=404)
