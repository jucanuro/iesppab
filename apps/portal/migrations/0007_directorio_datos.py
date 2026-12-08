"""Pasa el directorio de «tipo» fijo a grupos administrables y limpia el texto de relleno."""
from django.db import migrations

GRUPOS = [
    ("autoridad", "autoridades", "Autoridades", "Quienes conducen la gestión académica e institucional."),
    ("docente", "plana-docente", "Plana docente",
     "Especialistas que forman a los futuros docentes de Educación Inicial."),
    ("administrativo", "administrativos", "Personal administrativo", "El equipo que atiende trámites y servicios."),
]


def aplicar(apps, schema_editor):
    Grupo = apps.get_model("portal", "GrupoDirectorio")
    Persona = apps.get_model("portal", "Persona")
    Pagina = apps.get_model("portal", "Pagina")
    for orden, (tipo, slug, nombre, desc) in enumerate(GRUPOS):
        grupo, _ = Grupo.objects.get_or_create(
            slug=slug, defaults={"nombre": nombre, "descripcion": desc, "orden": orden, "destacado": orden == 0},
        )
        Persona.objects.filter(tipo=tipo, grupo__isnull=True).update(grupo=grupo)
    Pagina.objects.filter(slug="directorio", contenido__contains="[Descripción de Directorio").update(contenido="")
    Pagina.objects.filter(slug="directorio", resumen="").update(
        resumen="Conoce a quienes dirigen, enseñan y atienden en el instituto."
    )


class Migration(migrations.Migration):
    dependencies = [("portal", "0006_directorio_grupos")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
