from django.contrib import admin

from apps.documents.models import (
    Document,
    DocumentEvent,
    DocumentText,
    RolePermission,
)


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "uploaded_by",
        "advisor",
        "institution",
        "kind",
        "status",
        "authorization_status",
        "version_number",
        "is_voided",
        "language",
        "created_at",
    )
    list_filter = (
        "institution",
        "kind",
        "status",
        "authorization_status",
        "is_voided",
        "is_superseded",
        "language",
        "created_at",
    )
    search_fields = (
        "title",
        "owner__username",
        "owner__email",
        "uploaded_by__username",
        "sha256_hash",
    )
    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
        "sha256_hash",
        "file_size_bytes",
        "mime_type",
        "work",
        "version_number",
        "is_superseded",
        "is_voided",
        "voided_at",
        "voided_by",
        "void_reason",
        "void_removed_from_base",
    )
    autocomplete_fields = (
        "institution",
        "owner",
        "uploaded_by",
        "advisor",
    )


@admin.register(DocumentEvent)
class DocumentEventAdmin(admin.ModelAdmin):
    """Historial de trazabilidad: solo lectura."""

    list_display = ("created_at", "action", "document", "actor", "note")
    list_filter = ("action", "created_at")
    search_fields = ("document__title", "actor__username", "note")
    readonly_fields = (
        "id",
        "document",
        "action",
        "actor",
        "note",
        "metadata",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(DocumentText)
class DocumentTextAdmin(admin.ModelAdmin):
    list_display = (
        "document",
        "word_count",
        "character_count",
        "extraction_engine",
        "extracted_at",
    )
    search_fields = (
        "document__title",
        "content",
    )
    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
    )
    autocomplete_fields = ("document",)


@admin.register(RolePermission)
class RolePermissionAdmin(admin.ModelAdmin):
    """
    «Permisos por rol»: una fila por perfil (alumno, exalumno, docente /
    asesor, director, administrador). Solo se editan; las filas se crean al
    migrar.
    """

    list_display = (
        "profile",
        "requires_authorization",
        "requires_first_validation",
        "free_submissions",
        "max_submissions_display",
        "updated_at",
    )
    list_editable = (
        "requires_authorization",
        "requires_first_validation",
        "free_submissions",
    )
    readonly_fields = ("profile", "updated_at")
    fields = (
        "profile",
        "requires_authorization",
        "requires_first_validation",
        "free_submissions",
        "max_submissions",
        "updated_at",
    )

    @admin.display(description="Máximo de envíos")
    def max_submissions_display(self, obj: RolePermission) -> str:
        return "Sin límite" if obj.max_submissions is None else str(obj.max_submissions)

    def has_add_permission(self, request) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
