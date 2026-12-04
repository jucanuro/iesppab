"""Lógica del portal: armado del menú, búsqueda y registro de mensajes."""
from __future__ import annotations

import re

from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db.models import Q

from .exceptions import MensajeInvalidoError
from .models import Documento, MenuItem, MensajeContacto, Noticia, Pagina

MAX_ADJUNTO = 10 * 1024 * 1024


def arbol_menu(ubicacion: str = "principal") -> list[dict]:
    """Devuelve el menú como lista de pestañas con hijos (y columnas si es mega)."""
    items = list(
        MenuItem.objects.filter(visible=True, ubicacion=ubicacion).select_related("pagina")
    )
    hijos: dict[int | None, list[MenuItem]] = {}
    for it in items:
        hijos.setdefault(it.padre_id, []).append(it)

    def nodo(it: MenuItem) -> dict:
        sub = [nodo(h) for h in hijos.get(it.id, [])]
        return {
            "item": it,
            "hijos": sub,
            "mega": any(h["item"].es_columna for h in sub),
        }

    return [nodo(it) for it in hijos.get(None, [])]


def hermanos_de(pagina: Pagina) -> tuple[MenuItem | None, list[dict]]:
    """Pestaña del menú que contiene la página y su árbol, para el menú lateral."""
    item = (
        MenuItem.objects.filter(pagina=pagina, visible=True).select_related("padre__padre").first()
    )
    if item is None:
        return None, []
    raiz = item
    while raiz.padre_id:
        raiz = raiz.padre
    for n in arbol_menu(raiz.ubicacion):
        if n["item"].id == raiz.id:
            return raiz, n["hijos"]
    return raiz, []


def buscar(q: str, limite: int = 20) -> list[dict]:
    q = (q or "").strip()
    if len(q) < 2:
        return []
    res = []
    for p in Pagina.objects.filter(publicada=True).filter(
        Q(titulo__icontains=q) | Q(resumen__icontains=q) | Q(contenido__icontains=q)
    )[:limite]:
        res.append({"titulo": p.titulo, "tipo": p.seccion or "Página", "url": p.get_absolute_url(), "texto": p.resumen})
    for n in Noticia.objects.filter(publicada=True).filter(
        Q(titulo__icontains=q) | Q(resumen__icontains=q)
    )[:limite]:
        res.append({"titulo": n.titulo, "tipo": "Noticia", "url": n.get_absolute_url(), "texto": n.resumen})
    for d in Documento.objects.filter(publicado=True).filter(
        Q(titulo__icontains=q) | Q(descripcion__icontains=q)
    )[:limite]:
        res.append({"titulo": d.titulo, "tipo": "Documento PDF", "url": d.url, "texto": d.descripcion})
    return res[:limite]


def registrar_mensaje(datos, archivo=None, tipo: str = "contacto") -> MensajeContacto:
    """Valida y guarda un mensaje de contacto o un trámite de mesa de partes."""
    limpio = {k: (datos.get(k) or "").strip() for k in ("nombre", "dni", "correo", "telefono", "asunto", "mensaje")}
    if datos.get("sitio_web"):  # campo trampa para bots
        raise MensajeInvalidoError("No se pudo enviar el mensaje.")
    faltan = [k for k in ("nombre", "correo", "asunto", "mensaje") if not limpio[k]]
    if faltan:
        raise MensajeInvalidoError("Completa nombre, correo, asunto y mensaje.")
    try:
        validate_email(limpio["correo"])
    except ValidationError:
        raise MensajeInvalidoError("El correo electrónico no es válido.")
    if tipo == "tramite" and not re.fullmatch(r"\d{8}", limpio["dni"]):
        raise MensajeInvalidoError("El DNI debe tener 8 dígitos.")
    if len(limpio["mensaje"]) > 3000:
        raise MensajeInvalidoError("El mensaje no debe superar los 3000 caracteres.")
    if archivo is not None:
        if not archivo.name.lower().endswith(".pdf"):
            raise MensajeInvalidoError("El adjunto debe ser un archivo PDF.")
        if archivo.size > MAX_ADJUNTO:
            raise MensajeInvalidoError("El adjunto no debe superar los 10 MB.")
        if archivo.read(5) != b"%PDF-":
            raise MensajeInvalidoError("El adjunto no es un PDF válido.")
        archivo.seek(0)
    return MensajeContacto.objects.create(
        tipo=tipo,
        nombre=limpio["nombre"][:150],
        dni=limpio["dni"][:12],
        correo=limpio["correo"],
        telefono=limpio["telefono"][:30],
        asunto=limpio["asunto"][:150],
        mensaje=limpio["mensaje"],
        adjunto=archivo or "",
    )
