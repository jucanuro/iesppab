"""Contenido administrable del sitio web institucional (dominio principal).

Todo lo que se ve en el portal sale de estos modelos y se edita desde /admin/.
Los archivos se guardan bajo media/portal/, que es la única parte de media
que se publica (las tesis de originalidad siguen siendo privadas).
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import NoReverseMatch, reverse as _reverse
from django.utils import timezone
from django.utils.text import slugify

IMAGENES = FileExtensionValidator(["jpg", "jpeg", "png", "webp"])
_EXTENSION_VIDEO = FileExtensionValidator(["mp4", "webm"])
MAX_VIDEO_MB = 15


def VIDEOS(archivo):
    """Extensión MP4/WebM y peso razonable para la web."""
    _EXTENSION_VIDEO(archivo)
    try:
        peso = archivo.size
    except (OSError, ValueError):  # el archivo ya guardado no está en disco
        return
    if peso > MAX_VIDEO_MB * 1024 * 1024:
        raise ValidationError(f"El video no debe superar los {MAX_VIDEO_MB} MB.")
PDF = FileExtensionValidator(["pdf"])

ICONOS = [
    ("birrete", "Birrete"),
    ("libro", "Libro"),
    ("bloques", "Bloques infantiles"),
    ("medalla", "Medalla"),
    ("lupa", "Lupa"),
    ("archivo", "Archivo"),
    ("revista", "Revista"),
    ("pantalla", "Pantalla"),
    ("persona", "Persona"),
    ("documento", "Documento"),
    ("calendario", "Calendario"),
    ("corazon", "Corazón"),
    ("balanza", "Balanza"),
    ("megafono", "Megáfono"),
    ("ubicacion", "Ubicación"),
    ("maletin", "Maletín"),
    ("arbol", "Árbol"),
    ("estrella", "Estrella"),
]


def reverse(nombre, args=()):
    """Resuelve en el urlconf actual (portal o /sitio/); si no, en el del dominio del portal."""
    try:
        return _reverse(nombre, args=args)
    except NoReverseMatch:
        return _reverse(nombre, args=args, urlconf="apps.portal.urls_publicas")


def _orden():
    return models.PositiveIntegerField("orden", default=0, help_text="Menor número aparece primero.")


CONVENIOS = (
    "UGEL San Miguel, CEM San Miguel, Consultorio Odontológico Hugo Montenegro, IESPP Antenor Orrego, "
    "IE San Miguel, Parroquia Arcángel San Miguel, Microred de Salud San Miguel, PNP San Miguel"
)


class ConfiguracionSitio(models.Model):
    """Datos generales del portal. Solo existe un registro."""

    nombre = models.CharField(max_length=150, default="IESPP Alfonso Barrantes Lingán")
    nombre_corto = models.CharField(max_length=20, default="ABL")
    subtitulo = models.CharField(
        max_length=150, default="Instituto de Educación Superior Pedagógico Público"
    )
    logo = models.ImageField(upload_to="portal/sitio/", blank=True, validators=[IMAGENES])
    direccion = models.CharField(max_length=200, default="Jr. Miguel Grau # 791, San Miguel, Cajamarca")
    telefono = models.CharField(max_length=40, default="076-265702")
    horario = models.CharField(max_length=120, default="Lunes a viernes · 8:00 a.m. – 6:00 p.m.")
    correo_direccion = models.EmailField(
        default="direcciongeneral@iesp-alfonsobarranteslingan.edu.pe", blank=True
    )
    correo_secretaria = models.EmailField(
        default="secretariageneral@iesp-alfonsobarranteslingan.edu.pe", blank=True
    )
    facebook = models.URLField(blank=True)
    youtube = models.URLField(blank=True)
    tiktok = models.URLField(blank=True)
    whatsapp = models.CharField(
        max_length=20, blank=True, help_text="Solo dígitos con código de país, p. ej. 51987654321."
    )
    mapa_consulta = models.CharField(
        "consulta para el mapa",
        max_length=200,
        default="Jr. Miguel Grau 791, San Miguel, Cajamarca, Peru",
    )
    miembro_de = models.CharField(
        "convenios con", max_length=400, default=CONVENIOS, help_text="Separados por comas."
    )
    # Mensaje de la dirección (modal con video en la portada y en Nosotros).
    mensaje_titulo = models.CharField(max_length=120, default="Mensaje de la directora")
    mensaje_autor = models.CharField(max_length=150, blank=True)
    mensaje_cargo = models.CharField(max_length=120, default="Directora General")
    mensaje_texto = models.TextField(blank=True)
    mensaje_foto = models.ImageField(upload_to="portal/sitio/", blank=True, validators=[IMAGENES])
    mensaje_video = models.FileField(upload_to="portal/videos/", blank=True, validators=[VIDEOS])
    mensaje_video_url = models.URLField(
        "video del mensaje (YouTube)", blank=True, help_text="Se usa si no se sube un archivo."
    )
    imagen_compartir = models.ImageField(
        "imagen al compartir en redes", upload_to="portal/sitio/", blank=True, validators=[IMAGENES]
    )
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "configuración del sitio"
        verbose_name_plural = "configuración del sitio"

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def actual(cls) -> "ConfiguracionSitio":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def miembros(self):
        return [m.strip() for m in self.miembro_de.split(",") if m.strip()]

    @property
    def youtube_embed(self) -> str:
        return youtube_embed(self.mensaje_video_url)


def youtube_embed(url: str) -> str:
    """Convierte un enlace de YouTube (watch, youtu.be, shorts) en URL embebible."""
    if not url:
        return ""
    import re

    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", url)
    return f"https://www.youtube-nocookie.com/embed/{m.group(1)}?autoplay=1&rel=0" if m else ""


class Pagina(models.Model):
    PLANTILLAS = [
        ("normal", "Contenido con documentos"),
        ("directorio", "Directorio (autoridades y docentes)"),
        ("historia", "Historia (línea de tiempo)"),
        ("organigrama", "Organigrama"),
        ("contacto", "Formulario de contacto"),
        ("mesa_partes", "Mesa de partes virtual"),
    ]

    titulo = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    seccion = models.CharField(
        max_length=80, blank=True, help_text="Texto de la miga de pan, p. ej. «Nosotros»."
    )
    resumen = models.CharField(max_length=300, blank=True)
    contenido = models.TextField(blank=True, help_text="Admite HTML básico (párrafos, listas, enlaces).")
    portada = models.ImageField(upload_to="portal/paginas/", blank=True, validators=[IMAGENES])
    icono = models.CharField(max_length=20, choices=ICONOS, default="documento")
    plantilla = models.CharField(max_length=20, choices=PLANTILLAS, default="normal")
    publicada = models.BooleanField(default=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["titulo"]
        verbose_name = "página"
        verbose_name_plural = "páginas"

    def __str__(self):
        return self.titulo

    def get_absolute_url(self):
        return reverse("portal:pagina", args=[self.slug])

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.titulo)[:160]
        super().save(*args, **kwargs)


class MenuItem(models.Model):
    """Menú principal de tres niveles: pestaña › columna (opcional) › enlace.

    Una pestaña con columnas se dibuja como mega menú; si sus hijos son
    enlaces directos, como lista desplegable.
    """

    UBICACIONES = [("principal", "Menú principal"), ("superior", "Barra superior")]

    titulo = models.CharField(max_length=80)
    padre = models.ForeignKey(
        "self", null=True, blank=True, related_name="hijos", on_delete=models.CASCADE
    )
    ubicacion = models.CharField(max_length=10, choices=UBICACIONES, default="principal")
    pagina = models.ForeignKey(Pagina, null=True, blank=True, on_delete=models.SET_NULL)
    url = models.CharField(
        "URL", max_length=300, blank=True,
        help_text="Enlace externo o ruta (/noticias/). Se usa si no hay página.",
    )
    es_columna = models.BooleanField(
        default=False, help_text="Título de columna dentro de un mega menú (no es enlace)."
    )
    nueva_pestana = models.BooleanField("abrir en pestaña nueva", default=False)
    orden = _orden()
    visible = models.BooleanField(default=True)
    icono = models.CharField("ícono", max_length=20, choices=ICONOS, blank=True)
    # Solo para las pestañas principales: tarjeta con foto dentro del menú.
    descripcion = models.CharField("descripción", max_length=160, blank=True)
    imagen = models.ImageField(upload_to="portal/menu/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField("imagen externa", blank=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "elemento de menú"
        verbose_name_plural = "menú"

    def __str__(self):
        return f"{self.padre} › {self.titulo}" if self.padre_id else self.titulo

    def clean(self):
        nivel, p = 0, self.padre
        while p is not None:
            nivel += 1
            if p.pk == self.pk:
                raise ValidationError("Un elemento no puede ser su propio padre.")
            p = p.padre
        if nivel > 2:
            raise ValidationError("El menú admite como máximo tres niveles.")

    @property
    def enlace(self) -> str:
        if self.pagina_id:
            return self.pagina.get_absolute_url()
        return self.url or "#"

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url

    @property
    def icono_visible(self) -> str:
        if self.icono:
            return self.icono
        return self.pagina.icono if self.pagina_id else "flecha"

    @property
    def externo(self) -> bool:
        return self.enlace.startswith("http")


class Documento(models.Model):
    CATEGORIAS = [
        ("gestion", "Documento de gestión"),
        ("normativa", "Normativa"),
        ("transparencia", "Transparencia"),
        ("academico", "Académico"),
        ("formato", "Formato / solicitud"),
        ("convocatoria", "Convocatoria"),
        ("otro", "Otro"),
    ]

    titulo = models.CharField(max_length=200)
    descripcion = models.CharField(max_length=300, blank=True)
    archivo = models.FileField(upload_to="portal/documentos/%Y/", validators=[PDF], blank=True)
    enlace = models.URLField(blank=True, help_text="Alternativa al archivo (Drive, etc.).")
    categoria = models.CharField(max_length=20, choices=CATEGORIAS, default="gestion")
    pagina = models.ForeignKey(
        Pagina, null=True, blank=True, related_name="documentos", on_delete=models.SET_NULL,
        help_text="Página donde se lista.",
    )
    fecha = models.DateField(default=timezone.localdate)
    orden = _orden()
    publicado = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "-fecha"]
        verbose_name = "documento (PDF)"
        verbose_name_plural = "documentos (PDF)"

    def __str__(self):
        return self.titulo

    @property
    def url(self) -> str:
        return self.archivo.url if self.archivo else self.enlace

    @property
    def peso(self) -> str:
        try:
            n = self.archivo.size
        except (ValueError, OSError):
            return ""
        return f"{n / 1048576:.1f} MB" if n > 1048576 else f"{max(1, n // 1024)} KB"


class Diapositiva(models.Model):
    """Portada animada: imagen o video de fondo."""

    etiqueta = models.CharField(max_length=60, blank=True)
    titulo = models.CharField(max_length=120)
    texto = models.CharField(max_length=250, blank=True)
    imagen = models.ImageField(upload_to="portal/portada/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField(blank=True, help_text="Imagen externa si no se sube archivo.")
    video = models.FileField(
        upload_to="portal/portada/", blank=True, validators=[VIDEOS],
        help_text="MP4/WebM corto y liviano (menos de 8 MB), sin audio.",
    )
    video_url = models.URLField("video externo (MP4)", blank=True, help_text="Alternativa al archivo.")
    boton_texto = models.CharField(max_length=40, blank=True)
    boton_url = models.CharField(max_length=300, blank=True)
    boton2_texto = models.CharField(max_length=40, blank=True)
    boton2_url = models.CharField(max_length=300, blank=True)
    orden = _orden()
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "diapositiva de portada"
        verbose_name_plural = "portada (diapositivas)"

    def __str__(self):
        return self.titulo

    @property
    def fondo(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url

    @property
    def video_src(self) -> str:
        return self.video.url if self.video else self.video_url


class CategoriaNoticia(models.Model):
    nombre = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=70, unique=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "categoría de noticia"
        verbose_name_plural = "categorías de noticias"

    def __str__(self):
        return self.nombre


class Noticia(models.Model):
    titulo = models.CharField(max_length=200)
    slug = models.SlugField(max_length=210, unique=True)
    categoria = models.ForeignKey(CategoriaNoticia, null=True, blank=True, on_delete=models.SET_NULL)
    fecha = models.DateField(default=timezone.localdate)
    resumen = models.CharField(max_length=300)
    contenido = models.TextField(blank=True, help_text="Admite HTML básico.")
    imagen = models.ImageField(upload_to="portal/noticias/%Y/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField(blank=True)
    es_evento = models.BooleanField(default=False)
    lugar = models.CharField(max_length=120, blank=True)
    destacada = models.BooleanField(default=False)
    publicada = models.BooleanField(default=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "noticia o evento"
        verbose_name_plural = "noticias y eventos"

    def __str__(self):
        return self.titulo

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.titulo)[:190] or "noticia"
            slug, n = base, 2
            while Noticia.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("portal:noticia", args=[self.slug])

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url


class FotoGaleria(models.Model):
    titulo = models.CharField(max_length=120)
    descripcion = models.CharField(max_length=250, blank=True)
    imagen = models.ImageField(upload_to="portal/galeria/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField(blank=True)
    grande = models.BooleanField(default=False, help_text="Ocupa doble espacio en el mosaico.")
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "foto de galería"
        verbose_name_plural = "galería de instalaciones"

    def __str__(self):
        return self.titulo

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url


class GrupoDirectorio(models.Model):
    """Cada bloque del directorio: Autoridades, Plana docente, Administrativos, etc."""

    nombre = models.CharField(max_length=80, unique=True)
    slug = models.SlugField("identificador", max_length=90, unique=True)
    descripcion = models.CharField("descripción", max_length=200, blank=True)
    destacado = models.BooleanField(
        default=False, help_text="La primera persona del grupo se muestra en grande (p. ej. Dirección)."
    )
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "nombre"]
        verbose_name = "grupo del directorio"
        verbose_name_plural = "directorio: grupos"

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.nombre)[:90]
        super().save(*args, **kwargs)


class Persona(models.Model):
    nombre = models.CharField("nombre completo", max_length=150, help_text="Con grado: «Mg. Ana Rojas Díaz».")
    cargo = models.CharField("cargo o especialidad", max_length=150)
    grupo = models.ForeignKey(
        GrupoDirectorio, null=True, on_delete=models.PROTECT, related_name="personas"
    )
    foto = models.ImageField(
        upload_to="portal/directorio/", blank=True, validators=[IMAGENES],
        help_text="Vertical, de preferencia 600 × 750 px. Sin foto se muestra un avatar.",
    )
    resena = models.TextField("reseña", blank=True, max_length=900, help_text="Trayectoria breve (opcional).")
    correo = models.EmailField("correo institucional", blank=True)
    hoja_vida = models.URLField("hoja de vida (CTI Vitae, LinkedIn…)", blank=True)
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["grupo__orden", "orden", "nombre"]
        verbose_name = "persona del directorio"
        verbose_name_plural = "directorio: personas"

    def __str__(self):
        return self.nombre

    @property
    def iniciales(self) -> str:
        titulos = {"dr.", "dra.", "mg.", "lic.", "abog.", "prof.", "ing."}
        partes = [p for p in self.nombre.split() if p.lower() not in titulos]
        return "".join(p[0] for p in partes[:2]).upper()

    @property
    def tono(self) -> str:
        """Color estable del avatar según el nombre."""
        return "abcde"[sum(map(ord, self.nombre)) % 5]


class Cifra(models.Model):
    valor = models.PositiveIntegerField()
    prefijo = models.CharField(max_length=5, blank=True)
    sufijo = models.CharField(max_length=10, blank=True, help_text="Ej.: %, +, er")
    etiqueta = models.CharField(max_length=80)
    orden = _orden()

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "cifra"
        verbose_name_plural = "cifras de la portada"

    def __str__(self):
        return f"{self.prefijo}{self.valor}{self.sufijo} {self.etiqueta}"


class Acceso(models.Model):
    """Tarjetas con foto que van justo debajo de la portada."""

    titulo = models.CharField(max_length=60)
    subtitulo = models.CharField(max_length=60, blank=True)
    url = models.CharField("URL", max_length=300, help_text="Ruta (/p/admision-2027-i/) o enlace completo.")
    icono = models.CharField("ícono", max_length=20, choices=ICONOS, default="flecha")
    imagen = models.ImageField(upload_to="portal/accesos/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField("imagen externa", blank=True)
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "acceso de portada"
        verbose_name_plural = "portada: accesos bajo el video"

    def __str__(self):
        return self.titulo

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url


class Medios(ConfiguracionSitio):
    """Solo existe para mostrar «Imágenes y videos» en el menú del admin."""

    class Meta:
        proxy = True
        verbose_name = "imágenes y videos"
        verbose_name_plural = "★ Imágenes y videos del sitio"


class Beneficio(models.Model):
    """Tarjetas de «¿Por qué estudiar con nosotros?»."""

    titulo = models.CharField(max_length=80)
    texto = models.CharField(max_length=250)
    icono = models.CharField(max_length=20, choices=ICONOS, default="estrella")
    dato = models.CharField(max_length=30, blank=True, help_text="Dato breve destacado, p. ej. «Desde el I ciclo».")
    imagen = models.ImageField(upload_to="portal/beneficios/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField(blank=True)
    orden = _orden()

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "beneficio"
        verbose_name_plural = "¿por qué elegirnos?"

    def __str__(self):
        return self.titulo


class Etapa(models.Model):
    """Recorrido del estudiante que cambia al hacer scroll en la portada."""

    titulo = models.CharField(max_length=80)
    texto = models.CharField(max_length=300)
    icono = models.CharField(max_length=20, choices=ICONOS, default="estrella")
    imagen = models.ImageField(upload_to="portal/etapas/", blank=True, validators=[IMAGENES])
    imagen_url = models.URLField(blank=True)
    orden = _orden()

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "etapa del recorrido"
        verbose_name_plural = "recorrido del estudiante"

    def __str__(self):
        return self.titulo

    @property
    def foto(self) -> str:
        return self.imagen.url if self.imagen else self.imagen_url


class Plataforma(models.Model):
    titulo = models.CharField(max_length=60)
    descripcion = models.CharField(max_length=150, blank=True)
    url = models.CharField("URL", max_length=300)
    icono = models.CharField(max_length=20, choices=ICONOS, default="pantalla")
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "plataforma"
        verbose_name_plural = "plataformas institucionales"

    def __str__(self):
        return self.titulo


class EnlaceInteres(models.Model):
    titulo = models.CharField(max_length=60)
    descripcion = models.CharField("descripción", max_length=80, blank=True)
    url = models.URLField("URL")
    logo = models.ImageField(
        upload_to="portal/enlaces/", blank=True, validators=[IMAGENES],
        help_text="Logo oficial (PNG con fondo transparente). Si falta se muestra el ícono.",
    )
    icono = models.CharField("ícono", max_length=20, choices=ICONOS, default="pantalla")
    orden = _orden()
    visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "enlace de interés"
        verbose_name_plural = "enlaces de interés"

    def __str__(self):
        return self.titulo


class Hito(models.Model):
    """Línea de tiempo de la página Historia."""

    anio = models.CharField("año", max_length=20)
    titulo = models.CharField(max_length=120)
    texto = models.CharField(max_length=300, blank=True)
    orden = _orden()

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "hito histórico"
        verbose_name_plural = "historia (hitos)"

    def __str__(self):
        return f"{self.anio} · {self.titulo}"


class MensajeContacto(models.Model):
    TIPOS = [("contacto", "Contacto"), ("tramite", "Mesa de partes")]

    tipo = models.CharField(max_length=10, choices=TIPOS, default="contacto")
    nombre = models.CharField(max_length=150)
    dni = models.CharField("DNI", max_length=12, blank=True)
    correo = models.EmailField()
    telefono = models.CharField(max_length=30, blank=True)
    asunto = models.CharField(max_length=150)
    mensaje = models.TextField(max_length=3000)
    adjunto = models.FileField(upload_to="portal_privado/tramites/%Y/%m/", blank=True, validators=[PDF])
    creado = models.DateTimeField(auto_now_add=True)
    atendido = models.BooleanField(default=False)

    class Meta:
        ordering = ["-creado"]
        verbose_name = "mensaje recibido"
        verbose_name_plural = "mensajes y trámites recibidos"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.nombre} · {self.asunto}"
