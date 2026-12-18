from __future__ import annotations

from django.contrib import admin

from apps.redaccion.models import AssistantConfig, AssistantRolePolicy, AssistantUsage


@admin.register(AssistantConfig)
class AssistantConfigAdmin(admin.ModelAdmin):
    list_display = ("__str__", "is_enabled", "updated_at")
    list_editable = ("is_enabled",)
    list_display_links = ("__str__",)
    readonly_fields = ("updated_at",)

    def has_add_permission(self, request) -> bool:
        return not AssistantConfig.objects.exists()

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(AssistantRolePolicy)
class AssistantRolePolicyAdmin(admin.ModelAdmin):
    list_display = ("profile", "is_enabled", "monthly_limit_display", "updated_at")
    list_editable = ("is_enabled",)
    readonly_fields = ("profile", "updated_at")
    fields = ("profile", "is_enabled", "monthly_limit", "updated_at")

    def has_add_permission(self, request) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    @admin.display(description="Consultas por mes")
    def monthly_limit_display(self, obj: AssistantRolePolicy) -> str:
        return "Sin límite" if obj.monthly_limit is None else str(obj.monthly_limit)


@admin.register(AssistantUsage)
class AssistantUsageAdmin(admin.ModelAdmin):
    """Registro de uso: solo lectura."""

    list_display = ("created_at", "user", "document", "fragment_kind", "mode", "status", "model_name")
    list_filter = ("status", "mode", "fragment_kind", "created_at")
    search_fields = ("user__username", "user__email", "document__title", "fragment_text")
    date_hierarchy = "created_at"
    readonly_fields = [field.name for field in AssistantUsage._meta.fields]

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False
