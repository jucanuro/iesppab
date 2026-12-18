from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.documents.validators import (
    ALLOWED_DOCUMENT_EXTENSIONS,
    validate_document_mime_type,
    validate_document_size,
)

if TYPE_CHECKING:
    from apps.accounts.models import User


def document_upload_path(instance: "Document", filename: str) -> str:
    """
    Genera una ruta privada y no predecible para documentos académicos.
    No conserva el nombre original como nombre físico del archivo.
    """

    extension = filename.rsplit(".", 1)[-1].lower()
    institution_id = instance.institution_id or "pending"
    current_date = timezone.now().strftime("%Y/%m")
    secure_name = f"{uuid.uuid4()}.{extension}"

    return f"private/documents/{institution_id}/{current_date}/{secure_name}"


class DocumentStatus(models.TextChoices):
    UPLOADED = "UPLOADED", _("Subido")
    QUEUED = "QUEUED", _("En cola")
    PROCESSING = "PROCESSING", _("Procesando")
    COMPLETED = "COMPLETED", _("Completado")
    FAILED = "FAILED", _("Fallido")


class AuthorizationStatus(models.TextChoices):
    """
    Autorización del asesor para analizar un documento.

    Los documentos de alumnos en formación (y de exalumnos aún no validados)
    nacen PENDING y no se analizan hasta que su asesor los autoriza. El resto,
    incluidos todos los documentos anteriores a esta regla, quedan
    NOT_REQUIRED y se analizan como siempre.
    """

    NOT_REQUIRED = "NOT_REQUIRED", _("No requiere autorización")
    PENDING = "PENDING", _("Pendiente de autorización")
    APPROVED = "APPROVED", _("Autorizado")
    REJECTED = "REJECTED", _("Rechazado")


class DocumentKind(models.TextChoices):
    THESIS = "THESIS", _("Tesis")
    MONOGRAPH = "MONOGRAPH", _("Monografía")
    ESSAY = "ESSAY", _("Ensayo")
    RESEARCH_ARTICLE = "RESEARCH_ARTICLE", _("Artículo de investigación")
    OTHER = "OTHER", _("Otro")


class Document(TimeStampedModel):
    """
    Documento académico subido para análisis de originalidad e IA.
    """

    institution = models.ForeignKey(
        "core.Institution",
        on_delete=models.PROTECT,
        related_name="documents",
        verbose_name=_("Institución"),
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_documents",
        verbose_name=_("Alumno / propietario"),
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_documents",
        verbose_name=_("Subido por"),
    )
    advisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="advised_documents",
        verbose_name=_("Asesor"),
        limit_choices_to={"role__in": ["TEACHER", "DIRECTOR", "ADMIN"]},
    )
    title = models.CharField(
        max_length=250,
        db_index=True,
        verbose_name=_("Título"),
    )
    kind = models.CharField(
        max_length=30,
        choices=DocumentKind.choices,
        default=DocumentKind.OTHER,
        db_index=True,
        verbose_name=_("Tipo de documento"),
    )
    course_name = models.CharField(
        max_length=180,
        blank=True,
        verbose_name=_("Curso / Unidad didáctica"),
    )
    academic_period = models.CharField(
        max_length=50,
        blank=True,
        verbose_name=_("Periodo académico"),
    )
    original_file = models.FileField(
        upload_to=document_upload_path,
        validators=[
            FileExtensionValidator(
                allowed_extensions=ALLOWED_DOCUMENT_EXTENSIONS,
            ),
            validate_document_size,
            validate_document_mime_type,
        ],
        verbose_name=_("Archivo original"),
    )
    original_filename = models.CharField(
        max_length=255,
        verbose_name=_("Nombre original del archivo"),
    )
    mime_type = models.CharField(
        max_length=120,
        verbose_name=_("MIME type detectado"),
    )
    file_size_bytes = models.PositiveBigIntegerField(
        validators=[MinValueValidator(1)],
        verbose_name=_("Tamaño en bytes"),
    )
    sha256_hash = models.CharField(
        max_length=64,
        db_index=True,
        verbose_name=_("Hash SHA-256"),
    )
    language = models.CharField(
        max_length=10,
        default="es",
        db_index=True,
        verbose_name=_("Idioma"),
    )
    status = models.CharField(
        max_length=20,
        choices=DocumentStatus.choices,
        default=DocumentStatus.UPLOADED,
        db_index=True,
        verbose_name=_("Estado"),
    )
    error_message = models.TextField(
        blank=True,
        verbose_name=_("Mensaje de error"),
    )
    authorization_status = models.CharField(
        max_length=20,
        choices=AuthorizationStatus.choices,
        default=AuthorizationStatus.NOT_REQUIRED,
        db_index=True,
        verbose_name=_("Autorización del asesor"),
    )
    authorized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="authorization_decisions",
        verbose_name=_("Autorizado / rechazado por"),
    )
    authorized_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Fecha de la decisión"),
    )
    authorization_note = models.TextField(
        blank=True,
        verbose_name=_("Observación del asesor"),
    )

    # --- Versiones del mismo trabajo --------------------------------------
    # La versión 1 no tiene `work`; las siguientes apuntan a la versión 1.
    work = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="later_versions",
        verbose_name=_("Trabajo (versión 1)"),
    )
    version_number = models.PositiveSmallIntegerField(
        default=1,
        verbose_name=_("Versión"),
    )
    is_superseded = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Reemplazado por una versión nueva"),
    )

    # --- Anulación (no se borra: queda para trazabilidad) -----------------
    is_voided = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Anulado"),
    )
    voided_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Anulado el"),
    )
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="voided_documents",
        verbose_name=_("Anulado por"),
    )
    void_reason = models.TextField(
        blank=True,
        verbose_name=_("Motivo de anulación"),
    )
    void_removed_from_base = models.BooleanField(
        default=False,
        verbose_name=_("Retirado de la base de comparación"),
    )

    class Meta:
        verbose_name = _("Documento")
        verbose_name_plural = _("Documentos")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["institution", "status"]),
            models.Index(fields=["institution", "created_at"]),
            models.Index(fields=["owner", "created_at"]),
            models.Index(fields=["sha256_hash"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(file_size_bytes__gte=1),
                name="document_file_size_positive",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def work_root_id(self):
        """Id de la versión 1 del trabajo (la propia si es la versión 1)."""
        return self.work_id or self.id


class DocumentEventAction(models.TextChoices):
    UPLOADED = "UPLOADED", _("Subido")
    NEW_VERSION = "NEW_VERSION", _("Nueva versión")
    VOIDED = "VOIDED", _("Anulado")
    RESTORED = "RESTORED", _("Restaurado")


class DocumentEvent(TimeStampedModel):
    """
    Registro de trazabilidad de un documento: quién lo subió, sus nuevas
    versiones, quién lo anuló (y por qué) y quién lo restauró. Solo se
    agregan filas; no se editan.
    """

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="events",
        verbose_name=_("Documento"),
    )
    action = models.CharField(
        max_length=20,
        choices=DocumentEventAction.choices,
        db_index=True,
        verbose_name=_("Acción"),
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="document_events",
        verbose_name=_("Usuario"),
    )
    note = models.TextField(
        blank=True,
        verbose_name=_("Motivo / nota"),
    )
    metadata = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Datos del momento"),
    )

    class Meta:
        verbose_name = _("Evento de documento")
        verbose_name_plural = _("Historial de documentos")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["document", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_action_display()} · {self.document}"


class DocumentText(TimeStampedModel):
    """
    Texto extraído del PDF/DOCX.

    Se separa del modelo Document para evitar cargar campos pesados
    en listados, dashboards y consultas frecuentes.
    """

    document = models.OneToOneField(
        Document,
        on_delete=models.CASCADE,
        related_name="extracted_text",
        verbose_name=_("Documento"),
    )
    content = models.TextField(
        verbose_name=_("Texto extraído"),
    )
    word_count = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Cantidad de palabras"),
    )
    character_count = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Cantidad de caracteres"),
    )
    extraction_engine = models.CharField(
        max_length=80,
        blank=True,
        verbose_name=_("Motor de extracción"),
    )
    extracted_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Extraído el"),
    )

    class Meta:
        verbose_name = _("Texto extraído")
        verbose_name_plural = _("Textos extraídos")
        indexes = [
            models.Index(fields=["document"]),
            models.Index(fields=["word_count"]),
        ]

    def __str__(self) -> str:
        return f"Texto extraído - {self.document_id}"

class PermissionProfile(models.TextChoices):
    STUDENT = "STUDENT", _("Alumno")
    ALUMNI = "ALUMNI", _("Exalumno")
    TEACHER = "TEACHER", _("Docente / Asesor")
    DIRECTOR = "DIRECTOR", _("Director")
    ADMIN = "ADMIN", _("Administrador")


class RolePermission(models.Model):
    """
    Permisos de envío por perfil, editables desde /admin. Es la fuente de
    verdad de los topes y de la autorización (ver SubmissionPolicy). Los
    superusuarios no tienen tope en ningún caso.
    """

    profile = models.CharField(
        max_length=20,
        choices=PermissionProfile.choices,
        unique=True,
        verbose_name=_("Perfil"),
    )
    requires_authorization = models.BooleanField(
        default=False,
        verbose_name=_("Requiere autorización del asesor"),
        help_text=_(
            "Cada envío espera a que el asesor lo autorice, salvo los envíos "
            "libres indicados abajo."
        ),
    )
    requires_first_validation = models.BooleanField(
        default=False,
        verbose_name=_("Validar el primer envío"),
        help_text=_(
            "Solo exalumnos: mientras el asesor no valide que es egresado, "
            "sus envíos requieren autorización."
        ),
    )
    free_submissions = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Envíos libres sin autorización"),
        help_text=_(
            "Si el perfil requiere autorización, cuántos envíos puede hacer "
            "sin ella (para exalumnos, una vez validados)."
        ),
    )
    max_submissions = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Máximo de envíos"),
        help_text=_(
            "Vacío = sin límite. A cada usuario se le suman sus «envíos "
            "adicionales»."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Actualizado el"))

    class Meta:
        verbose_name = _("Permiso por rol")
        verbose_name_plural = _("Permisos por rol")
        ordering = ["profile"]

    def __str__(self) -> str:
        return self.get_profile_display()
