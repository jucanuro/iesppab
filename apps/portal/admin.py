from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from . import medios
from .exceptions import MedioInvalidoError
from .models import (
    Acceso, Medios,
    Beneficio, CategoriaNoticia, Cifra, ConfiguracionSitio, Diapositiva, Documento, EnlaceInteres, Etapa,
    FotoGaleria, GrupoDirectorio, Hito, MensajeContacto, MenuItem, Noticia, Pagina, Persona, Plataforma,
)


def miniatura(url):
    return format_html('<img src="{}" style="height:44px;border-radius:6px">', url) if url else "—"


@admin.register(Medios)
class MediosAdmin(admin.ModelAdmin):
    """Una sola pantalla para subir o cambiar las fotos y videos de todo el sitio."""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("portal.change_configuracionsitio")

    has_change_permission = has_view_permission

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            try:
                messages.success(request, self._accion(request))
            except MedioInvalidoError as exc:
                messages.error(request, str(exc))
            seccion = request.POST.get("seccion", "galeria")
            ancla = seccion if seccion.isalpha() else ""
            return HttpResponseRedirect(f"{request.path}#{ancla}")
        return TemplateResponse(request, "admin/portal/medios.html", {
            **self.admin_site.each_context(request),
            "title": "Imágenes y videos del sitio",
            "secciones": medios.secciones(),
            "puede_editar": True,
        })

    def _accion(self, request) -> str:
        accion = request.POST.get("accion", "")
        archivo = request.FILES.get("archivo")
        if accion == "subir":
            return f"Archivo actualizado en «{medios.guardar(request.POST.get('clave'), archivo)}»."
        if accion == "quitar":
            return f"Archivo quitado de «{medios.quitar(request.POST.get('clave'))}»."
        if accion == "nueva":
            return f"Foto «{medios.agregar_foto_galeria(request.POST.get('titulo'), archivo)}» agregada."
        if accion in ("mostrar", "ocultar"):
            medios.mostrar_en_galeria(request.POST.get("pk"), accion == "mostrar")
            return "Galería actualizada."
        raise MedioInvalidoError("Acción no reconocida.")


@admin.register(ConfiguracionSitio)
class ConfiguracionSitioAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Identidad", {"fields": ("nombre", "nombre_corto", "subtitulo", "logo", "imagen_compartir")}),
        ("Contacto", {"fields": ("direccion", "telefono", "horario", "correo_direccion",
                                 "correo_secretaria", "mapa_consulta", "miembro_de")}),
        ("Redes sociales", {"fields": ("facebook", "youtube", "tiktok", "whatsapp")}),
        ("Mensaje de la dirección", {"fields": ("mensaje_titulo", "mensaje_autor", "mensaje_cargo",
                                                "mensaje_texto", "mensaje_foto", "mensaje_video",
                                                "mensaje_video_url")}),
    )

    def has_add_permission(self, request):
        return not ConfiguracionSitio.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class SubmenuInline(admin.TabularInline):
    model = MenuItem
    fk_name = "padre"
    extra = 0
    fields = ("titulo", "es_columna", "icono", "pagina", "url", "nueva_pestana", "orden", "visible")
    autocomplete_fields = ("pagina",)
    verbose_name = "subelemento"
    verbose_name_plural = "subelementos (columnas o enlaces)"


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ("__str__", "ubicacion", "es_columna", "destino", "orden", "visible")
    list_editable = ("orden", "visible")
    list_filter = ("ubicacion", "visible", ("padre", admin.EmptyFieldListFilter))
    search_fields = ("titulo",)
    autocomplete_fields = ("pagina", "padre")
    inlines = [SubmenuInline]

    @admin.display(description="destino")
    def destino(self, obj):
        return "(columna)" if obj.es_columna else obj.enlace


class DocumentoInline(admin.TabularInline):
    model = Documento
    extra = 0
    fields = ("titulo", "archivo", "enlace", "categoria", "fecha", "orden", "publicado")


@admin.register(Pagina)
class PaginaAdmin(admin.ModelAdmin):
    list_display = ("titulo", "seccion", "plantilla", "publicada", "actualizado")
    list_filter = ("plantilla", "publicada", "seccion")
    search_fields = ("titulo", "resumen", "contenido")
    prepopulated_fields = {"slug": ("titulo",)}
    inlines = [DocumentoInline]


@admin.register(Documento)
class DocumentoAdmin(admin.ModelAdmin):
    list_display = ("titulo", "categoria", "pagina", "fecha", "publicado")
    list_filter = ("categoria", "publicado")
    search_fields = ("titulo", "descripcion")
    autocomplete_fields = ("pagina",)
    date_hierarchy = "fecha"


@admin.register(Diapositiva)
class DiapositivaAdmin(admin.ModelAdmin):
    list_display = ("vista", "titulo", "etiqueta", "orden", "activa")
    list_editable = ("orden", "activa")

    @admin.display(description="fondo")
    def vista(self, obj):
        return miniatura(obj.fondo)


@admin.register(CategoriaNoticia)
class CategoriaNoticiaAdmin(admin.ModelAdmin):
    prepopulated_fields = {"slug": ("nombre",)}


@admin.register(Noticia)
class NoticiaAdmin(admin.ModelAdmin):
    list_display = ("vista", "titulo", "categoria", "fecha", "es_evento", "destacada", "publicada")
    list_filter = ("categoria", "es_evento", "publicada")
    list_editable = ("destacada", "publicada")
    search_fields = ("titulo", "resumen")
    prepopulated_fields = {"slug": ("titulo",)}
    date_hierarchy = "fecha"

    @admin.display(description="foto")
    def vista(self, obj):
        return miniatura(obj.foto)


@admin.register(FotoGaleria)
class FotoGaleriaAdmin(admin.ModelAdmin):
    list_display = ("vista", "titulo", "grande", "orden", "visible")
    list_editable = ("grande", "orden", "visible")

    @admin.display(description="foto")
    def vista(self, obj):
        return miniatura(obj.foto)


@admin.register(GrupoDirectorio)
class GrupoDirectorioAdmin(admin.ModelAdmin):
    list_display = ("nombre", "cuantas", "destacado", "orden", "visible")
    list_editable = ("destacado", "orden", "visible")
    prepopulated_fields = {"slug": ("nombre",)}

    @admin.display(description="personas")
    def cuantas(self, obj):
        return obj.personas.count()


@admin.register(Persona)
class PersonaAdmin(admin.ModelAdmin):
    list_display = ("vista", "nombre", "cargo", "grupo", "orden", "visible")
    list_display_links = ("vista", "nombre")
    list_filter = ("grupo", "visible")
    list_editable = ("grupo", "orden", "visible")
    list_select_related = ("grupo",)
    search_fields = ("nombre", "cargo")
    fieldsets = (
        (None, {"fields": ("nombre", "cargo", "grupo", "foto")}),
        ("Ficha (opcional)", {"fields": ("resena", "correo", "hoja_vida")}),
        ("Publicación", {"fields": ("orden", "visible")}),
    )

    @admin.display(description="foto")
    def vista(self, obj):
        if obj.foto:
            return miniatura(obj.foto.url)
        return format_html(
            '<span style="display:inline-grid;place-items:center;width:44px;height:44px;border-radius:50%;'
            'background:#1f66f2;color:#fff;font-weight:700">{}</span>', obj.iniciales,
        )


for modelo, campos in (
    (Acceso, ("titulo", "url", "orden", "visible")),
    (Cifra, ("__str__", "orden")),
    (Beneficio, ("titulo", "icono", "orden")),
    (Etapa, ("titulo", "icono", "orden")),
    (Plataforma, ("titulo", "url", "orden", "visible")),
    (Hito, ("anio", "titulo", "orden")),
    (EnlaceInteres, ("titulo", "url", "orden", "visible")),
):
    admin.site.register(modelo, type(f"{modelo.__name__}Admin", (admin.ModelAdmin,), {
        "list_display": campos,
        "list_editable": ("orden",),
        "list_display_links": (campos[0],) if campos[0] != "__str__" else None,
    }))


@admin.register(MensajeContacto)
class MensajeContactoAdmin(admin.ModelAdmin):
    list_display = ("creado", "tipo", "nombre", "correo", "asunto", "atendido")
    list_filter = ("tipo", "atendido")
    list_editable = ("atendido",)
    search_fields = ("nombre", "correo", "asunto", "dni")
    fields = ("tipo", "nombre", "dni", "correo", "telefono", "asunto", "mensaje", "descargar", "creado", "atendido")
    readonly_fields = fields[:-1]

    def has_add_permission(self, request):
        return False

    # El adjunto es privado (media/ no se sirve): se descarga solo desde aquí.
    def get_urls(self):
        propia = path("<int:pk>/adjunto/", self.admin_site.admin_view(self.ver_adjunto),
                      name="portal_mensajecontacto_adjunto")
        return [propia, *super().get_urls()]

    def ver_adjunto(self, request, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        msg = MensajeContacto.objects.filter(pk=pk).first()
        if msg is None or not msg.adjunto:
            raise Http404("Sin adjunto.")
        return FileResponse(msg.adjunto.open("rb"), as_attachment=True, filename=f"tramite-{pk}.pdf")

    @admin.display(description="adjunto")
    def descargar(self, obj):
        if not obj.adjunto:
            return "—"
        url = reverse("admin:portal_mensajecontacto_adjunto", args=[obj.pk])
        return format_html('<a href="{}">Descargar PDF</a>', url)
