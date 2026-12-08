"""Los cuatro accesos bajo el video pasan de estar fijos en la plantilla a ser editables."""
from django.db import migrations

U = "https://images.unsplash.com/photo-{}?w=700&q=70&auto=format&fit=crop"
ACCESOS = [
    ("Admisión 2027-I", "Requisitos y fechas", "/p/admision-2027-i/", "calendario", "1571260899304-425eee4c7efc"),
    ("Programa de estudios", "Educación Inicial", "/p/programa-de-estudios/", "birrete", "1524178232363-1fb2b075b655"),
    ("Mesa de partes", "Trámites en línea", "/p/mesa-de-partes-virtual/", "archivo", "1523240795612-9a054b0db644"),
    ("Transparencia", "Información pública", "/p/portal-de-transparencia/", "balanza", "1531545514256-b1400bc00f31"),
]


def aplicar(apps, schema_editor):
    Acceso = apps.get_model("portal", "Acceso")
    if Acceso.objects.exists():
        return
    for orden, (titulo, sub, url, icono, foto) in enumerate(ACCESOS):
        Acceso.objects.create(titulo=titulo, subtitulo=sub, url=url, icono=icono, imagen_url=U.format(foto),
                              orden=orden)


class Migration(migrations.Migration):
    dependencies = [("portal", "0009_medios_y_accesos")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
