from __future__ import annotations

from django.urls import path

from apps.redaccion.views import WritingAssistantView

app_name = "redaccion"

urlpatterns = [
    path("documentos/<uuid:pk>/redaccion/", WritingAssistantView.as_view(), name="asistente"),
]
