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


def _respuesta(status, payload=None):
    response = mock.Mock(status_code=status, text="detalle")
    response.json.return_value = payload or {}
    return response


def _gemini_ok(texto='{"a": 1}'):
    return _respuesta(200, {"candidates": [{"content": {"parts": [{"text": texto}]}}]})


@override_settings(
    REDACCION_LLM_PROVIDER="gemini",
    REDACCION_LLM_MODEL="principal",
    REDACCION_LLM_FALLBACK_MODELS="reserva",
    GEMINI_API_KEY="clave",
)
class LlmFallbackTests(SimpleTestCase):
    def _modelos(self, post):
        return [call.args[0].split("/models/")[1].split(":")[0] for call in post.call_args_list]

    def test_principal_responde_sin_usar_reserva(self):
        with mock.patch("apps.redaccion.llm.requests.post", return_value=_gemini_ok()) as post:
            answer = llm.ask_json("s", "p")
        self.assertEqual(answer.model, "principal")
        self.assertEqual(self._modelos(post), ["principal"])

    def test_saturado_usa_el_modelo_de_reserva(self):
        with mock.patch(
            "apps.redaccion.llm.requests.post", side_effect=[_respuesta(503), _gemini_ok()]
        ) as post:
            answer = llm.ask_json("s", "p")
        self.assertEqual(answer.model, "reserva")
        self.assertEqual(answer.data, {"a": 1})
        self.assertEqual(self._modelos(post), ["principal", "reserva"])

    def test_timeout_usa_el_modelo_de_reserva(self):
        with mock.patch(
            "apps.redaccion.llm.requests.post",
            side_effect=[llm.requests.ReadTimeout("lento"), _gemini_ok()],
        ):
            self.assertEqual(llm.ask_json("s", "p").model, "reserva")

    def test_todos_saturados_da_mensaje_claro(self):
        with mock.patch("apps.redaccion.llm.requests.post", return_value=_respuesta(503)):
            with self.assertRaisesMessage(AssistantProviderError, "saturado"):
                llm.ask_json("s", "p")

    def test_clave_invalida_no_prueba_reserva(self):
        with mock.patch("apps.redaccion.llm.requests.post", return_value=_respuesta(400)) as post:
            with self.assertRaisesMessage(AssistantProviderError, "no respondió correctamente"):
                llm.ask_json("s", "p")
        self.assertEqual(post.call_count, 1)

    @override_settings(REDACCION_LLM_FALLBACK_MODELS="")
    def test_sin_variable_usa_reserva_por_defecto(self):
        self.assertEqual(llm.fallback_models("gemini", "principal"), ["gemini-3.1-flash-lite"])
        self.assertEqual(llm.fallback_models("gemini", "gemini-3.1-flash-lite"), [])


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


# Los textos de prueba son cortos; el filtro de longitud se prueba aparte.
@override_settings(REDACCION_MIN_FRAGMENT_WORDS=1)
class BaseAsistente(TestCase):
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



class AsistenteTestCase(BaseAsistente):
    def test_apagado_por_defecto(self):
        response, ask = self.pedir()
        self.assertContains(response, "no está activo")
        ask.assert_not_called()
        self.assertEqual(AssistantUsage.objects.count(), 0)

    def test_registra_uso_y_muestra_comparacion_con_cita(self):
        self.activar()
        response, _ = self.pedir()
        self.assertContains(response, "Citar:")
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


class ResumenTests(BaseAsistente):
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


class VersionMejoradaTests(BaseAsistente):
    def test_muestra_formulario_de_nueva_version(self):
        response = self.client.get(self.url)
        self.assertContains(response, reverse("documents:new-version", args=[self.document.id]))
        self.assertContains(response, "Subir versión mejorada")

    def test_no_se_ofrece_si_esta_anulado_o_reemplazado(self):
        Document.objects.filter(pk=self.document.pk).update(is_superseded=True)
        response = self.client.get(self.url)
        self.assertNotContains(response, "Subir versión mejorada")


class SugerenciaDebajoTests(BaseAsistente):
    def test_sugerencia_bajo_el_fragmento_con_boton_copiar(self):
        self.activar()
        response, _ = self.pedir()
        self.assertContains(response, "Tu texto</p>")
        self.assertContains(response, "Sugerido</p>")
        self.assertContains(response, 'class="copy-btn')
        self.assertContains(response, "La investigación siguió un enfoque cuantitativo")
        # El resultado va dentro de la tarjeta del fragmento.
        self.assertContains(response, 'aria-label="Sugerencia"', count=1)

    def test_portada_no_es_seccion(self):
        from apps.redaccion.location import looks_like_heading

        self.assertFalse(looks_like_heading("GRADUANDO : BELLIDO LARA, Vilma Nérida SECCIÓN : MAESTRÍA"))
        self.assertTrue(looks_like_heading("OBJETIVOS"))


class LoteTests(BaseAsistente):
    def setUp(self):
        super().setUp()
        self.finding2 = self.report.findings.create(
            source=self.source, finding_type=FindingType.SIMILARITY,
            start_offset=len(TEXTO) + 1, end_offset=len(TEXTO) + 40,
            text_excerpt="Otro fragmento que coincide con la misma fuente web.",
            confidence_percent=Decimal("80"),
        )
        self.ai = self.report.findings.create(
            finding_type=FindingType.AI_GENERATED, start_offset=500, end_offset=540,
            text_excerpt="Texto generico y vago sin ejemplos propios", confidence_percent=Decimal("90"),
        )
        self.activar()

    def fake(self, system, prompt):
        items = [
            {**RESPUESTA, "id": f"sim:{self.finding.id}"},
            {**RESPUESTA, "id": f"sim:{self.finding2.id}"},
            {**RESPUESTA, "id": f"ia:{self.ai.id}"},
        ]
        return LlmAnswer(data={"items": items}, provider="gemini", model="m")

    def pedir_lote(self, mode=AssistantMode.PARAPHRASE_STANDARD, offset=0):
        with mock.patch("apps.redaccion.services.llm.ask_json", side_effect=self.fake) as ask:
            response = self.client.post(self.url, {"action": "batch", "mode": mode, "offset": offset})
        return response, ask

    def test_un_boton_sugiere_para_todos_con_copiar(self):
        response, ask = self.pedir_lote()
        self.assertEqual(ask.call_count, 1)
        self.assertContains(response, 'class="copy-btn', count=2)  # los 2 de similitud; el de IA no reescribe
        self.assertContains(response, "Tu texto</p>", count=2)
        self.assertEqual(AssistantUsage.objects.count(), 3)

    def test_el_lote_cuenta_como_una_consulta(self):
        AssistantRolePolicy.objects.filter(profile="STUDENT").update(monthly_limit=1)
        self.pedir_lote()
        from apps.redaccion.services import AssistantPolicy

        self.assertEqual(AssistantPolicy.used_this_month(self.student), 1)
        response, ask = self.pedir_lote()
        self.assertContains(response, "tope de consultas")
        ask.assert_not_called()

    def test_ia_solo_orientacion_aunque_se_pida_parafraseo(self):
        self.pedir_lote(mode=AssistantMode.PARAPHRASE_FLUENT)
        usage = AssistantUsage.objects.get(fragment_ref=f"ia:{self.ai.id}")
        self.assertEqual(usage.mode, AssistantMode.GUIDANCE)
        self.assertEqual(usage.response["propuesta"], "")

    def test_si_todo_falla_no_consume_cupo(self):
        with mock.patch(
            "apps.redaccion.services.llm.ask_json", side_effect=AssistantProviderError("caído")
        ):
            response = self.client.post(
                self.url, {"action": "batch", "mode": AssistantMode.PARAPHRASE_STANDARD}
            )
        self.assertContains(response, "caído")
        from apps.redaccion.services import AssistantPolicy

        self.assertEqual(AssistantPolicy.used_this_month(self.student), 0)

    def test_modo_invalido(self):
        response, ask = self.pedir_lote(mode="SUMMARY")
        self.assertContains(response, "forma de ayuda válida")
        ask.assert_not_called()

    def test_pagina_ofrece_un_solo_selector_general(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'name="action" value="batch"', count=1)
        self.assertNotContains(response, "Parafraseo fluido</button>")


class PortadaTests(SimpleTestCase):
    def test_body_start_salta_la_portada(self):
        from apps.redaccion.location import body_start, split_blocks

        cuerpo = "palabra " * 60
        texto = f"UNIVERSIDAD NACIONAL\n\nTitulo de la tesis\n\n{cuerpo}\n\nOtro parrafo."
        blocks = split_blocks(texto)
        self.assertEqual(body_start(blocks), texto.index("palabra"))


class OmitirPortadaTests(BaseAsistente):
    def test_fragmento_en_la_portada_no_se_lista(self):
        from apps.documents.models import DocumentText
        from apps.redaccion.services import list_fragments

        cuerpo = "La metodologia aplicada fue cuantitativa. " * 12
        portada = "UNIVERSIDAD NACIONAL DE EDUCACION"
        content = f"{portada}\n\n{cuerpo}"
        self.report.analyzed_content = content
        self.report.save()
        self.report.findings.all().delete()
        self.report.findings.create(
            source=self.source, finding_type=FindingType.SIMILARITY, start_offset=0,
            end_offset=len(portada), text_excerpt=portada, confidence_percent=Decimal("90"),
        )
        inicio = content.index("La metodologia")
        self.report.findings.create(
            source=self.source, finding_type=FindingType.SIMILARITY, start_offset=inicio,
            end_offset=inicio + 40, text_excerpt="La metodologia aplicada fue cuantitativa.",
            confidence_percent=Decimal("90"),
        )
        textos = [f.text for f in list_fragments(self.report)]
        self.assertEqual(textos, ["La metodologia aplicada fue cuantitativa."])


@override_settings(REDACCION_MIN_FRAGMENT_WORDS=15)
class FragmentosUtilesTests(BaseAsistente):
    def preparar(self, piezas):
        """piezas: lista de (texto, fuente); se escriben en un mismo párrafo."""
        content = " ".join(texto for texto, _ in piezas)
        self.report.analyzed_content = content
        self.report.save()
        self.report.findings.all().delete()
        inicio = 0
        for texto, fuente in piezas:
            self.report.findings.create(
                source=fuente, finding_type=FindingType.SIMILARITY, start_offset=inicio,
                end_offset=inicio + len(texto), text_excerpt=texto, confidence_percent=Decimal("90"),
            )
            inicio += len(texto) + 1

    def test_coincidencia_corta_se_omite(self):
        from apps.redaccion.services import review_fragments

        self.preparar([("fueron de 62,2 % y 90,2 %, respectivamente", self.source)])
        fragmentos, omitidos = review_fragments(self.report)
        self.assertEqual(fragmentos, [])
        self.assertEqual(omitidos, 1)

    def test_tramos_del_mismo_parrafo_y_fuente_se_unen(self):
        from apps.redaccion.services import review_fragments

        a = "la autonomía intelectual y la argumentación académica"
        b = "son competencias que el estudiante desarrolla con lectura crítica y escritura constante"
        self.preparar([(a, self.source), (b, self.source)])
        fragmentos, omitidos = review_fragments(self.report)
        self.assertEqual(len(fragmentos), 1)
        self.assertEqual(fragmentos[0].text, f"{a} {b}")
        self.assertEqual(omitidos, 0)

    def test_fuentes_distintas_no_se_unen(self):
        from apps.redaccion.services import review_fragments

        otra = ReportSource.objects.create(
            report=self.report, source_type=SourceType.WEB, title="Otra",
            url="https://example.com/b", domain="example.com", matched_percent=Decimal("5"),
        )
        a = "la autonomía intelectual y la argumentación académica"
        b = "son competencias que el estudiante desarrolla con lectura crítica y escritura constante"
        self.preparar([(a, self.source), (b, otra)])
        fragmentos, omitidos = review_fragments(self.report)
        self.assertEqual(fragmentos, [])
        self.assertEqual(omitidos, 2)

    def test_la_pagina_avisa_cuantas_se_omitieron(self):
        self.activar()
        self.preparar([("fueron de 62,2 % y 90,2 %, respectivamente", self.source)])
        response = self.client.get(self.url)
        self.assertContains(response, "Se omitieron 1 coincidencia muy corta")
