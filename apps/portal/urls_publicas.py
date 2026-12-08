"""URLconf del dominio principal (portal). No incluye nada de originalidad."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.accounts.admin_forms import InstitutionalAdminAuthenticationForm

# Mismo encabezado y mismo acceso (usuario o correo) que el admin de originalidad.
admin.site.site_header = 'IESPP "Alfonso Barrantes Lingán" · Administración'
admin.site.site_title = "Administración IESPP ABL"
admin.site.index_title = "Panel de administración"
admin.site.login_form = InstitutionalAdminAuthenticationForm

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.portal.urls", namespace="portal")),
]

if settings.DEBUG:
    # Solo media/portal/: el resto de media (tesis) es privado.
    urlpatterns += static(
        f"{settings.MEDIA_URL}portal/", document_root=settings.MEDIA_ROOT / "portal"
    )

handler404 = "apps.portal.views.no_encontrado"
# Las plantillas 403 de originalidad enlazan rutas que no existen en este dominio.
handler403 = "apps.portal.views.sin_permiso"
