from __future__ import annotations

import logging
from uuid import UUID

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views import View

from apps.documents.models import Document
from apps.documents.services import can_manage_document
from apps.redaccion.exceptions import AssistantError
from apps.redaccion.citations import CITATION_KINDS, build_apa_reference
from apps.redaccion.models import FragmentKind
from apps.redaccion.services import (
    MODES_BY_KIND,
    AssistantPolicy,
    WritingAssistantService,
    min_fragment_words,
    review_fragments,
    word_diff,
)
from apps.reports.models import AnalysisReport
from apps.reports.views import ReportDetailView

logger = logging.getLogger(__name__)


class WritingAssistantView(LoginRequiredMixin, View):
    """Lista los fragmentos marcados del informe y permite pedir sugerencias."""

    template_name = "redaccion/asistente.html"

    def _load(self, request: HttpRequest, pk: UUID) -> tuple[Document, AnalysisReport]:
        try:
            document = ReportDetailView._get_allowed_document(document_id=pk, user=request.user)
        except Document.DoesNotExist as exc:
            raise Http404("Documento no encontrado.") from exc
        report = AnalysisReport.objects.filter(document=document).first()
        if report is None:
            raise Http404("El documento todavía no tiene reporte.")
        return document, report

    def _summary(self, request, document, report):
        try:
            usage = WritingAssistantService.summarize(user=request.user, document=document)
        except AssistantError as exc:
            return self._render(request, document, report, error=str(exc))
        except Exception:
            logger.exception("Asistente de redacción: error al resumir. document_id=%s", document.id)
            return self._render(
                request, document, report, error="No se pudo generar el resumen. Inténtalo de nuevo."
            )
        return self._render(request, document, report, summary=usage.response)

    def _batch(self, request, document, report):
        try:
            offset = int(request.POST.get("offset") or 0)
        except ValueError:
            offset = 0
        try:
            outcome = WritingAssistantService.request_batch(
                user=request.user,
                document=document,
                report=report,
                mode=request.POST.get("mode", ""),
                offset=offset,
            )
        except AssistantError as exc:
            return self._render(request, document, report, error=str(exc))
        except Exception:
            logger.exception("Asistente de redacción: error en lote. document_id=%s", document.id)
            return self._render(
                request, document, report, error="No se pudieron generar las sugerencias. Inténtalo de nuevo."
            )
        return self._render(
            request, document, report, results=outcome["results"], batch=outcome, mode=request.POST.get("mode", "")
        )

    def _render(self, request, document, report, *, result=None, error="", summary=None, results=None, batch=None, mode=""):
        allowance = AssistantPolicy.allowance(request.user)
        fragments, omitted = review_fragments(report)
        results = dict(results or {})
        if result:
            results[result["ref"]] = result
        for fragment in fragments:
            fragment.result = results.get(fragment.ref)
        similarity = [f for f in fragments if f.kind == "SIMILARITY"]
        ai = [f for f in fragments if f.kind == "AI"]
        return render(
            request,
            self.template_name,
            {
                "document": document,
                "report": report,
                "allowance": allowance,
                "similarity_fragments": similarity,
                "ai_fragments": ai,
                "batch": batch,
                "batch_mode": mode or "PARAPHRASE_STANDARD",
                "modes": [(m.value, m.label) for m in MODES_BY_KIND[FragmentKind.SIMILARITY]],
                "total_fragments": len(fragments),
                "omitted_fragments": omitted,
                "min_fragment_words": min_fragment_words(),
                "can_new_version": (
                    not document.is_voided
                    and not document.is_superseded
                    and can_manage_document(request.user, document)
                ),
                "summary": summary,
                "error": error,
            },
        )

    def get(self, request: HttpRequest, pk: UUID) -> HttpResponse:
        document, report = self._load(request, pk)
        return self._render(request, document, report)

    def post(self, request: HttpRequest, pk: UUID) -> HttpResponse:
        document, report = self._load(request, pk)
        if request.POST.get("action") == "summary":
            return self._summary(request, document, report)
        if request.POST.get("action") == "batch":
            return self._batch(request, document, report)
        ref = request.POST.get("fragment", "")
        mode = request.POST.get("mode", "")
        try:
            usage = WritingAssistantService.request(
                user=request.user, document=document, report=report, ref=ref, mode=mode
            )
        except AssistantError as exc:
            return self._render(request, document, report, error=str(exc))
        except Exception:
            logger.exception("Asistente de redacción: error inesperado. document_id=%s", pk)
            return self._render(
                request, document, report, error="No se pudo generar la sugerencia. Inténtalo de nuevo."
            )

        response = usage.response
        result = {
            "ref": usage.fragment_ref,
            "mode": usage.mode,
            "mode_label": usage.get_mode_display(),
            "original": usage.fragment_text,
            "answer": response,
            "diff": word_diff(usage.fragment_text, response["propuesta"]) if response.get("propuesta") else None,
        }
        # Cuenta actualizada tras registrar el uso.
        return self._render(request, document, report, result=result)


class CitationGeneratorView(LoginRequiredMixin, View):
    """Generador de referencias APA 7 (sin modelo de lenguaje: no consume consultas)."""

    template_name = "redaccion/citas.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        return render(request, self.template_name, {"kinds": CITATION_KINDS, "form": {}, "citation": None})

    def post(self, request: HttpRequest) -> HttpResponse:
        form = {key: request.POST.get(key, "").strip() for key in (
            "kind", "authors", "year", "title", "container", "publisher", "url", "accessed"
        )}
        citation = build_apa_reference(form)
        return render(
            request,
            self.template_name,
            {"kinds": CITATION_KINDS, "form": form, "citation": citation, "error": "" if citation else "Completa al menos el título."},
        )
