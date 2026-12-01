from __future__ import annotations

import io
import shutil
import tempfile

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from docx import Document as DocxDocument

from apps.accounts.models import User, UserRole
from apps.core.models import Institution
from apps.documents.extractors import (
    DocumentTextExtractor,
    is_damaged_text,
    normalize_pdf_pages,
    read_pdf_pages,
    rejoin_split_words,
)
from apps.documents.models import Document, DocumentKind, DocumentText

DOCX_MIME = DocumentTextExtractor.DOCX_MIME


def build_docx_bytes(paragraphs: list[str]) -> bytes:
    docx = DocxDocument()

    for paragraph in paragraphs:
        docx.add_paragraph(paragraph)

    buffer = io.BytesIO()
    docx.save(buffer)
    return buffer.getvalue()


class DocxDocumentTestMixin:
    """
    Crea un `Document` DOCX real (archivo en un MEDIA_ROOT temporal) para
    probar la extracción y el pipeline sobre lo que produce python-docx.
    """

    def setUp(self) -> None:
        super().setUp()
        self._media_root = tempfile.mkdtemp()
        self._media_override = override_settings(MEDIA_ROOT=self._media_root)
        self._media_override.enable()

        self.institution = Institution.objects.create(
            name="Instituto de prueba",
            slug=f"instituto-docx-{type(self).__name__.lower()}",
        )
        self.student = User.objects.create_user(
            username=f"alumno-docx-{type(self).__name__.lower()}",
            email=f"alumno-docx-{type(self).__name__.lower()}@example.com",
            password="clave-segura-123",
            role=UserRole.STUDENT,
            institution=self.institution,
        )

    def tearDown(self) -> None:
        self._media_override.disable()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().tearDown()

    def make_docx_document(self, paragraphs: list[str]) -> Document:
        payload = build_docx_bytes(paragraphs)
        document = Document(
            institution=self.institution,
            owner=self.student,
            uploaded_by=self.student,
            title="Tesis DOCX",
            kind=DocumentKind.OTHER,
            original_filename="tesis.docx",
            mime_type=DOCX_MIME,
            file_size_bytes=len(payload),
            sha256_hash=f"hash-docx-{len(paragraphs)}-{len(payload)}",
        )
        document.original_file.save("tesis.docx", ContentFile(payload), save=False)
        document.save()
        return document


class DocxParagraphSeparationTests(DocxDocumentTestMixin, TestCase):
    """
    Cada párrafo de Word debe quedar separado por "\\n\\n": el filtro, la
    detección de IA y la búsqueda web parten por párrafos. Con "\\n" todo
    el DOCX era un solo bloque (tesis Mantilla: 0 % de similitud web).
    """

    PARAGRAPHS = [
        "Primer párrafo del documento con suficiente texto para contar.",
        "Segundo párrafo del documento, también con texto suficiente.",
        "Tercer párrafo del documento que cierra la prueba de extracción.",
    ]

    def test_docx_paragraphs_are_separated_by_a_blank_line(self) -> None:
        document = self.make_docx_document(self.PARAGRAPHS)

        result = DocumentTextExtractor().extract(document=document)

        self.assertEqual(result.content, "\n\n".join(self.PARAGRAPHS))

    def test_empty_docx_paragraphs_do_not_leave_extra_blank_lines(self) -> None:
        document = self.make_docx_document(
            [self.PARAGRAPHS[0], "", "   ", self.PARAGRAPHS[1], self.PARAGRAPHS[2]],
        )

        result = DocumentTextExtractor().extract(document=document)

        self.assertNotIn("\n\n\n", result.content)
        self.assertEqual(len(result.content.split("\n\n")), 3)


class PdfTextNormalizationTests(TestCase):
    """
    `normalize_pdf_pages` reconstruye párrafos a partir de las líneas
    visuales que devuelve pypdf (una entrada por página).
    """

    HEADER = "Instituto de Educación Superior Pedagógico Público ABL"

    def _page(self, number: int, body: str) -> str:
        return f"{self.HEADER} \n{body}\n{number} "

    def test_lines_of_a_paragraph_are_joined_and_hyphens_removed(self) -> None:
        page = (
            "       El juego simbólico favorece la expresión oral de los niños \n"
            "porque les permite ensayar roles y negociar significados con sus \n"
            "pares en situaciones cotidianas del aula, según la investi-\n"
            "gación revisada en este capítulo. \n"
            "       Además, la docente cumple un rol mediador clave."
        )

        text = normalize_pdf_pages([page])

        self.assertEqual(
            text.split("\n\n"),
            [
                "El juego simbólico favorece la expresión oral de los niños porque les "
                "permite ensayar roles y negociar significados con sus pares en "
                "situaciones cotidianas del aula, según la investigación revisada en "
                "este capítulo.",
                "Además, la docente cumple un rol mediador clave.",
            ],
        )

    def test_page_numbers_and_running_headers_are_removed(self) -> None:
        topics = ["la lectura", "la escritura", "el cálculo", "la oralidad", "el arte", "la ciencia"]
        pages = [
            self._page(
                number,
                f"En esta página se describe {topic} como parte del trabajo docente \n"
                f"cotidiano en el aula, y se explica {topic} con ejemplos concretos \n"
                "de la práctica pedagógica que se observó durante el periodo escolar.",
            )
            for number, topic in zip(range(10, 16), topics)
        ]

        text = normalize_pdf_pages(pages)

        self.assertNotIn(self.HEADER, text)
        self.assertNotRegex(text, r"(?m)^\s*1[0-5]\s*$")
        self.assertIn("trabajo docente cotidiano en el aula", text)

    def test_paragraph_continuing_on_next_page_is_joined(self) -> None:
        pages = [
            self._page(n, body)
            for n, body in enumerate(
                [
                    "Los resultados muestran que la estrategia aplicada mejoró el\n"
                    "nivel de comprensión lectora de los estudiantes del grupo",
                    "experimental frente al grupo de control en todas las dimensiones.",
                    "Texto de relleno de la tercera página con una oración completa.",
                    "Texto de relleno de la cuarta página con una oración completa.",
                ],
                start=20,
            )
        ]

        text = normalize_pdf_pages(pages)

        self.assertIn("estudiantes del grupo experimental frente al grupo", text)

    def test_heading_leads_its_section_and_short_lines_stay_together(self) -> None:
        page = (
            "Dedicatoria \n"
            "A mis padres, por su apoyo incondicional durante todos estos años de \n"
            "estudio y por enseñarme el valor del esfuerzo y la constancia diaria. \n"
            "\n"
            "Índice \n"
            "1. Introducción ........................ 5 \n"
            "2. Marco teórico ....................... 9 \n"
            "3. Metodología ......................... 21 "
        )

        blocks = normalize_pdf_pages([page]).split("\n\n")

        self.assertTrue(blocks[0].startswith("Dedicatoria\nA mis padres, por su apoyo"))
        self.assertEqual(blocks[1].split("\n")[0], "Índice")
        self.assertEqual(len(blocks[1].split("\n")), 4)

    def test_numbered_items_start_new_blocks(self) -> None:
        page = (
            "Los objetivos específicos de la investigación son los siguientes y se \n"
            "detallan a continuación en el orden en que fueron evaluados. \n"
            "1. Identificar el nivel de expresión oral antes de la intervención. \n"
            "2. Identificar el nivel de expresión oral después de la intervención."
        )

        text = normalize_pdf_pages([page])

        self.assertIn("\n1. Identificar", text.replace("\n\n", "\n"))
        self.assertIn("\n2. Identificar", text)


def _pdf_bytes(*, split_words: bool, sentence: str, repeat: int = 8) -> bytes:
    """
    PDF sintético con reportlab. Con `split_words` cada palabra es un
    fragmento de texto aparte (con un pequeño desnivel vertical), como hace
    Google Docs: pypdf lo lee como una palabra por línea. Sin él, se dibuja
    cada línea entera, como un PDF normal.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    words = ((sentence + " ") * repeat).split()
    y, x, line = 800, 60, []

    def flush() -> None:
        if line and not split_words:
            pdf.drawString(60, y, " ".join(line))
        line.clear()

    for index, word in enumerate(words):
        width = pdf.stringWidth(word + " ", "Helvetica", 11)
        if x + width > 530:
            flush()
            x, y = 60, y - 16
        if split_words:
            pdf.drawString(x, y + (2 if index % 2 else -2), word)
        else:
            line.append(word)
        x += width

    flush()
    pdf.save()
    return buffer.getvalue()


class PdfSplitWordsRecoveryTests(TestCase):
    SENTENCE = (
        "La depresión durante la adolescencia constituye una problemática "
        "relevante, ya que puede afectar diferentes áreas de la vida cotidiana."
    )

    def test_word_per_line_pdf_is_rebuilt_into_prose(self) -> None:
        pdf = _pdf_bytes(split_words=True, sentence=self.SENTENCE)

        pages = read_pdf_pages(io.BytesIO(pdf))
        text = normalize_pdf_pages(pages)
        lines = [line for line in text.split("\n") if line.strip()]

        self.assertIn("La depresión durante la adolescencia", text)
        self.assertGreater(max(len(line.split()) for line in lines), 10)
        self.assertEqual(len(text.split()), len((self.SENTENCE + " ").split()) * 8)

    def test_normal_pdf_is_left_untouched(self) -> None:
        pdf = _pdf_bytes(split_words=False, sentence=self.SENTENCE)

        from pypdf import PdfReader

        expected = [page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages]

        self.assertEqual(read_pdf_pages(io.BytesIO(pdf)), expected)

    def test_layout_extraction_is_used_when_it_keeps_every_word(self) -> None:
        from apps.documents.extractors import _recover_split_page

        class Page:
            def extract_text(self, extraction_mode=None):
                return "      Una   frase   con   varias   palabras   juntas.\n      Otra   linea   igual   de   larga   aqui." if extraction_mode == "layout" else ""

        raw = "Una\nfrase\ncon\nvarias\npalabras\njuntas.\nOtra\nlinea\nigual\nde\nlarga\naqui."
        text = _recover_split_page(Page(), raw)

        self.assertEqual(
            text.split("\n"),
            ["Una frase con varias palabras juntas.", "Otra linea igual de larga aqui."],
        )

    def test_real_double_breaks_survive_the_fallback(self) -> None:
        from apps.documents.extractors import _join_split_lines

        self.assertEqual(
            _join_split_lines("Uno\ndos\ntres\n\nCuatro\ncinco"),
            "Uno dos tres\n\nCuatro cinco",
        )


class DamagedStoredTextRepairTests(TestCase):
    """`repair_if_damaged` es lo que usa Reanalizar antes de analizar."""

    SENTENCE = PdfSplitWordsRecoveryTests.SENTENCE
    DAMAGED = "\n".join((SENTENCE * 3).split())

    def setUp(self) -> None:
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        institution = Institution.objects.create(name="IESPP")
        owner = User.objects.create_user(
            username="alumno", password="x", institution=institution,
            role=UserRole.STUDENT,
        )
        self.document = Document(
            institution=institution, owner=owner, uploaded_by=owner,
            title="Proyecto", kind=DocumentKind.OTHER,
            original_filename="p.pdf", mime_type="application/pdf",
            file_size_bytes=1, sha256_hash="h",
        )
        self.extractor = DocumentTextExtractor()

    def _store(self, content: str, *, pdf: bytes | None) -> DocumentText:
        with override_settings(MEDIA_ROOT=self.media):
            if pdf is not None:
                self.document.original_file.save("p.pdf", ContentFile(pdf), save=False)
            self.document.save()
        return DocumentText.objects.create(
            document=self.document, content=content,
            word_count=len(content.split()), character_count=len(content),
        )

    def test_damaged_text_is_rebuilt_from_pdf(self) -> None:
        pdf = _pdf_bytes(split_words=True, sentence=self.SENTENCE)
        stored = self._store(self.DAMAGED, pdf=pdf)
        self.assertTrue(is_damaged_text(stored.content))

        with override_settings(MEDIA_ROOT=self.media):
            text, state = self.extractor.repair_if_damaged(self.document, stored)

        self.assertEqual(state, "reparado")
        self.assertGreater(text.word_count, 0)
        self.assertFalse(is_damaged_text(text.content))
        stored.refresh_from_db()
        self.assertFalse(is_damaged_text(stored.content))

    def test_healthy_text_is_not_touched(self) -> None:
        healthy = "\n\n".join([self.SENTENCE] * 8)
        stored = self._store(healthy, pdf=_pdf_bytes(split_words=True, sentence=self.SENTENCE))

        text, state = self.extractor.repair_if_damaged(self.document, stored)

        self.assertEqual(state, "sano")
        stored.refresh_from_db()
        self.assertEqual(stored.content, healthy)

    def test_damaged_text_without_file_does_not_fail(self) -> None:
        stored = self._store(self.DAMAGED, pdf=None)

        text, state = self.extractor.repair_if_damaged(self.document, stored)

        self.assertEqual(state, "danado")
        self.assertEqual(text.content, self.DAMAGED)

    def test_repair_is_idempotent(self) -> None:
        stored = self._store(self.DAMAGED, pdf=_pdf_bytes(split_words=True, sentence=self.SENTENCE))
        with override_settings(MEDIA_ROOT=self.media):
            first, _ = self.extractor.repair_if_damaged(self.document, stored)
            second, state = self.extractor.repair_if_damaged(self.document, first)
        self.assertEqual(state, "sano")
        self.assertEqual(first.content, second.content)


class DocxTableExtractionTests(DocxDocumentTestMixin, TestCase):
    """
    Las tablas van en su lugar del cuerpo (no al final) y una celda
    combinada se escribe una sola vez.
    """

    INTRO = "Párrafo que presenta la tabla con suficiente texto para la prueba."
    OUTRO = "Párrafo posterior a la tabla que cierra el documento de prueba."

    def _make_document(self, build_table) -> Document:
        docx = DocxDocument()
        docx.add_paragraph(self.INTRO)
        build_table(docx)
        docx.add_paragraph(self.OUTRO)
        buffer = io.BytesIO()
        docx.save(buffer)
        payload = buffer.getvalue()

        document = Document(
            institution=self.institution,
            owner=self.student,
            uploaded_by=self.student,
            title="Tesis con tabla",
            kind=DocumentKind.OTHER,
            original_filename="tabla.docx",
            mime_type=DOCX_MIME,
            file_size_bytes=len(payload),
            sha256_hash=f"hash-tabla-{len(payload)}",
        )
        document.original_file.save("tabla.docx", ContentFile(payload), save=False)
        document.save()
        return document

    def test_table_keeps_its_position_in_the_body(self) -> None:
        def build(docx) -> None:
            table = docx.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "Dimensión"
            table.cell(0, 1).text = "Indicador"
            table.cell(1, 0).text = "Lectura"
            table.cell(1, 1).text = "Comprensión"

        content = DocumentTextExtractor().extract(self._make_document(build)).content

        self.assertEqual(
            content.split("\n\n"),
            [self.INTRO, "Dimensión Indicador", "Lectura Comprensión", self.OUTRO],
        )

    def test_merged_cells_are_written_once(self) -> None:
        def build(docx) -> None:
            table = docx.add_table(rows=3, cols=3)
            # Fila 0: título combinado en las tres columnas.
            table.cell(0, 0).merge(table.cell(0, 2)).text = "Variable de estudio"
            # Columna 0, filas 1-2: dimensión combinada en vertical.
            table.cell(1, 0).merge(table.cell(2, 0)).text = "Comprensión lectora"
            table.cell(1, 1).text = "Literal"
            table.cell(1, 2).text = "Ítems 1-5"
            table.cell(2, 1).text = "Inferencial"
            table.cell(2, 2).text = "Ítems 6-10"

        content = DocumentTextExtractor().extract(self._make_document(build)).content

        self.assertEqual(
            content.split("\n\n")[1:4],
            [
                "Variable de estudio",
                "Comprensión lectora Literal Ítems 1-5",
                "Inferencial Ítems 6-10",
            ],
        )
        self.assertEqual(content.count("Comprensión lectora"), 1)


class InboxTemplateTests(DocxDocumentTestMixin, TestCase):
    """La bandeja renderiza el modal de subida y la vista rápida por fila."""

    def test_bandeja_renderiza_modal_y_vista_rapida(self) -> None:
        from decimal import Decimal

        from django.urls import reverse

        from apps.reports.models import AnalysisReport

        document = self.make_docx_document(["Texto de prueba para la bandeja."])
        document.status = "COMPLETED"
        document.save(update_fields=["status"])
        AnalysisReport.objects.create(
            document=document,
            similarity_percent=Decimal("12.50"),
            ai_probability_percent=Decimal("45.00"),
        )
        # El formulario de subida se muestra al alumno vinculado con un docente.
        from apps.accounts.models import AdvisorLink

        teacher = User.objects.create_user(
            username="docente-bandeja",
            email="docente-bandeja@example.com",
            password="clave-segura-123",
            role=UserRole.TEACHER,
            institution=self.institution,
        )
        AdvisorLink.objects.create(student=self.student, advisor=teacher, course_name="Curso")

        self.client.force_login(self.student)
        response = self.client.get(reverse("documents:upload"))

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="documentUploadForm"', html)
        self.assertIn("Subir documento", html)
        self.assertNotIn('id="uploadBar"', html)
        self.assertIn(f'id="peek-{document.id}"', html)
        self.assertIn("Informe de similitud", html)
        self.assertIn("Valoración global", html)

    def test_bandeja_sin_reporte_deshabilita_acciones(self) -> None:
        from django.urls import reverse

        document = self.make_docx_document(["Otro texto."])
        self.client.force_login(self.student)
        html = self.client.get(reverse("documents:upload")).content.decode()

        self.assertIn(f'id="peek-{document.id}"', html)
        self.assertIn("Aún sin análisis", html)
        self.assertIn("Certificado no disponible", html)


class UnicodeNormalizationTests(TestCase):
    def setUp(self):
        from apps.documents.extractors import DocumentTextExtractor

        self.normalize = DocumentTextExtractor()._normalize_text

    def test_quita_caracteres_invisibles(self):
        self.assertEqual(self.normalize("in​ves­ti﻿gación"), "investigación")

    def test_quita_controles_pero_conserva_saltos(self):
        self.assertEqual(self.normalize("a\x07b\nc"), "ab\nc")

    def test_mapea_homoglifos_en_palabra_mixta(self):
        # "о" y "е" cirílicas dentro de una palabra latina
        self.assertEqual(self.normalize("prоyectо de tеsis"), "proyecto de tesis")

    def test_respeta_texto_cirilico_legitimo(self):
        self.assertEqual(self.normalize("Привет мир"), "Привет мир")

    def test_respeta_griego_legitimo(self):
        self.assertEqual(self.normalize("αλφα βήτα"), "αλφα βήτα")


class InboxWithoutLinkTests(DocxDocumentTestMixin, TestCase):
    def test_alumno_sin_vinculo_ve_el_campo_de_codigo_en_vez_del_formulario(self) -> None:
        from django.urls import reverse

        self.client.force_login(self.student)
        html = self.client.get(reverse("documents:upload")).content.decode()

        self.assertIn("Primero agrega el código de tu docente o asesor.", html)
        self.assertNotIn('id="documentUploadForm"', html)


class RejoinSplitWordsTests(TestCase):
    """Palabras partidas por un espacio interno en PDF ("co mprensión")."""

    BASE = (
        "La comprensión lectora está presente. Se debe evaluar y tomar en "
        "cuenta lo que implica comprender.\n\n"
    )

    def test_une_trozos_si_la_palabra_entera_esta_en_el_documento(self):
        text = self.BASE + (
            "La co mprensión es tá ligada; hay que eval uar, tomando en cuent a "
            "lo que comprende r exige (co mprensión)."
        )
        fixed = rejoin_split_words(text)
        self.assertIn(
            "La comprensión está ligada; hay que evaluar, tomando en cuenta "
            "lo que comprender exige (comprensión).",
            fixed,
        )

    def test_no_toca_espanol_correcto_ni_nombres(self):
        text = self.BASE + (
            "A sí mismo, si no hay medio ambiente sano, el medio importa. "
            "Instituto San Miguel. Así, el sino y el medioambiente."
        )
        fixed = rejoin_split_words(text)
        self.assertIn("A sí mismo, si no hay", fixed)
        self.assertIn("San Miguel", fixed)

    def test_no_une_sin_la_palabra_entera_ni_entre_lineas(self):
        text = "El tex to sigue.\nLa compren\nsión sigue."
        self.assertEqual(rejoin_split_words(text), text)

    def test_normalize_pdf_pages_repara_las_palabras(self):
        page = (
            "La comprensión lectora está clara. Aquí es tá presente en la co mprensión del texto.\n"
        )
        self.assertIn(
            "está presente en la comprensión", normalize_pdf_pages([page])
        )
