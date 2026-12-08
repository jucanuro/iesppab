import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from .models import MensajeContacto, MenuItem, Noticia, Pagina

HOST = "portal.localhost"
MEDIA = tempfile.mkdtemp(prefix="portal-tests-")


def tearDownModule():
    shutil.rmtree(MEDIA, ignore_errors=True)


@override_settings(MEDIA_ROOT=MEDIA, PORTAL_HOSTS=[HOST], ALLOWED_HOSTS=[HOST, "testserver", "localhost"])
class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("poblar_portal", verbosity=0)

    def get(self, url, **kw):
        return self.client.get(url, HTTP_HOST=HOST, **kw)

    def test_portada_en_dominio_principal(self):
        r = self.get("/")
        self.assertContains(r, "Formando docentes con vocación")
        self.assertContains(r, "originalidad.iesp-alfonsobarranteslingan.edu.pe")

    def test_portada_con_video(self):
        self.assertContains(self.get("/"), "<video")

    def test_seo(self):
        r = self.get("/")
        self.assertContains(r, 'rel="canonical" href="http://portal.localhost/"')
        self.assertContains(r, '"@type": "CollegeOrUniversity"')
        self.assertContains(self.get("/robots.txt"), "Sitemap: http://portal.localhost/sitemap.xml")
        self.assertContains(self.get("/sitemap.xml"), "<loc>http://portal.localhost/p/historia/</loc>")

    def test_menu_con_foto_y_enlaces_de_interes(self):
        r = self.get("/")
        self.assertContains(r, "sub-foto")
        self.assertContains(r, "https://www.perueduca.pe/")
        self.assertContains(r, "cinta-pista")

    def test_razones_y_anillos(self):
        r = self.get("/")
        self.assertContains(r, 'class="razon activa"')
        self.assertContains(r, 'data-porcentaje="50"')

    def test_otro_host_sigue_en_originalidad(self):
        r = self.client.get("/", HTTP_HOST="localhost")
        self.assertNotContains(r, "Formando docentes con vocación", status_code=r.status_code)

    def test_menu_tres_niveles(self):
        gestion = MenuItem.objects.get(titulo="Gestión institucional", padre=None)
        self.assertEqual(gestion.hijos.filter(es_columna=True).count(), 3)
        r = self.get("/")
        self.assertContains(r, "Procesos académicos")
        self.assertContains(r, "Mesa de partes virtual")

    def test_carga_idempotente(self):
        n = MenuItem.objects.count()
        call_command("poblar_portal", verbosity=0)
        self.assertEqual(MenuItem.objects.count(), n)

    def test_paginas_y_plantillas(self):
        for slug, texto in [("directorio", "Plana docente"), ("historia", "Creación de la institución"),
                            ("organigrama", "Dirección General"), ("reglamento-institucional", "versión vigente")]:
            self.assertContains(self.get(f"/p/{slug}/"), texto)

    def test_pagina_no_publicada_da_404(self):
        Pagina.objects.filter(slug="historia").update(publicada=False)
        self.assertEqual(self.get("/p/historia/").status_code, 404)

    def test_noticias_filtro(self):
        r = self.get("/noticias/?categoria=investigacion")
        self.assertContains(r, "Proyecto Integrador Anual")
        self.assertNotContains(r, "Feliz Navidad")
        n = Noticia.objects.first()
        self.assertContains(self.get(n.get_absolute_url()), n.titulo)

    def test_buscar(self):
        self.assertContains(self.get("/buscar/?q=matrícula"), "Matrícula")

    def test_contacto_guarda_mensaje(self):
        r = self.client.post("/p/contactanos/", {"nombre": "Ana", "correo": "ana@example.com", "asunto": "Info",
                                                 "mensaje": "Hola"}, HTTP_HOST=HOST)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(MensajeContacto.objects.get().tipo, "contacto")

    def test_contacto_invalido(self):
        r = self.client.post("/p/contactanos/", {"nombre": "Ana", "correo": "no-es-correo", "asunto": "x",
                                                 "mensaje": "x"}, HTTP_HOST=HOST)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(MensajeContacto.objects.exists())

    def test_mesa_partes_exige_pdf_real(self):
        datos = {"nombre": "Ana", "dni": "12345678", "correo": "ana@example.com", "asunto": "Trámite",
                 "mensaje": "Adjunto"}
        falso = SimpleUploadedFile("a.pdf", b"no es pdf", content_type="application/pdf")
        r = self.client.post("/p/mesa-de-partes-virtual/", {**datos, "adjunto": falso}, HTTP_HOST=HOST)
        self.assertEqual(r.status_code, 400)
        bueno = SimpleUploadedFile("a.pdf", b"%PDF-1.4 hola", content_type="application/pdf")
        r = self.client.post("/p/mesa-de-partes-virtual/", {**datos, "adjunto": bueno}, HTTP_HOST=HOST)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(MensajeContacto.objects.get().tipo, "tramite")
        MensajeContacto.objects.get().adjunto.delete()

    def test_trampa_bots(self):
        r = self.client.post("/p/contactanos/", {"nombre": "Bot", "correo": "b@example.com", "asunto": "x",
                                                 "mensaje": "x", "sitio_web": "spam"}, HTTP_HOST=HOST)
        self.assertEqual(r.status_code, 400)

    def test_admin_en_dominio_del_portal(self):
        from django.contrib.auth import get_user_model

        admin = get_user_model().objects.create_superuser("jefe", "jefe@example.com", "clave-larga-123")
        self.client.force_login(admin)
        for url in ["/admin/", "/admin/portal/menuitem/", "/admin/portal/pagina/add/",
                    "/admin/portal/documento/", "/admin/portal/noticia/", "/admin/portal/cifra/",
                    "/admin/portal/configuracionsitio/1/change/"]:
            self.assertEqual(self.get(url).status_code, 200, url)

    def test_adjunto_solo_para_administradores(self):
        msg = MensajeContacto.objects.create(nombre="A", correo="a@example.com", asunto="x", mensaje="x")
        r = self.get(f"/admin/portal/mensajecontacto/{msg.pk}/adjunto/")
        self.assertEqual(r.status_code, 302)  # pide iniciar sesión

    def test_convenios_en_el_pie(self):
        r = self.get("/")
        self.assertContains(r, "Convenios con:")
        self.assertContains(r, "Consultorio Odontológico Hugo Montenegro")
        self.assertNotContains(r, "Miembro de")

    def test_enlaces_de_interes_nuevos(self):
        r = self.get("/")
        for t in ("SUNEDU", "DIFOID", "SINEACE", "DRE Cajamarca", "Biblioteca Nacional del Perú", "SERVIR",
                  "CONCYTEC", "ALICIA", "SCOPUS"):
            self.assertContains(r, f"<b>{t}</b>")

    def test_doble_menu_solo_en_portada(self):
        portada = self.get("/")
        self.assertContains(portada, 'id="barra-sup"')
        self.assertContains(portada, 'id="riel"')
        interior = self.get("/p/historia/")
        self.assertNotContains(interior, 'id="barra-sup"')
        self.assertContains(interior, 'id="riel"')

    def test_riel_con_originalidad_y_sin_buscar(self):
        import re

        html = self.get("/").content.decode()
        riel = re.search(r'<nav class="riel".*?</nav>', html, re.S).group(0)
        self.assertNotIn("data-abrir", riel)
        self.assertIn("<span>Originalidad</span>", riel)
        self.assertIn("originalidad.iesp-alfonsobarranteslingan.edu.pe", riel)
        self.assertNotIn("<span>Buscar</span>", riel)
        self.assertIn("<span>Inicio</span>", riel)
        self.assertIn("<span>Revista</span>", riel)

    def test_migracion_actualiza_portal_ya_cargado(self):
        import importlib

        from django.apps import apps as registro

        from .models import ConfiguracionSitio, EnlaceInteres

        mig = importlib.import_module("apps.portal.migrations.0004_convenios_enlaces_y_barra_superior")
        EnlaceInteres.objects.filter(titulo__in=["SUNEDU", "SCOPUS"]).delete()
        ConfiguracionSitio.objects.filter(pk=1).update(miembro_de="MINEDU, UGEL San Miguel")
        MenuItem.objects.filter(ubicacion="superior").update(icono="")
        mig.aplicar(registro, None)
        mig.aplicar(registro, None)  # idempotente
        self.assertEqual(EnlaceInteres.objects.filter(titulo="SUNEDU").count(), 1)
        self.assertEqual(EnlaceInteres.objects.filter(titulo="CONCYTEC").count(), 1)
        self.assertIn("PNP San Miguel", ConfiguracionSitio.actual().miembro_de)
        self.assertEqual(MenuItem.objects.get(ubicacion="superior", titulo="Revista").icono, "revista")

    def test_menu_pedido_0812(self):
        principal = MenuItem.objects.filter(ubicacion="principal", visible=True)
        self.assertFalse(principal.filter(titulo="Noticias", padre=None).exists())
        self.assertTrue(principal.filter(titulo="Noticias", padre__titulo="De interés").exists())
        entorno = principal.filter(padre__titulo="Entorno virtual").order_by("orden")
        self.assertEqual([i.titulo for i in entorno],
                         ["Plataforma EVA", "Mesa de partes virtual", "Biblioteca virtual"])
        self.assertEqual(
            list(MenuItem.objects.filter(ubicacion="superior", padre__titulo="Intranet")
                 .order_by("orden").values_list("titulo", flat=True)),
            ["Estudiantes", "Docentes", "Administrativos"],
        )
        r = self.get("/")
        self.assertContains(r, "btn-contacto")
        self.assertNotContains(r, "apps-panel")
        self.assertNotContains(r, "btn-originalidad")
        self.assertNotContains(r, 'class="flotantes"')  # a la derecha ya no hay botones

    def test_enlaces_solo_en_inicio_y_sin_menu_lateral(self):
        self.assertContains(self.get("/"), "cinta-pista")
        interior = self.get("/p/directorio/")
        self.assertNotContains(interior, "cinta-pista")
        self.assertNotContains(interior, 'class="lateral"')
        self.assertNotContains(self.get("/noticias/"), "cinta-pista")
        self.assertContains(self.get("/p/intranet-docentes/"), "se habilitará pronto")

    def test_migracion_0812_es_idempotente(self):
        import importlib

        from django.apps import apps as registro

        mig = importlib.import_module("apps.portal.migrations.0005_menu_pedido_0812")
        n = MenuItem.objects.count()
        mig.aplicar(registro, None)
        self.assertEqual(MenuItem.objects.count(), n)

    def test_directorio_administrable(self):
        from .models import GrupoDirectorio, Persona

        grupo = GrupoDirectorio.objects.create(nombre="Consejo estudiantil", orden=9)
        Persona.objects.create(nombre="Ana Prueba", cargo="Delegada", grupo=grupo, resena="Reseña breve")
        r = self.get("/p/directorio/")
        self.assertContains(r, "Consejo estudiantil")
        self.assertContains(r, "Avatar de Ana Prueba")
        self.assertContains(r, "Reseña breve")
        self.assertNotContains(r, "Personal administrativo")  # grupo sin personas no se muestra
        self.assertNotContains(r, "Descripción de Directorio")

    def test_admin_directorio(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_superuser("j", "j@example.com", "clave-larga-123"))
        for url in ["/admin/portal/persona/", "/admin/portal/persona/add/", "/admin/portal/grupodirectorio/"]:
            self.assertEqual(self.get(url).status_code, 200, url)

    def _admin(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_superuser("m", "m@example.com", "clave-larga-123"))

    def _png(self, nombre="foto.png"):
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (40, 30), "blue").save(buf, "PNG")
        return SimpleUploadedFile(nombre, buf.getvalue(), content_type="image/png")

    def _post(self, **datos):
        return self.client.post("/admin/portal/medios/", datos, HTTP_HOST=HOST, follow=True)

    def test_medios_pantalla_y_subida(self):
        from .models import Acceso, FotoGaleria

        self._admin()
        r = self.get("/admin/portal/medios/")
        for texto in ("Video y foto de portada", "Accesos bajo el video", "Galería de instalaciones",
                      "Imagen de cabecera de cada página", "Logos de enlaces de interés"):
            self.assertContains(r, texto)
        from . import medios

        videos = {e["clave"].split(":")[2] for s in medios.secciones() for e in s["espacios"] if e["es_video"]}
        self.assertEqual(videos, {"video", "mensaje_video"})
        acceso = Acceso.objects.first()
        self._post(accion="subir", clave=f"acceso:{acceso.pk}:imagen", archivo=self._png(), seccion="accesos")
        acceso.refresh_from_db()
        self.assertTrue(acceso.imagen)
        self.assertContains(self.get("/"), acceso.imagen.url)
        self._post(accion="quitar", clave=f"acceso:{acceso.pk}:imagen")
        acceso.refresh_from_db()
        self.assertFalse(acceso.imagen)
        n = FotoGaleria.objects.count()
        self._post(accion="nueva", titulo="Patio nuevo", archivo=self._png())
        self.assertEqual(FotoGaleria.objects.count(), n + 1)
        self.assertContains(self.get("/"), "Patio nuevo")
        self._post(accion="ocultar", pk=FotoGaleria.objects.get(titulo="Patio nuevo").pk)
        self.assertNotContains(self.get("/"), "Patio nuevo")

    def test_medios_rechaza_archivos_y_campos_no_permitidos(self):
        from .models import Acceso, Diapositiva, Pagina

        self._admin()
        acceso, slide = Acceso.objects.first(), Diapositiva.objects.first()
        falso = SimpleUploadedFile("x.png", b"no soy imagen", content_type="image/png")
        r = self._post(accion="subir", clave=f"acceso:{acceso.pk}:imagen", archivo=falso)
        self.assertEqual([m.level_tag for m in r.context["messages"]], ["error"])
        acceso.refresh_from_db()
        self.assertFalse(acceso.imagen)
        grande = SimpleUploadedFile("v.mp4", b"0" * (15 * 1024 * 1024 + 1), content_type="video/mp4")
        r = self._post(accion="subir", clave=f"diapositiva:{slide.pk}:video", archivo=grande)
        self.assertContains(r, "no debe superar los 15 MB")
        pagina = Pagina.objects.first()
        r = self._post(accion="quitar", clave=f"pagina:{pagina.pk}:titulo")
        self.assertContains(r, "Ese espacio no existe")

    def test_medios_exige_permiso(self):
        r = self.get("/admin/portal/medios/")
        self.assertEqual(r.status_code, 302)
        from django.contrib.auth import get_user_model

        u = get_user_model().objects.create_user("p", "p@example.com", "clave-larga-123", is_staff=True)
        self.client.force_login(u)
        self.assertEqual(self.get("/admin/portal/medios/").status_code, 403)

    def test_cabecera_con_foto(self):
        from .models import Pagina

        self._admin()
        pag = Pagina.objects.get(slug="historia")
        self._post(accion="subir", clave=f"pagina:{pag.pk}:portada", archivo=self._png())
        self.assertContains(self.get("/p/historia/"), "pcab-foto")

    def test_rieles_sin_accesos_repetidos(self):
        import re

        html = self.get("/").content.decode()
        izq = re.search(r'<nav class="riel" .*?</nav>', html, re.S).group(0)
        der = re.search(r'<nav class="riel-der".*?</nav>', html, re.S).group(0)
        etiquetas = lambda nav: set(re.findall(r"<span>([^<]+)</span>", nav))
        self.assertEqual(etiquetas(der), {"Mesa de partes virtual", "Plataforma EVA"})
        self.assertFalse(etiquetas(izq) & etiquetas(der))
