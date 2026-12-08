"""Imágenes y videos del sitio en un solo lugar (pantalla «Imágenes y videos» del admin).

Cada «espacio» es un campo de archivo de un registro del portal, identificado como
``modelo:pk:campo``. Solo se aceptan los modelos y campos declarados en SECCIONES.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db.models import FileField, ImageField

from . import models as m
from .exceptions import MedioInvalidoError

# (identificador, título, ayuda, modelo, filtro, campos, atributo de respaldo externo)
SECCIONES = [
    ("portada", "1. Video y foto de portada", "Video MP4 de 10 a 20 s, sin audio, menos de 15 MB. La foto se ve mientras carga.",
     m.Diapositiva, {}, [("video", "Video"), ("imagen", "Foto de respaldo · 1600 × 900")], {"imagen": "imagen_url"}),
    ("accesos", "2. Accesos bajo el video", "Fotos horizontales, 800 × 500.", m.Acceso, {},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("beneficios", "3. ¿Por qué estudiar con nosotros?", "Fotos 1200 × 900.", m.Beneficio, {},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("etapas", "4. De postulante a docente", "Fotos 1200 × 960.", m.Etapa, {},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("galeria", "5. Galería de instalaciones", "Fotos 1600 × 1000. Puedes agregar y quitar.", m.FotoGaleria, {},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("menus", "6. Fotos de los menús desplegables", "Fotos verticales, 600 × 800.", m.MenuItem,
     {"ubicacion": "principal", "padre__isnull": True, "hijos__isnull": False},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("cabeceras", "7. Imagen de cabecera de cada página", "Fotos anchas, 1920 × 600. Sin foto se usa el fondo azul.",
     m.Pagina, {"publicada": True}, [("portada", "Cabecera")], {}),
    ("noticias", "8. Noticias y eventos", "Fotos 1200 × 750.", m.Noticia, {},
     [("imagen", "Foto")], {"imagen": "imagen_url"}),
    ("directorio", "9. Directorio", "Fotos verticales, 600 × 750. Sin foto sale un avatar.", m.Persona, {},
     [("foto", "Foto")], {}),
    ("enlaces", "10. Logos de enlaces de interés", "PNG con fondo transparente. Sin logo sale un ícono.",
     m.EnlaceInteres, {}, [("logo", "Logo")], {}),
    ("institucion", "11. Institución y mensaje de la directora",
     "Insignia en PNG; imagen para redes 1200 × 630; video MP4 de menos de 15 MB.", m.ConfiguracionSitio, {},
     [("logo", "Insignia"), ("imagen_compartir", "Imagen al compartir en redes"),
      ("mensaje_foto", "Foto de la directora"), ("mensaje_video", "Video del mensaje")], {}),
]


def _definicion(clave_modelo: str, campo: str):
    for _, _, _, modelo, filtro, campos, _ in SECCIONES:
        if modelo._meta.model_name == clave_modelo and campo in dict(campos):
            return modelo, filtro
    raise MedioInvalidoError("Ese espacio no existe.")


def resolver(clave: str):
    """Devuelve (registro, nombre de campo) para una clave ``modelo:pk:campo``."""
    try:
        nombre_modelo, pk, campo = clave.split(":")
        pk = int(pk)
    except (AttributeError, ValueError):
        raise MedioInvalidoError("Ese espacio no existe.")
    modelo, filtro = _definicion(nombre_modelo, campo)
    registro = modelo.objects.filter(pk=pk).filter(**filtro).distinct().first()
    if registro is None:
        raise MedioInvalidoError("El elemento ya no existe.")
    return registro, campo


def _validar(registro, campo: str, archivo):
    definicion: FileField = registro._meta.get_field(campo)
    try:
        # El formfield comprueba que una imagen lo sea de verdad; run_validators, extensión y peso.
        definicion.formfield(required=True).clean(archivo)
        definicion.run_validators(archivo)
    except ValidationError as exc:
        raise MedioInvalidoError(" ".join(exc.messages))
    archivo.seek(0)


def guardar(clave: str, archivo):
    registro, campo = resolver(clave)
    if archivo is None:
        raise MedioInvalidoError("Elige un archivo antes de subir.")
    _validar(registro, campo, archivo)
    getattr(registro, campo).save(archivo.name, archivo, save=False)
    registro.save()
    return registro


def quitar(clave: str):
    """Quita el archivo subido; si había una foto de ejemplo externa, vuelve a verse."""
    registro, campo = resolver(clave)
    setattr(registro, campo, "")
    registro.save()
    return registro


def agregar_foto_galeria(titulo: str, archivo):
    titulo = (titulo or "").strip()[:120]
    if not titulo or archivo is None:
        raise MedioInvalidoError("Escribe un título y elige la foto.")
    ultimo = m.FotoGaleria.objects.order_by("-orden").values_list("orden", flat=True).first()
    foto = m.FotoGaleria(titulo=titulo, orden=(ultimo or 0) + 1)
    _validar(foto, "imagen", archivo)
    foto.imagen.save(archivo.name, archivo, save=False)
    foto.save()
    return foto


def mostrar_en_galeria(pk, visible: bool):
    try:
        cambiados = m.FotoGaleria.objects.filter(pk=int(pk)).update(visible=visible)
    except (TypeError, ValueError):
        cambiados = 0
    if not cambiados:
        raise MedioInvalidoError("La foto ya no existe.")


def secciones() -> list[dict]:
    """Datos para pintar la pantalla."""
    salida = []
    for ident, titulo, ayuda, modelo, filtro, campos, respaldos in SECCIONES:
        if modelo is m.ConfiguracionSitio:
            modelo.actual()
        espacios = []
        for registro in modelo.objects.filter(**filtro).distinct():
            for campo, etiqueta in campos:
                archivo = getattr(registro, campo)
                externo = getattr(registro, respaldos.get(campo, ""), "") if campo in respaldos else ""
                definicion = modelo._meta.get_field(campo)
                es_video = not isinstance(definicion, ImageField)
                espacios.append({
                    "clave": f"{modelo._meta.model_name}:{registro.pk}:{campo}",
                    "pk": registro.pk,
                    "nombre": str(registro),
                    "etiqueta": etiqueta,
                    "es_video": es_video,
                    "url": archivo.url if archivo else externo,
                    "propio": bool(archivo),
                    "oculto": ident == "galeria" and not registro.visible,
                    "acepta": "video/mp4,video/webm" if es_video else "image/jpeg,image/png,image/webp",
                })
        salida.append({"id": ident, "titulo": titulo, "ayuda": ayuda, "espacios": espacios,
                       "galeria": ident == "galeria"})
    return salida
