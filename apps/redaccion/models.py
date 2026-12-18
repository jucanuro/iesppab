from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.documents.models import PermissionProfile


class AssistantConfig(models.Model):
    """
    Interruptor general del asistente (una sola fila, editable en /admin).
    Las claves de la API nunca se guardan aquí: viven en el .env.
    """

    is_enabled = models.BooleanField(
        default=False,
        verbose_name=_("Asistente activo"),
        help_text=_(
            "Si está apagado nadie puede pedir sugerencias, aunque su rol lo "
            "tenga habilitado."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Actualizado el"))

    class Meta:
        verbose_name = _("Configuración del asistente")
        verbose_name_plural = _("Configuración del asistente")

    def __str__(self) -> str:
        return "Asistente activo" if self.is_enabled else "Asistente apagado"

    @classmethod
    def current(cls) -> "AssistantConfig":
        config, _created = cls.objects.get_or_create(pk=1)
        return config


class AssistantRolePolicy(models.Model):
    """Habilitación y tope mensual de consultas por perfil (como «Permisos por rol»)."""

    profile = models.CharField(
        max_length=20,
        choices=PermissionProfile.choices,
        unique=True,
        verbose_name=_("Perfil"),
    )
    is_enabled = models.BooleanField(default=True, verbose_name=_("Habilitado"))
    monthly_limit = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Consultas por mes"),
        help_text=_("Vacío = sin límite. Cuenta las consultas respondidas en el mes calendario."),
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Actualizado el"))

    class Meta:
        verbose_name = _("Asistente: permiso por rol")
        verbose_name_plural = _("Asistente: permisos por rol")
        ordering = ["profile"]

    def __str__(self) -> str:
        return self.get_profile_display()


class FragmentKind(models.TextChoices):
    SIMILARITY = "SIMILARITY", _("Coincidencia con fuente")
    AI = "AI", _("Posible texto generado por IA")
    DOCUMENT = "DOCUMENT", _("Documento completo")


class AssistantMode(models.TextChoices):
    GUIDANCE = "GUIDANCE", _("Explicar y orientar")
    PARAPHRASE_STANDARD = "PARAPHRASE_STANDARD", _("Parafraseo estándar")
    PARAPHRASE_FLUENT = "PARAPHRASE_FLUENT", _("Parafraseo fluido")
    GRAMMAR = "GRAMMAR", _("Mejorar redacción y gramática")
    SUMMARY = "SUMMARY", _("Resumen del documento")


class UsageStatus(models.TextChoices):
    OK = "OK", _("Respondida")
    ERROR = "ERROR", _("Error del proveedor")


class AssistantUsage(TimeStampedModel):
    """Registro de cada consulta: quién, cuándo, sobre qué fragmento y qué se respondió."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_usages",
        verbose_name=_("Usuario"),
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.CASCADE,
        related_name="assistant_usages",
        verbose_name=_("Documento"),
    )
    batch = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Lote"),
        help_text=_("Las sugerencias pedidas juntas comparten lote y cuentan como una consulta."),
    )
    fragment_kind = models.CharField(
        max_length=20, choices=FragmentKind.choices, verbose_name=_("Tipo de fragmento")
    )
    fragment_ref = models.CharField(max_length=80, verbose_name=_("Referencia del fragmento"))
    fragment_location = models.CharField(
        max_length=300, blank=True, default="", verbose_name=_("Ubicación en el documento")
    )
    fragment_text = models.TextField(verbose_name=_("Fragmento"))
    mode = models.CharField(max_length=30, choices=AssistantMode.choices, verbose_name=_("Modo"))
    source_title = models.CharField(
        max_length=300, blank=True, default="", verbose_name=_("Fuente detectada")
    )
    suggested_citation = models.TextField(blank=True, default="", verbose_name=_("Cita sugerida"))
    response = models.JSONField(default=dict, blank=True, verbose_name=_("Respuesta"))
    status = models.CharField(
        max_length=10, choices=UsageStatus.choices, default=UsageStatus.OK, verbose_name=_("Estado")
    )
    error_message = models.CharField(
        max_length=300, blank=True, default="", verbose_name=_("Error")
    )
    provider = models.CharField(max_length=30, blank=True, default="", verbose_name=_("Proveedor"))
    model_name = models.CharField(max_length=80, blank=True, default="", verbose_name=_("Modelo"))

    class Meta:
        verbose_name = _("Consulta al asistente")
        verbose_name_plural = _("Consultas al asistente")
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "created_at"])]

    def __str__(self) -> str:
        return f"{self.user} · {self.get_mode_display()} · {self.created_at:%d/%m/%Y %H:%M}"
