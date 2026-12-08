"""Carga el contenido inicial del portal a partir de la maqueta de la dirección.

Es idempotente: crea lo que falta y no pisa lo que ya se editó en /admin/,
salvo con --reiniciar (borra menú, páginas y demás contenido del portal).
Los textos marcados con [ ] son marcadores para reemplazar por datos oficiales.
"""
from __future__ import annotations

from datetime import date
from importlib import import_module
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from apps.portal import models as m

MUESTRAS = Path(__file__).resolve().parents[2] / "muestras"
U = "https://images.unsplash.com/photo-{}?w=1600&q=70&auto=format&fit=crop"

PENDIENTE = (
    '<div class="aviso">Información oficial en elaboración. Este espacio mostrará el detalle, '
    "requisitos, responsables y canales de atención.</div>"
)


def gen(nombre: str) -> str:
    return f"{PENDIENTE}<p>[Descripción de {nombre} por completar]</p>"


MISION = (
    "<p>El Programa de Estudios de Educación Inicial tiene como misión formar profesionales expertos "
    "en el desarrollo integral de la Primera Infancia, que reviertan en la formación de ciudadanos "
    "libres y felices para una sociedad más humana.</p>"
)

CONTENIDO = {
    "Directorio": " ",
    "Visión y misión": (
        '<div class="vm"><div><h3>Misión</h3>' + MISION + "</div><div><h3>Visión</h3>"
        "<p>[Texto de visión institucional por completar]</p></div></div>"
    ),
    "Historia": "<p>[Reseña histórica de la institución por completar]</p>",
    "Por qué elegirnos": (
        "<p>Una formación moderna, práctica e innovadora centrada en el desarrollo infantil integral.</p>"
        "<ul><li><b>Formación de calidad:</b> competencias para educar, orientar y acompañar a los niños "
        "en sus primeros años.</li><li><b>Experiencia práctica:</b> prácticas pre-profesionales desde el "
        "I ciclo en IE de la provincia por convenio con la UGEL San Miguel.</li><li><b>Mérito académico:"
        "</b> 50 % de beca al primer puesto de cada ciclo y 100 % al puntaje más alto entre todos los "
        "ciclos.</li></ul>"
    ),
    "Programa de estudios": (
        "<p>Formación de profesionales expertos en el desarrollo integral de la Primera Infancia, con "
        "prácticas desde el I ciclo y Proyectos Integradores Anuales (PIA).</p>"
        "<ul><li><b>Plan de estudios:</b> [ciclos y unidades didácticas]</li><li><b>Prácticas:</b> desde "
        "el I ciclo, por convenio con la UGEL San Miguel.</li><li><b>Perfil del egresado:</b> "
        "[competencias del perfil]</li></ul>"
    ),
    "Admisión 2027-I": (
        '<div class="aviso">Proceso de admisión 2027-I. Fechas y vacantes por confirmar.</div>'
        '<ol class="pasos"><li><b>Inscripción</b>Registro de datos y presentación de documentos.</li>'
        "<li><b>Evaluación</b>Examen de admisión y entrevista personal.</li><li><b>Resultados</b>"
        "Publicación de ingresantes.</li><li><b>Matrícula</b>Formalización del ingreso.</li></ol>"
    ),
    "Unidad de investigación e innovación": (
        "<p>Coordina los Proyectos Integradores Anuales y su sustentación por ciclo.</p>"
    ),
    "Plataforma EVA": "<p>Entorno Virtual de Aprendizaje de la institución.</p>",
    "Portal de transparencia": (
        "<p>Información pública de la institución conforme a la Ley de Transparencia y Acceso a la "
        "Información Pública.</p><h3>Datos generales</h3><p>Instituto de Educación Superior Pedagógico "
        "Público Alfonso Barrantes Lingán.</p><h3>Acceso a la información</h3><p>Solicitudes a "
        "secretariageneral@iesp-alfonsobarranteslingan.edu.pe</p>"
    ),
    "Contáctanos": "<p>Escríbenos y te responderemos a la brevedad.</p>",
    "Mesa de partes virtual": "<p>Presenta tus trámites en línea. Adjunta tu solicitud en PDF.</p>",
}

PLANTILLA = {
    "Historia": "historia",
    "Organigrama": "organigrama",
    "Directorio": "directorio",
    "Contáctanos": "contacto",
    "Mesa de partes virtual": "mesa_partes",
}

ICONO = {
    "Historia": "libro", "Organigrama": "persona", "Visión y misión": "estrella", "Directorio": "persona",
    "Por qué elegirnos": "medalla", "Programa de estudios": "birrete", "Admisión 2027-I": "calendario",
    "Matrícula": "documento", "Titulación": "birrete", "Servicio médico": "corazon",
    "Servicio psicopedagógico": "corazon", "Servicio social": "corazon", "Bolsa de trabajo": "maletin",
    "Convocatorias": "megafono", "Mesa de partes virtual": "archivo", "Portal de transparencia": "balanza",
}

TARJETAS = {
    "Nosotros": ("Conoce la institución que forma docentes de Educación Inicial.", "1517486808906-6ca8b3f04846"),
    "Gestión institucional": ("Procesos académicos, unidades y servicios al estudiante.", "1571260899304-425eee4c7efc"),
    "Documentos de gestión": ("Reglamentos, planes y proyectos vigentes.", "1523240795612-9a054b0db644"),
    "De interés": ("Convocatorias, talleres y entorno virtual.", "1531545514256-b1400bc00f31"),
}

ICONO_MENU = {
    "Historia": "libro", "Organigrama": "bloques", "Visión y misión": "estrella", "Directorio": "persona",
    "Mensaje de la directora": "play", "Por qué elegirnos": "medalla",
    "Programa de estudios": "birrete", "Admisión 2027-I": "calendario", "Matrícula": "documento",
    "Horario de clases": "reloj", "Horario de docentes": "reloj", "Traslados": "flecha",
    "Convalidación": "balanza", "Licencias": "documento", "Reincorporación": "persona",
    "Subsanaciones": "libro", "Titulación": "birrete", "Unidad académica": "libro",
    "Unidad de investigación e innovación": "lupa", "Unidad de bienestar y empleabilidad": "maletin",
    "Área de calidad": "medalla", "COES": "persona", "Servicio social": "corazon",
    "Servicio médico": "corazon", "Servicio psicopedagógico": "bloques",
    "Reglamento institucional": "balanza", "Proyecto curricular": "libro", "Plan anual de trabajo": "calendario",
    "Manual de procesos académicos": "documento", "PEI": "estrella", "Bolsa de trabajo": "maletin",
    "Convocatorias": "megafono", "Talleres": "bloques", "Guías de procesos académicos": "libro",
    "Convenios": "corazon", "Seguimiento a egresados": "birrete", "Mesa de partes virtual": "archivo",
    "Plataforma EVA": "pantalla", "Repositorio institucional": "archivo", "Originalidad": "lupa",
    "Revista": "revista", "Intranet": "persona",
}

ENLACES = [
    ("PerúEduca", "Sistema digital para el aprendizaje", "https://www.perueduca.pe/", "pantalla"),
    ("SIAGIE", "Gestión de la institución educativa", "https://siagie.minedu.gob.pe/", "documento"),
    ("SíseVe", "Contra la violencia escolar", "https://siseve.pe/", "corazon"),
    ("UGEL Cajamarca", "Gestión educativa local", "https://www.gob.pe/ugelcajamarca", "ubicacion"),
    ("UGEL San Pablo", "Gestión educativa local", "https://www.gob.pe/ugelsanpablo", "ubicacion"),
    ("Beca 18", "PRONABEC", "https://www.pronabec.gob.pe/beca-18/", "birrete"),
    # Pedido de la dirección (07-12-2026); la migración 0004 los agrega a portales ya cargados.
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

ICONO_SUPERIOR = {"Revista": "revista", "Originalidad": "lupa", "Repositorio": "archivo", "Intranet": "persona"}

GRUPOS = [
    ("autoridades", "Autoridades", "Quienes conducen la gestión académica e institucional."),
    ("plana-docente", "Plana docente", "Especialistas que forman a los futuros docentes de Educación Inicial."),
    ("administrativos", "Personal administrativo", "El equipo que atiende trámites y servicios."),
]

DOCS_GESTION = ["Reglamento institucional", "Proyecto curricular", "Plan anual de trabajo",
                "Manual de procesos académicos", "PEI"]

# (pestaña, [ (columna|None, [elementos]) ]); un elemento es un título de página
# o (título, url) para enlaces directos.
MENU = [
    ("Nosotros", [(None, ["Historia", "Organigrama", "Visión y misión", "Directorio",
                          ("Mensaje de la directora", "#mensaje"), "Por qué elegirnos"])]),
    ("Gestión institucional", [
        ("Procesos académicos", ["Programa de estudios", "Admisión 2027-I", "Matrícula",
                                 "Horario de clases", "Horario de docentes", "Traslados", "Convalidación",
                                 "Licencias", "Reincorporación", "Subsanaciones", "Titulación"]),
        ("Unidades", ["Unidad académica", "Unidad de investigación e innovación",
                      "Unidad de bienestar y empleabilidad", "Área de calidad", "COES"]),
        ("Servicios", ["Servicio social", "Servicio médico", "Servicio psicopedagógico"]),
    ]),
    ("Documentos de gestión", [(None, DOCS_GESTION)]),
    ("Transparencia", []),
    ("De interés", [
        ("De interés", ["Bolsa de trabajo", "Convocatorias", "Talleres", "Guías de procesos académicos",
                        "Convenios", "Seguimiento a egresados", "Mesa de partes virtual"]),
        ("Entorno virtual", ["Plataforma EVA", ("Repositorio institucional", "@repositorio"),
                             ("Originalidad", "@originalidad"), ("Revista", "@revista"),
                             ("Intranet", "@intranet")]),
    ]),
]

SECCION = {
    "Nosotros": "Nosotros", "Gestión institucional": "Gestión institucional",
    "Documentos de gestión": "Documentos de gestión", "Transparencia": "Transparencia",
    "De interés": "De interés",
}


class Command(BaseCommand):
    help = "Carga el contenido inicial del sitio web institucional (desde la maqueta)."

    def add_arguments(self, parser):
        parser.add_argument("--reiniciar", action="store_true", help="Borra el contenido del portal antes de cargar.")

    @transaction.atomic
    def handle(self, *args, reiniciar=False, **kw):
        if reiniciar:
            for modelo in (m.MenuItem, m.Documento, m.Pagina, m.Diapositiva, m.Noticia, m.CategoriaNoticia,
                           m.FotoGaleria, m.Persona, m.GrupoDirectorio, m.Cifra, m.Beneficio, m.Etapa, m.Plataforma, m.Hito, m.Acceso,
                           m.EnlaceInteres):
                modelo.objects.all().delete()
        orig = settings.PORTAL_URL_ORIGINALIDAD
        enlaces = {
            "@originalidad": orig,
            "@repositorio": "#",
            "@revista": "#",
            "@intranet": "#",
        }
        cfg = m.ConfiguracionSitio.actual()
        if not cfg.mensaje_texto:
            cfg.mensaje_autor = "[Nombre de la directora]"
            cfg.mensaje_texto = (
                "Queridos estudiantes, docentes y familias: les damos la más cordial bienvenida a nuestra "
                "institución, un espacio donde la vocación por enseñar se convierte en compromiso con la "
                "primera infancia. Trabajamos cada día para ofrecer una formación rigurosa, humana e "
                "innovadora, con prácticas desde el inicio de la carrera y un firme acompañamiento "
                "académico. [Texto de ejemplo: reemplazar por el mensaje oficial]"
            )
            cfg.save()

        if m.MenuItem.objects.exists():
            self.stdout.write("El menú ya existe: no se vuelve a crear (usa --reiniciar).")
        else:
            self._menu(enlaces)
        self._portada(orig, enlaces)
        self._decorar_menu()
        self._enlaces()
        m.Pagina.objects.filter(slug="directorio", resumen="").update(
            resumen="Conoce a quienes dirigen, enseñan y atienden en el instituto.")
        m.Pagina.objects.filter(slug="directorio", contenido=" ").update(contenido="")
        import_module("apps.portal.migrations.0010_accesos_datos").aplicar(apps, None)
        # Mismos ajustes que la migración 0005 hace en portales ya cargados.
        import_module("apps.portal.migrations.0005_menu_pedido_0812").aplicar(apps, None)
        self.stdout.write(self.style.SUCCESS("Portal cargado."))

    def _decorar_menu(self):
        """Foto, texto e íconos del menú; no pisa lo ya definido."""
        for it in m.MenuItem.objects.filter(ubicacion="principal"):
            cambios = []
            if it.padre_id is None and it.titulo in TARJETAS and not it.foto and not it.descripcion:
                it.descripcion, foto = TARJETAS[it.titulo]
                it.imagen_url = U.format(foto)
                cambios += ["descripcion", "imagen_url"]
            if not it.icono and it.titulo in ICONO_MENU:
                it.icono = ICONO_MENU[it.titulo]
                cambios.append("icono")
            if cambios:
                it.save(update_fields=cambios)

    def _enlaces(self):
        if m.EnlaceInteres.objects.exists():
            return
        for i, (t, d, u, ic) in enumerate(ENLACES):
            m.EnlaceInteres.objects.create(titulo=t, descripcion=d, url=u, icono=ic, orden=i)

    # --- menú y páginas -------------------------------------------------------
    def _pagina(self, titulo, seccion):
        cont = CONTENIDO.get(titulo) or gen(titulo)
        pag, _ = m.Pagina.objects.get_or_create(
            slug=slugify(titulo),
            defaults={"titulo": titulo, "seccion": seccion, "contenido": cont,
                      "plantilla": PLANTILLA.get(titulo, "normal"), "icono": ICONO.get(titulo, "documento")},
        )
        return pag

    def _menu(self, enlaces):
        sup = [("Revista", "@revista"), ("Originalidad", "@originalidad"), ("Repositorio", "@repositorio"),
               ("Intranet", "@intranet")]
        for i, (t, u) in enumerate(sup):
            m.MenuItem.objects.create(titulo=t, url=enlaces[u], ubicacion="superior", orden=i,
                                      nueva_pestana=u == "@originalidad", icono=ICONO_SUPERIOR[t])
        m.MenuItem.objects.create(titulo="Inicio", url="/", orden=0)
        for i, (tab, cols) in enumerate(MENU, start=1):
            seccion = SECCION[tab]
            primera = None
            if not cols:
                primera = self._pagina("Portal de transparencia", seccion)
            for t in (cols[0][1] if cols else []):
                if isinstance(t, str):
                    primera = self._pagina(t, seccion)
                    break
            raiz = m.MenuItem.objects.create(titulo=tab, orden=i, pagina=primera)
            for j, (col, items) in enumerate(cols):
                padre = raiz
                if col:
                    padre = m.MenuItem.objects.create(titulo=col, padre=raiz, es_columna=True, orden=j)
                for k, it in enumerate(items):
                    if isinstance(it, tuple):
                        url = enlaces.get(it[1], it[1])
                        m.MenuItem.objects.create(titulo=it[0], padre=padre, url=url, orden=k,
                                                  nueva_pestana=url.startswith("http"))
                    else:
                        m.MenuItem.objects.create(titulo=it, padre=padre, orden=k,
                                                  pagina=self._pagina(it, seccion))
        m.MenuItem.objects.create(titulo="Noticias", url="/noticias/", orden=len(MENU) + 1)
        self._pagina("Contáctanos", "Contacto")
        # Documentos de gestión: un PDF pendiente por página (sin archivo aún).
        for n in DOCS_GESTION:
            pag = m.Pagina.objects.get(slug=slugify(n))
            if not pag.documentos.exists():
                pag.contenido = "<p>Documento oficial de gestión vigente.</p>"
                pag.save()
                m.Documento.objects.create(titulo=f"{n} – versión vigente", pagina=pag, categoria="gestion",
                                           enlace="", descripcion="[Subir el PDF oficial desde el panel]")

    # --- portada y bloques ----------------------------------------------------
    def _portada(self, orig, enlaces):
        if not m.Diapositiva.objects.exists():
            d = m.Diapositiva(
                etiqueta="Educación Inicial", titulo="Formando docentes con vocación y principios",
                boton_texto="Admisión 2027-I", boton_url="/p/admision-2027-i/",
                boton2_texto="Conócenos", boton2_url="/p/historia/",
            )
            # Video de ejemplo: se reemplaza desde el panel por uno del instituto.
            for campo, nombre in ((d.video, "portada.mp4"), (d.imagen, "portada.jpg")):
                with (MUESTRAS / nombre).open("rb") as f:
                    campo.save(nombre, File(f), save=False)
            d.save()
        if not m.Beneficio.objects.exists():
            for i, (t, x, ic, dato, foto) in enumerate([
                ("Formación de calidad", "Desarrolla las competencias para educar, orientar y acompañar a la primera infancia con docentes especializados.", "birrete", "Educación Inicial", "1524178232363-1fb2b075b655"),
                ("Experiencia práctica", "Prácticas pre-profesionales en instituciones educativas de la provincia, por convenio con la UGEL San Miguel.", "bloques", "Desde el I ciclo", "1531545514256-b1400bc00f31"),
                ("Incentivos al mérito", "50 % de beca al primer puesto de cada ciclo y 100 % al puntaje más alto de todos los ciclos.", "medalla", "Becas 50 % y 100 %", "1596495578065-6e0763fa1178"),
            ]):
                m.Beneficio.objects.create(titulo=t, texto=x, icono=ic, dato=dato, imagen_url=U.format(foto), orden=i)
        if not m.Etapa.objects.exists():
            for i, (t, x, ic, img) in enumerate([
                ("Postula", "Inscríbete en el proceso de admisión 2027-I y da el primer paso hacia tu vocación.", "calendario", "1596495578065-6e0763fa1178"),
                ("Fórmate", "Programa de Educación Inicial con docentes especializados y Proyectos Integradores Anuales.", "libro", "1571260899304-425eee4c7efc"),
                ("Practica", "Desde el I ciclo en instituciones educativas de la provincia, por convenio con la UGEL San Miguel.", "bloques", "1531545514256-b1400bc00f31"),
                ("Investiga", "Sustenta tu PIA y publica en el repositorio institucional.", "lupa", "1523240795612-9a054b0db644"),
                ("Titúlate", "Egresa como docente de Educación Inicial listo para transformar la primera infancia.", "birrete", "1541339907198-e08756dedf3f"),
            ]):
                m.Etapa.objects.create(titulo=t, texto=x, icono=ic, imagen_url=U.format(img), orden=i)
        if not m.Cifra.objects.exists():
            for i, (v, s, e) in enumerate([(50, "%", "de beca al primer puesto de cada ciclo"),
                                           (100, "%", "de beca al mejor puntaje de todos los ciclos"),
                                           (1, "er", "ciclo con prácticas pre-profesionales"),
                                           (32, "", "páginas de noticias [cifra de ejemplo]")]):
                m.Cifra.objects.create(valor=v, sufijo=s, etiqueta=e, orden=i)
        if not m.FotoGaleria.objects.exists():
            for i, (t, img) in enumerate([
                ("Aulas de formación", "1580582932707-520aed937b7b"), ("Biblioteca", "1521587760476-6c12a4b040da"),
                ("Laboratorio de cómputo", "1517694712202-14dd9538aa97"),
                ("Sala de psicomotricidad", "1587654780291-39c9404d746b"), ("Auditorio", "1475721027785-f74eccf877e2"),
                ("Áreas de práctica", "1543269865-cbf427effbad"), ("Patio institucional", "1517486808906-6ca8b3f04846"),
            ]):
                m.FotoGaleria.objects.create(titulo=t, imagen_url=U.format(img), grande=i == 0, orden=i,
                                             descripcion="Foto referencial: reemplazar por fotografía real")
        if not m.Plataforma.objects.exists():
            for i, (t, d, u, ic) in enumerate([
                ("Originalidad", "Análisis de similitud e IA de trabajos académicos", orig, "lupa"),
                ("Repositorio", "Trabajos de investigación de la institución", enlaces["@repositorio"], "archivo"),
                ("Revista", "Publicación académica institucional", enlaces["@revista"], "revista"),
                ("Plataforma EVA", "Entorno virtual de aprendizaje", "/p/plataforma-eva/", "pantalla"),
                ("Intranet", "Estudiantes, docentes y administrativos", enlaces["@intranet"], "persona"),
            ]):
                m.Plataforma.objects.create(titulo=t, descripcion=d, url=u, icono=ic, orden=i)
        if not m.Hito.objects.exists():
            for i, (a, t, x) in enumerate([
                ("[Año]", "Creación de la institución", "[Detalle por completar]"),
                ("[Año]", "Reconocimiento y licenciamiento", "[Detalle por completar]"),
                ("[Año]", "Hitos académicos relevantes", "[Detalle por completar]"),
                ("Actualidad", "Formación de docentes de Educación Inicial", "Con prácticas desde el I ciclo."),
            ]):
                m.Hito.objects.create(anio=a, titulo=t, texto=x, orden=i)
        grupos = {
            slug: m.GrupoDirectorio.objects.get_or_create(
                slug=slug, defaults={"nombre": nombre, "descripcion": desc, "orden": i, "destacado": i == 0},
            )[0]
            for i, (slug, nombre, desc) in enumerate(GRUPOS)
        }
        if not m.Persona.objects.exists():
            # Nombres tal como vienen en la maqueta: confirmar con la dirección.
            for i, (n, c) in enumerate([
                ("Dra. Rosa Elena Vásquez Calderón", "Directora General"),
                ("Mg. Carlos Alberto Mendoza Ruiz", "Jefe de la Unidad Académica"),
                ("Mg. Lucía Fernanda Paredes Tello", "Jefa de la Unidad de Investigación e Innovación"),
                ("Lic. Jorge Luis Quispe Alva", "Jefe de la Unidad de Bienestar y Empleabilidad"),
                ("Abog. María del Pilar Chávez León", "Secretaria General"),
            ]):
                m.Persona.objects.create(nombre=n, cargo=c, grupo=grupos["autoridades"], orden=i)
            for i, (n, c) in enumerate([
                ("Mg. Ana Patricia Rojas Díaz", "Desarrollo infantil temprano"),
                ("Mg. Miguel Ángel Torres Sánchez", "Didáctica de la matemática inicial"),
                ("Mg. Karen Milagros Huamán Cruz", "Psicomotricidad y expresión corporal"),
                ("Lic. Elena Sofía Barboza Núñez", "Comunicación y literatura infantil"),
                ("Mg. Víctor Hugo Salazar Peña", "Investigación educativa y TIC"),
            ]):
                m.Persona.objects.create(nombre=n, cargo=c, grupo=grupos["plana-docente"], orden=i)
        if not m.Noticia.objects.exists():
            cats = {n: m.CategoriaNoticia.objects.get_or_create(nombre=n, slug=slugify(n))[0]
                    for n in ("Institucional", "Académico", "Investigación")}
            for f, c, t, r, img in [
                (date(2025, 12, 24), "Institucional", "Feliz Navidad",
                 "La comunidad educativa desea una feliz Navidad.", "1512389142860-9c449e58a543"),
                (date(2025, 12, 23), "Académico", "Entrega de resoluciones de categorización en la Carrera Pública Docente",
                 "Docentes de nuestra institución reciben resoluciones de categorización en la Carrera Pública Docente.",
                 "1524178232363-1fb2b075b655"),
                (date(2025, 12, 23), "Investigación", "Sustentación del Proyecto Integrador Anual – VI ciclo",
                 "PIA: estrategias lúdicas que fomenten la expresión oral y corporal en niños y niñas de 3, 4 y 5 años.",
                 "1544531586-fde5298cdd40"),
                (date(2025, 12, 23), "Investigación", "Proyecto Integrador Anual",
                 "Fortalecimiento de la inteligencia emocional y del proceso enseñanza-aprendizaje de niños y niñas de 3, 4 y 5 años.",
                 "1523240795612-9a054b0db644"),
            ]:
                m.Noticia.objects.create(titulo=t, categoria=cats[c], fecha=f, resumen=r, contenido=f"<p>{r}</p>",
                                         imagen_url=U.format(img))
