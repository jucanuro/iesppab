"""Pedido de la dirección (08-12-2026) sobre el menú y los enlaces.

- «Noticias» deja la barra y pasa dentro de «De interés».
- «Entorno virtual» queda con Plataforma EVA, Mesa de partes virtual y Biblioteca virtual.
- «Intranet» (barra superior) despliega Estudiantes, Docentes y Administrativos.
- Los enlaces pedidos por la dirección van primero en la cinta.

Solo toca portales ya cargados; poblar_portal llama a la misma función en bases nuevas.
Lo que se retira del menú se oculta (visible=False): se puede recuperar desde /admin/.
"""
from django.db import migrations

ENTORNO = ["Plataforma EVA", "Mesa de partes virtual", "Biblioteca virtual"]
INTRANET = ["Estudiantes", "Docentes", "Administrativos"]
PEDIDOS = ["SUNEDU", "DIFOID", "SINEACE", "DRE Cajamarca", "Biblioteca Nacional del Perú", "SERVIR",
           "CONCYTEC", "ALICIA", "SCOPUS"]


def _pagina(Pagina, slug, titulo, seccion, icono, contenido):
    pag, _ = Pagina.objects.get_or_create(
        slug=slug, defaults={"titulo": titulo, "seccion": seccion, "icono": icono, "contenido": contenido},
    )
    return pag


def aplicar(apps, schema_editor):
    MenuItem = apps.get_model("portal", "MenuItem")
    Pagina = apps.get_model("portal", "Pagina")
    Enlace = apps.get_model("portal", "EnlaceInteres")
    principal = MenuItem.objects.filter(ubicacion="principal")

    de_interes = principal.filter(titulo="De interés", padre__isnull=True).first()
    if de_interes:
        col_interes = principal.filter(padre=de_interes, titulo="De interés").first() or de_interes
        noticias = principal.filter(titulo="Noticias", padre__isnull=True).first()
        if noticias:
            ultimo = max(principal.filter(padre=col_interes).values_list("orden", flat=True), default=-1)
            noticias.padre, noticias.orden, noticias.icono = col_interes, ultimo + 1, "megafono"
            noticias.save(update_fields=["padre", "orden", "icono"])

        entorno = principal.filter(padre=de_interes, titulo="Entorno virtual").first()
        if entorno:
            principal.filter(padre=entorno).exclude(titulo__in=ENTORNO).update(visible=False)
            mesa = principal.filter(titulo="Mesa de partes virtual").first()
            if mesa:
                mesa.padre = entorno
                mesa.save(update_fields=["padre"])
            if not principal.filter(padre=entorno, titulo="Biblioteca virtual").exists():
                pag = _pagina(
                    Pagina, "biblioteca-virtual", "Biblioteca virtual", "De interés", "libro",
                    '<div class="aviso">El acceso a la biblioteca virtual se habilitará pronto.</div>',
                )
                MenuItem.objects.create(titulo="Biblioteca virtual", padre=entorno, pagina=pag, icono="libro")
            for orden, titulo in enumerate(ENTORNO):
                principal.filter(padre=entorno, titulo=titulo).update(orden=orden, visible=True)

    superior = MenuItem.objects.filter(ubicacion="superior")
    intranet = superior.filter(titulo__iexact="Intranet", padre__isnull=True).first()
    if intranet and not superior.filter(padre=intranet).exists():
        for orden, quien in enumerate(INTRANET):
            pag = _pagina(
                Pagina, f"intranet-{quien.lower()}", f"Intranet · {quien}", "Intranet", "persona",
                f'<div class="aviso">El acceso a la intranet para {quien.lower()} se habilitará pronto.</div>',
            )
            MenuItem.objects.create(titulo=quien, padre=intranet, ubicacion="superior", pagina=pag, orden=orden)

    for orden, titulo in enumerate(PEDIDOS):
        Enlace.objects.filter(titulo__iexact=titulo).update(orden=orden, visible=True)
    for n, enlace in enumerate(Enlace.objects.exclude(titulo__in=PEDIDOS).order_by("orden", "id")):
        enlace.orden = len(PEDIDOS) + n
        enlace.save(update_fields=["orden"])


class Migration(migrations.Migration):
    dependencies = [("portal", "0004_convenios_enlaces_y_barra_superior")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
