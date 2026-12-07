"""Pedido de la dirección (07-12-2026): convenios en el pie, nuevos enlaces de interés e
íconos de la barra superior. Solo toca portales ya cargados; en una base nueva lo hace
poblar_portal con los mismos datos."""
from django.db import migrations, models

CONVENIOS = (
    "UGEL San Miguel, CEM San Miguel, Consultorio Odontológico Hugo Montenegro, IESPP Antenor Orrego, "
    "IE San Miguel, Parroquia Arcángel San Miguel, Microred de Salud San Miguel, PNP San Miguel"
)

ENLACES = [
    ("SUNEDU", "Superintendencia de educación universitaria", "https://www.gob.pe/sunedu", "medalla"),
    ("DIFOID", "Formación Inicial Docente · Minedu", "https://www.minedu.gob.pe/superiorpedagogica/", "birrete"),
    ("SINEACE", "Acreditación de la calidad educativa", "https://www.gob.pe/sineace", "estrella"),
    ("DRE Cajamarca", "Dirección Regional de Educación", "https://www.gob.pe/regioncajamarca-dre", "ubicacion"),
    ("Biblioteca Nacional del Perú", "Catálogo y biblioteca digital", "https://www.gob.pe/bnp", "libro"),
    ("SERVIR", "Autoridad Nacional del Servicio Civil", "https://www.gob.pe/servir", "maletin"),
    ("CONCYTEC", "Ciencia, tecnología e innovación", "https://www.gob.pe/concytec", "lupa"),
    ("ALICIA", "Repositorio nacional de ciencia abierta", "https://alicia.concytec.gob.pe/", "archivo"),
    ("SCOPUS", "Base de datos de literatura científica", "https://www.scopus.com/", "revista"),
]

ICONO_SUPERIOR = {"revista": "revista", "originalidad": "lupa", "repositorio": "archivo", "intranet": "persona"}


def aplicar(apps, schema_editor):
    Config = apps.get_model("portal", "ConfiguracionSitio")
    Enlace = apps.get_model("portal", "EnlaceInteres")
    MenuItem = apps.get_model("portal", "MenuItem")

    Config.objects.filter(pk=1).update(miembro_de=CONVENIOS)

    if Enlace.objects.exists():  # base nueva: los crea poblar_portal
        orden = max(Enlace.objects.values_list("orden", flat=True)) + 1
        for titulo, desc, url, icono in ENLACES:
            if not Enlace.objects.filter(titulo__iexact=titulo).exists():
                Enlace.objects.create(titulo=titulo, descripcion=desc, url=url, icono=icono, orden=orden)
                orden += 1

    for it in MenuItem.objects.filter(ubicacion="superior", padre__isnull=True, icono=""):
        icono = ICONO_SUPERIOR.get(it.titulo.strip().lower())
        if icono:
            it.icono = icono
            it.save(update_fields=["icono"])


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0003_beneficio_dato_beneficio_imagen_beneficio_imagen_url"),
    ]

    operations = [
        migrations.AlterField(
            model_name="configuracionsitio",
            name="miembro_de",
            field=models.CharField(
                "convenios con",
                default=CONVENIOS,
                help_text="Separados por comas.",
                max_length=400,
            ),
        ),
        migrations.RunPython(aplicar, migrations.RunPython.noop),
    ]
