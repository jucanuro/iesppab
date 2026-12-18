from __future__ import annotations

from decimal import Decimal
from unittest import mock

from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User, UserRole
from apps.core.models import Institution
from apps.documents.models import Document, DocumentKind, DocumentStatus
from apps.redaccion import llm
from apps.redaccion.exceptions import AssistantProviderError
from apps.redaccion.llm import LlmAnswer
from apps.redaccion.models import (
    AssistantConfig,
    AssistantMode,
    AssistantRolePolicy,
    AssistantUsage,
    UsageStatus,
)
from apps.redaccion.prompts import SYSTEM_PROMPT, build_prompt
from apps.redaccion.services import build_citation, word_diff
from apps.reports.models import (
    AnalysisReport,
    FindingType,
    ReportRiskLevel,
    ReportSource,
    SourceType,
)

TEXTO = "La metodologia aplicada fue cuantitativa y descriptiva en toda la investigacion."
RESPUESTA = {
    "explicacion": "Coincide con una fuente.",
    "propuesta": "La investigación siguió un enfoque cuantitativo (Pérez, 2020).",
    "terminos_clave": ["cuantitativo"],
    "sugerencias": ["Cita la fuente."],
}


class LlmJsonTests(SimpleTestCase):
    def test_parse_json_con_texto_alrededor(self):
        self.assertEqual(llm.parse_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_parse_json_invalido(self):
        with self.assertRaises(AssistantProviderError):
            llm.parse_json("no es json")


class PromptTests(SimpleTestCase):
    def test_prompt_prohibe_evadir_y_no_menciona_porcentajes_objetivo(self):
        self.assertIn("Nunca ayudes a ocultar", SYSTEM_PROMPT)
        prompt = build_prompt(kind="AI", mode=AssistantMode.GUIDANCE, fragment="texto")
        self.assertIn("No reescribas", prompt)


class DiffTests(SimpleTestCase):
    def test_resalta_palabras_cambiadas(self):
        diff = word_diff("el gato negro duerme", "el gato blanco duerme")
        self.assertTrue(any(p["changed"] and p["text"] == "negro" for p in diff["left"]))
        self.assertTrue(any(p["changed"] and p["text"] == "blanco" for p in diff["right"]))


class AsistenteTestCase(TestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name="Inst", slug="inst")
        self.student = User.objects.create_user(
            username="alumno", email="a@example.com", password="clave-segura-123",
            role=UserRole.STUDENT, institution=self.institution,
        )
        self.other = User.objects.create_user(
            username="otro", email="o@example.com", password="clave-segura-123",
            role=UserRole.STUDENT, institution=self.institution,
        )
        self.document = Document(
            institution=self.institution, owner=self.student, uploaded_by=self.student,
            title="Tesis", kind=DocumentKind.OTHER, original_filename="d.pdf",
            mime_type="application/pdf", file_size_bytes=10, sha256_hash="h",
            status=DocumentStatus.COMPLETED,
        )
        self.document.original_file.save("d.pdf", ContentFile(b"x"), save=False)
        self.document.save()
        self.report = AnalysisReport.objects.create(
            document=self.document, similarity_percent=Decimal("30"),
            risk_level=ReportRiskLevel.MEDIUM,
        )
        self.source = ReportSource.objects.create(
            report=self.report, source_type=SourceType.WEB, title="Metodología",
            url="https://example.com/a", domain="example.com", matched_percent=Decimal("30"),
        )
        self.finding = self.report.findings.create(
            source=self.source, finding_type=FindingType.SIMILARITY,
            start_offset=0, end_offset=len(TEXTO), text_excerpt=TEXTO,
            confidence_percent=Decimal("90"),
        )
        self.url = reverse("redaccion:asistente", args=[self.document.id])
        self.client.force_login(self.student)

    def activar(self):
        config = AssistantConfig.current()
        config.is_enabled = True
        config.save()

    def pedir(self, mode=AssistantMode.PARAPHRASE_STANDARD, ref=None):
        with mock.patch(
            "apps.redaccion.services.llm.ask_json",
            return_value=LlmAnswer(data=dict(RESPUESTA), provider="gemini", model="m"),
        ) as ask:
            response = self.client.post(
                self.url, {"fragment": ref or f"sim:{self.finding.id}", "mode": mode}
            )
        return response, ask

    def test_apagado_por_defecto(self):
        response, ask = self.pedir()
        self.assertContains(response, "no está activo")
        ask.assert_not_called()
        self.assertEqual(AssistantUsage.objects.count(), 0)

    def test_registra_uso_y_muestra_comparacion_con_cita(self):
        self.activar()
        response, _ = self.pedir()
        self.assertContains(response, "Cita sugerida")
        self.assertContains(response, "<mark")
        usage = AssistantUsage.objects.get()
        self.assertEqual(usage.user, self.student)
        self.assertEqual(usage.document, self.document)
        self.assertEqual(usage.fragment_text, TEXTO)
        self.assertEqual(usage.status, UsageStatus.OK)

    def test_no_modifica_el_documento(self):
        self.activar()
        self.pedir()
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, DocumentStatus.COMPLETED)
        self.report.refresh_from_db()
        self.assertEqual(self.report.similarity_percent, Decimal("30.00"))

    def test_tope_mensual(self):
        self.activar()
        AssistantRolePolicy.objects.filter(profile="STUDENT").update(monthly_limit=1)
        self.pedir()
        response, ask = self.pedir()
        self.assertContains(response, "tope de consultas")
        ask.assert_not_called()
        self.assertEqual(AssistantUsage.objects.count(), 1)

    def test_rol_deshabilitado(self):
        self.activar()
        AssistantRolePolicy.objects.filter(profile="STUDENT").update(is_enabled=False)
        response, ask = self.pedir()
        self.assertContains(response, "no está habilitado")
        ask.assert_not_called()

    def test_ia_solo_orientacion_sin_reescribir(self):
        self.activar()
        finding = self.report.findings.create(
            finding_type=FindingType.AI_GENERATED, start_offset=0, end_offset=10,
            text_excerpt="Texto muy generico y vago", confidence_percent=Decimal("90"),
        )
        response, ask = self.pedir(mode=AssistantMode.PARAPHRASE_FLUENT, ref=f"ia:{finding.id}")
        self.assertContains(response, "no está disponible")
        ask.assert_not_called()
        response, _ = self.pedir(mode=AssistantMode.GUIDANCE, ref=f"ia:{finding.id}")
        usage = AssistantUsage.objects.get()
        self.assertEqual(usage.response["propuesta"], "")

    def test_error_del_proveedor_no_consume_cupo(self):
        self.activar()
        with mock.patch(
            "apps.redaccion.services.llm.ask_json", side_effect=AssistantProviderError("caído")
        ):
            response = self.client.post(
                self.url, {"fragment": f"sim:{self.finding.id}", "mode": AssistantMode.GUIDANCE}
            )
        self.assertContains(response, "caído")
        usage = AssistantUsage.objects.get()
        self.assertEqual(usage.status, UsageStatus.ERROR)
        self.assertEqual(
            AssistantUsage.objects.filter(status=UsageStatus.OK).count(), 0
        )

    def test_otro_alumno_no_accede(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_fragmento_inventado_se_rechaza(self):
        self.activar()
        response, ask = self.pedir(ref="sim:00000000-0000-0000-0000-000000000000")
        self.assertContains(response, "ya no está en el reporte")
        ask.assert_not_called()

    def test_pagina_y_enlace_desde_el_reporte(self):
        self.activar()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        detail = self.client.get(reverse("reports:detail", args=[self.document.id]))
        self.assertContains(detail, self.url)

    def test_cita_web_pide_verificar(self):
        citation = build_citation(self.source)
        self.assertIn("example.com", citation["reference"])
        self.assertIn("Verifica", citation["note"])


class CitasTests(SimpleTestCase):
    def test_referencia_libro_apa(self):
        from apps.redaccion.citations import build_apa_reference

        ref = build_apa_reference(
            {"kind": "libro", "authors": "Pérez Gómez, Ana María\nLuna, Juan", "year": "2020",
             "title": "Metodología de la investigación", "publisher": "Editorial Andina"}
        )
        self.assertEqual(
            ref["text"],
            "Pérez Gómez, A. M. y Luna, J. (2020). Metodología de la investigación. Editorial Andina.",
        )
        self.assertEqual(ref["in_text"], "(Pérez Gómez y Luna, 2020)")
        self.assertTrue(ref["parts"][2][1])  # título en cursiva

    def test_sin_titulo_no_genera(self):
        from apps.redaccion.citations import build_apa_reference

        self.assertIsNone(build_apa_reference({"kind": "web", "title": " "}))

    def test_sin_anio_usa_sf(self):
        from apps.redaccion.citations import build_apa_reference

        ref = build_apa_reference({"kind": "web", "title": "Guía", "url": "https://a.pe"})
        self.assertIn("(s. f.)", ref["text"])


class ResumenTests(AsistenteTestCase):
    def test_resumen_registra_uso(self):
        from apps.documents.models import DocumentText

        DocumentText.objects.create(
            document=self.document, content="Texto del trabajo. " * 40, word_count=160, character_count=760
        )
        self.activar()
        data = {"resumen": "Resumen.", "ideas_principales": ["Idea"], "vacios": ["Vacío"]}
        with mock.patch(
            "apps.redaccion.services.llm.ask_json",
            return_value=LlmAnswer(data=data, provider="gemini", model="m"),
        ):
            response = self.client.post(self.url, {"action": "summary"})
        self.assertContains(response, "Resumen.")
        usage = AssistantUsage.objects.get()
        self.assertEqual(usage.mode, AssistantMode.SUMMARY)
        self.assertEqual(usage.response["vacios"], ["Vacío"])

    def test_resumen_sin_texto(self):
        self.activar()
        response = self.client.post(self.url, {"action": "summary"})
        self.assertContains(response, "no tiene texto suficiente")

    def test_pagina_de_citas(self):
        response = self.client.post(
            reverse("redaccion:citas"), {"kind": "web", "title": "Guía", "year": "2021"}
        )
        self.assertContains(response, "(Guía, 2021)")


class UbicacionTests(SimpleTestCase):
    TEXTO = (
        "OBJETIVOS\n\nPrimer párrafo de objetivos con bastante texto para ser un párrafo.\n\n"
        "Segundo párrafo de objetivos con más texto todavía.\n\n"
        "2. Desarrollo\n\nPárrafo del desarrollo que habla de la metodología aplicada."
    )

    def test_detecta_seccion_y_parrafo(self):
        from apps.redaccion.location import describe, locate, split_blocks

        blocks = split_blocks(self.TEXTO)
        loc = locate(blocks, self.TEXTO.index("metodología"))
        self.assertEqual(loc["section"], "2. Desarrollo")
        self.assertEqual(loc["paragraph_in_section"], 1)
        self.assertEqual(loc["paragraph"], 3)
        loc2 = locate(blocks, self.TEXTO.index("Segundo"))
        self.assertEqual(loc2["section"], "OBJETIVOS")
        self.assertEqual(loc2["paragraph_in_section"], 2)
        self.assertIn("Sección «OBJETIVOS», párrafo 2", describe(loc2))

    def test_oracion_larga_no_es_titulo(self):
        from apps.redaccion.location import looks_like_heading

        self.assertFalse(looks_like_heading("Esta es una oración completa que termina con punto."))


class VersionMejoradaTests(AsistenteTestCase):
    def test_muestra_formulario_de_nueva_version(self):
        response = self.client.get(self.url)
        self.assertContains(response, reverse("documents:new-version", args=[self.document.id]))
        self.assertContains(response, "Subir versión mejorada")

    def test_no_se_ofrece_si_esta_anulado_o_reemplazado(self):
        Document.objects.filter(pk=self.document.pk).update(is_superseded=True)
        response = self.client.get(self.url)
        self.assertNotContains(response, "Subir versión mejorada")


class SugerenciaDebajoTests(AsistenteTestCase):
    def test_sugerencia_bajo_el_fragmento_con_boton_copiar(self):
        self.activar()
        response, _ = self.pedir()
        self.assertContains(response, "Tu texto actual")
        self.assertContains(response, "Texto sugerido")
        self.assertContains(response, 'class="copy-btn')
        self.assertContains(response, "La investigación siguió un enfoque cuantitativo")
        # El resultado va dentro de la tarjeta del fragmento, no en un bloque aparte arriba.
        self.assertEqual(response.content.decode().count('id="resultado"'), 1)

    def test_portada_no_es_seccion(self):
        from apps.redaccion.location import looks_like_heading

        self.assertFalse(looks_like_heading("GRADUANDO : BELLIDO LARA, Vilma Nérida SECCIÓN : MAESTRÍA"))
        self.assertTrue(looks_like_heading("OBJETIVOS"))
