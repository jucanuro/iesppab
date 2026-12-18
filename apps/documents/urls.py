from __future__ import annotations

from django.urls import path

from apps.documents.views import (
    AuthorizationDecisionView,
    AuthorizationInboxView,
    DocumentNewVersionView,
    DocumentRestoreView,
    DocumentUploadView,
    DocumentVoidView,
    MarkAlumniView,
)

app_name = "documents"

urlpatterns = [
    path("documentos/subir/", DocumentUploadView.as_view(), name="upload"),
    path(
        "documentos/solicitudes/",
        AuthorizationInboxView.as_view(),
        name="authorizations",
    ),
    path(
        "documentos/<uuid:pk>/autorizacion/",
        AuthorizationDecisionView.as_view(),
        name="authorization-decision",
    ),
    path(
        "documentos/<uuid:pk>/anular/",
        DocumentVoidView.as_view(),
        name="void",
    ),
    path(
        "documentos/<uuid:pk>/restaurar/",
        DocumentRestoreView.as_view(),
        name="restore",
    ),
    path(
        "documentos/<uuid:pk>/nueva-version/",
        DocumentNewVersionView.as_view(),
        name="new-version",
    ),
    path(
        "alumnos/<uuid:pk>/egresado/",
        MarkAlumniView.as_view(),
        name="mark-alumni",
    ),
]
