from django.db import migrations

# (perfil, habilitado, consultas por mes). El asistente nace APAGADO: se
# enciende en /admin → «Configuración del asistente».
INICIALES = [
    ("STUDENT", True, 20),
    ("ALUMNI", True, 20),
    ("TEACHER", True, 50),
    ("DIRECTOR", True, None),
    ("ADMIN", True, None),
]


def crear(apps, schema_editor):
    Config = apps.get_model("redaccion", "AssistantConfig")
    Policy = apps.get_model("redaccion", "AssistantRolePolicy")
    Config.objects.get_or_create(pk=1, defaults={"is_enabled": False})
    for profile, enabled, limit in INICIALES:
        Policy.objects.get_or_create(
            profile=profile, defaults={"is_enabled": enabled, "monthly_limit": limit}
        )


class Migration(migrations.Migration):
    dependencies = [("redaccion", "0001_initial")]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
