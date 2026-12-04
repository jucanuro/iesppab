"""URLconf del dominio principal (portal). No incluye nada de originalidad."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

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
