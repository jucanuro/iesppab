from __future__ import annotations

import logging
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    JsonResponse,
)
from django.shortcuts import redirect, render
from django.views import View

from apps.accounts.models import User
from apps.analysis.models import AnalysisJob, AnalysisJobStatus
from apps.certificates.models import Certificate
from apps.documents.models import Document, DocumentStatus
from apps.reports.models import (
    AnalysisReport,
    FindingType,
    ReportFinding,
    ReportSource,
)
from apps.reports.services import (
    COMMON_TEXT_SEGMENT,
    HighlightedDocumentPdfError,
    ReportSourceExclusionError,
    ReportSourceExclusionPermissionError,
    ReportSourceExclusionService,
    build_ai_report_pdf,
    build_highlighted_document_pdf,
    findings_in_paint_order,
    resolve_analyzed_content,
    resubmission_warning_sources,
    split_plain_text_around_common,
    split_similarity_around_exclusions,
)
from apps.reports.suggestions import build_improvement_suggestions
from apps.reports.ai_estimate import build_ai_estimate

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HighlightSegment:
    text: str
    finding_type: str | None
    confidence_percent: str | None


class ReportDetailView(LoginRequiredMixin, View):
    """
    Vista del reporte final del documento.

    Muestra:
    - Resumen del análisis.
    - Texto extraído con resaltados.
    - Fuentes detectadas.
    - Hallazgos de similitud e IA.
    - Certificado generado, si existe.
    """

    template_name = "reports/detail.html"

    def get(
        self,
        request: HttpRequest,
        pk: UUID,
        *args: Any,
        **kwargs: Any,
    ) -> HttpResponse:
        user = request.user

        try:
            document = self._get_allowed_document(
                document_id=pk,
                user=user,
            )

            report = self._get_report(document=document)

            certificate = None
            highlighted_segments: list[HighlightSegment] = []
            analysis_job = None

            if report:
                certificate = self._get_certificate(report=report)

                classifier_mode = report.ai_classifier_flagged_pieces is not None
                highlighted_segments = self._build_highlight_segments(
                    content=resolve_analyzed_content(report),
                    # Con el clasificador no se pinta la heurística.
                    findings=[
                        finding
                        for finding in report.findings.all()
                        if not (
                            classifier_mode
                            and finding.finding_type == FindingType.AI_GENERATED
                        )
                    ],
                    excluded_ranges=report.excluded_quote_ranges,
                    common_ranges=report.common_text_ranges,
                )
            else:
                analysis_job = self._get_latest_job(document=document)

            # "En progreso" cubre tanto el hueco entre encolar la tarea y que
            # el worker cree el AnalysisJob (ahí solo cambia Document.status a
            # QUEUED) como el trabajo ya corriendo. Un documento FAILED nunca
            # está en progreso aunque su job haya quedado huérfano en RUNNING
            # (worker muerto): así se muestra el botón para reanalizar.
            analysis_in_progress = document.status in {
                DocumentStatus.QUEUED,
                DocumentStatus.PROCESSING,
            } or (
                document.status != DocumentStatus.FAILED
                and analysis_job is not None
                and analysis_job.status
                in {
                    AnalysisJobStatus.PENDING,
                    AnalysisJobStatus.QUEUED,
                    AnalysisJobStatus.RUNNING,
                }
            )

            all_sources = list(report.sources.all()) if report else []

            # Con el clasificador, las piezas señaladas son las suyas; los
            # hallazgos de la heurística no se listan ni se pintan.
            ai_classifier_pieces = (
                report.ai_classifier_flagged_pieces if report else None
            )
            ai_findings = (
                report.findings.filter(finding_type=FindingType.AI_GENERATED)
                if report and ai_classifier_pieces is None
                else []
            )

            context = {
                "document": document,
                "report": report,
                "ai_estimate": build_ai_estimate(report) if report else None,
                "certificate": certificate,
                "highlighted_segments": highlighted_segments,
                "analysis_job": analysis_job,
                "analysis_in_progress": analysis_in_progress,
                "sources": [source for source in all_sources if not source.is_excluded],
                "excluded_sources": [
                    source for source in all_sources if source.is_excluded
                ],
                "resubmission_sources": resubmission_warning_sources(all_sources),
                "can_manage_sources": (
                    report is not None
                    and ReportSourceExclusionService.can_manage(user, document)
                ),
                "similarity_findings": report.findings.filter(
                    finding_type=FindingType.SIMILARITY,
                ) if report else [],
                "ai_findings": ai_findings,
                "ai_classifier_pieces": ai_classifier_pieces,
                # Con el clasificador la pestaña IA solo existe si hay piezas
                # señaladas o si el documento no fue evaluable (nota).
                "show_ai_tab": (
                    ai_classifier_pieces is None
                    or bool(ai_classifier_pieces)
                    or (report is not None and report.ai_not_evaluable is not None)
                ),
                "improvement_suggestions": (
                    build_improvement_suggestions(report) if report else []
                ),
            }

            return render(request, self.template_name, context)

        except PermissionDenied:
            logger.warning(
                "Permiso denegado al ver reporte. user_id=%s document_id=%s",
                user.id,
                pk,
                exc_info=True,
            )
            raise

        except Document.DoesNotExist as exc:
            raise Http404("Documento no encontrado.") from exc

    @staticmethod
    def _get_allowed_document(
        document_id: UUID,
        user: User,
    ) -> Document:
        queryset = Document.objects.select_related(
            "institution",
            "owner",
            "uploaded_by",
            "extracted_text",
        ).filter(id=document_id)

        if user.is_superuser or user.is_admin_role:
            if not user.is_superuser:
                if user.institution_id is None:
                    raise PermissionDenied(
                        "Tu usuario no tiene institución asignada."
                    )

                queryset = queryset.filter(institution=user.institution)

        else:
            # Anulado: solo lo ve el administrador.
            queryset = queryset.filter(
                Q(owner=user) | Q(uploaded_by=user),
                is_voided=False,
            )

        document = queryset.first()

        if document is None:
            raise Document.DoesNotExist

        return document

    def _get_report(
        self,
        document: Document,
    ) -> AnalysisReport | None:
        return (
            AnalysisReport.objects.select_related(
                "document",
                "analysis_job",
            )
            .prefetch_related(
                Prefetch(
                    "sources",
                    queryset=ReportSource.objects.select_related(
                        "excluded_by",
                    ).order_by(
                        "-matched_percent",
                    ),
                ),
                Prefetch(
                    "findings",
                    queryset=ReportFinding.objects.select_related(
                        "source",
                    ).order_by("start_offset"),
                ),
            )
            .filter(document=document)
            .first()
        )

    def _get_certificate(
        self,
        report: AnalysisReport,
    ) -> Certificate | None:
        return (
            Certificate.objects.filter(
                report=report,
                is_active=True,
            )
            .order_by("-created_at")
            .first()
        )

    def _get_latest_job(
        self,
        document: Document,
    ) -> AnalysisJob | None:
        return (
            AnalysisJob.objects.filter(document=document)
            .order_by("-created_at")
            .first()
        )

    def _build_highlight_segments(
        self,
        content: str,
        findings: list[ReportFinding],
        excluded_ranges: list[tuple[int, int]] | None = None,
        common_ranges: list[tuple[int, int]] | None = None,
    ) -> list[HighlightSegment]:
        """
        Convierte el texto plano en segmentos resaltables.

        Prioridad:
        - Similitud en rojo.
        - IA en azul.
        - Si se solapan, la similitud gana a la IA y, entre hallazgos del
          mismo tipo, el primero (`findings_in_paint_order`).
        - Las citas excluidas del % no se pintan como similitud.
        - El texto común, que tampoco suma al %, va en gris si ningún
          hallazgo lo cubre.
        """

        if not content:
            return []

        def plain(start: int, end: int) -> list[HighlightSegment]:
            return [
                HighlightSegment(
                    text=content[piece_start:piece_end],
                    finding_type=COMMON_TEXT_SEGMENT if common else None,
                    confidence_percent=None,
                )
                for piece_start, piece_end, common in split_plain_text_around_common(
                    start=start,
                    end=end,
                    common_ranges=common_ranges or [],
                )
            ]

        segments: list[HighlightSegment] = []
        cursor = 0

        for start, end, finding in findings_in_paint_order(findings, len(content)):
            if cursor < start:
                segments.extend(plain(cursor, start))

            if finding.finding_type == FindingType.SIMILARITY:
                pieces = split_similarity_around_exclusions(
                    start=start,
                    end=end,
                    excluded_ranges=excluded_ranges or [],
                )
            else:
                pieces = [(start, end, True)]

            for piece_start, piece_end, painted in pieces:
                segments.append(
                    HighlightSegment(
                        text=content[piece_start:piece_end],
                        finding_type=finding.finding_type if painted else None,
                        confidence_percent=(
                            str(finding.confidence_percent) if painted else None
                        ),
                    )
                )

            cursor = end

        if cursor < len(content):
            segments.extend(plain(cursor, len(content)))

        return segments


class _ReportSourceExclusionView(LoginRequiredMixin, View):
    """
    Base de excluir/restaurar fuente: la lógica y los permisos viven en
    `ReportSourceExclusionService`; aquí solo se traducen sus errores a un
    mensaje y se vuelve al reporte.
    """

    http_method_names = ["post"]

    def post(
        self,
        request: HttpRequest,
        pk: UUID,
        source_pk: UUID,
        *args: Any,
        **kwargs: Any,
    ) -> HttpResponse:
        service = ReportSourceExclusionService(requested_by=request.user)

        try:
            message = self.apply(service=service, document_id=pk, source_id=source_pk)

        except ReportSourceExclusionPermissionError as exc:
            logger.warning(
                "Permiso denegado al cambiar exclusión de fuente. user_id=%s "
                "document_id=%s source_id=%s",
                request.user.id,
                pk,
                source_pk,
            )
            raise PermissionDenied(str(exc)) from exc

        except ReportSourceExclusionError as exc:
            messages.error(request, str(exc))

        except Exception:
            logger.exception(
                "Error inesperado al cambiar exclusión de fuente. user_id=%s "
                "document_id=%s source_id=%s",
                request.user.id,
                pk,
                source_pk,
            )
            messages.error(
                request,
                "No se pudo recalcular el reporte. Inténtalo nuevamente.",
            )

        else:
            messages.success(request, message)

        return redirect("reports:detail", pk=pk)

    def apply(
        self,
        service: ReportSourceExclusionService,
        document_id: UUID,
        source_id: UUID,
    ) -> str:
        raise NotImplementedError


class ExcludeReportSourceView(_ReportSourceExclusionView):
    def apply(
        self,
        service: ReportSourceExclusionService,
        document_id: UUID,
        source_id: UUID,
    ) -> str:
        source = service.exclude(
            document_id=document_id,
            source_id=source_id,
            reason=self.request.POST.get("reason", ""),
        )

        return (
            f"Fuente «{source.title}» excluida. Similitud recalculada: "
            f"{source.report.similarity_percent}%."
        )


class RestoreReportSourceView(_ReportSourceExclusionView):
    def apply(
        self,
        service: ReportSourceExclusionService,
        document_id: UUID,
        source_id: UUID,
    ) -> str:
        source = service.restore(document_id=document_id, source_id=source_id)

        return (
            f"Fuente «{source.title}» restaurada. Similitud recalculada: "
            f"{source.report.similarity_percent}%."
        )


class ReportStatusView(LoginRequiredMixin, View):
    """
    Devuelve el estado del análisis de un documento en JSON, para que la
    página del reporte lo consulte por polling mientras el análisis está en
    curso (en vez de recargar la página entera cada pocos segundos).
    """

    _IN_PROGRESS = {
        DocumentStatus.QUEUED,
        DocumentStatus.PROCESSING,
    }

    def get(
        self,
        request: HttpRequest,
        pk: UUID,
        *args: Any,
        **kwargs: Any,
    ) -> JsonResponse:
        try:
            document = ReportDetailView._get_allowed_document(
                document_id=pk,
                user=request.user,
            )
        except PermissionDenied:
            return JsonResponse({"detail": "forbidden"}, status=403)
        except Document.DoesNotExist:
            raise Http404("Documento no encontrado.")

        return JsonResponse(
            {
                "status": document.status,
                "status_display": document.get_status_display(),
                "in_progress": document.status in self._IN_PROGRESS,
            }
        )


class ReportDownloadMixin(LoginRequiredMixin):
    """
    Permisos y carga comunes de las descargas de informes PDF (REQ-CER-07).

    Pueden descargar: el estudiante dueño del documento y el personal
    (admin, director, docente) de la institución del documento; el
    superusuario no tiene restricción. Cualquier otro caso es 403.
    """

    def _get_allowed_document(
        self,
        document_id: UUID,
        user: User,
    ) -> Document:
        document = (
            Document.objects.select_related(
                "institution",
                "owner",
                "uploaded_by",
                "extracted_text",
            )
            .filter(id=document_id)
            .first()
        )

        if document is None:
            raise Document.DoesNotExist

        if user.is_superuser:
            return document

        if document.is_voided and not user.is_admin_role:
            raise PermissionDenied("Este documento fue anulado.")

        if user.is_student_role:
            if document.owner_id != user.id:
                raise PermissionDenied("No tienes permiso para este documento.")

            return document

        if user.institution_id is None:
            raise PermissionDenied("Tu usuario no tiene institución asignada.")

        if document.institution_id != user.institution_id:
            raise PermissionDenied("No tienes permiso para este documento.")

        return document

    def _get_report(
        self,
        document: Document,
    ) -> AnalysisReport | None:
        return (
            AnalysisReport.objects.select_related(
                "document",
                "document__institution",
                "document__owner",
            )
            .prefetch_related(
                Prefetch(
                    "sources",
                    queryset=ReportSource.objects.select_related(
                        "excluded_by",
                    ).order_by(
                        "-matched_percent",
                    ),
                ),
                Prefetch(
                    "findings",
                    queryset=ReportFinding.objects.select_related(
                        "source",
                    ).order_by("start_offset"),
                ),
            )
            .filter(document=document)
            .first()
        )


REPORT_NOT_READY_MESSAGE = (
    "El informe aún no está disponible: el análisis del documento no ha "
    "terminado. Vuelve a intentarlo cuando el reporte esté completo."
)


class _ReportPdfDownloadView(ReportDownloadMixin, View):
    """
    Descarga de un informe PDF generado al vuelo desde el reporte (no se
    guarda en disco). Las subclases indican qué PDF y cómo se llama.
    """

    filename_prefix = ""
    log_label = ""

    def build_pdf(self, report: AnalysisReport) -> bytes:
        raise NotImplementedError

    def get(
        self,
        request: HttpRequest,
        pk: UUID,
        *args: Any,
        **kwargs: Any,
    ) -> HttpResponse:
        user = request.user

        try:
            document = self._get_allowed_document(
                document_id=pk,
                user=user,
            )

            report = self._get_report(document=document)

            # REQ-CER-10: sin reporte final de un documento completado no se
            # genera el PDF; se explica el motivo en la página del reporte.
            if (
                report is None
                or not report.is_final
                or document.status != DocumentStatus.COMPLETED
            ):
                messages.error(request, REPORT_NOT_READY_MESSAGE)
                return redirect("reports:detail", pk=pk)

            pdf_content = self.build_pdf(report)

            return FileResponse(
                BytesIO(pdf_content),
                as_attachment=True,
                filename=f"{self.filename_prefix}-{document.id}.pdf",
                content_type="application/pdf",
            )

        except PermissionDenied:
            logger.warning(
                "Permiso denegado al descargar %s. user_id=%s document_id=%s",
                self.log_label,
                user.id,
                pk,
                exc_info=True,
            )
            raise

        except Document.DoesNotExist as exc:
            raise Http404("Documento no encontrado.") from exc

        except HighlightedDocumentPdfError as exc:
            messages.error(request, str(exc))
            return redirect("reports:detail", pk=pk)


class DownloadHighlightedDocumentView(_ReportPdfDownloadView):
    """
    Descarga el informe de similitud en PDF (texto del documento con los
    hallazgos de similitud resaltados). No reemplaza al certificado.
    """

    filename_prefix = "informe-originalidad"
    log_label = "documento señalado"

    def build_pdf(self, report: AnalysisReport) -> bytes:
        return build_highlighted_document_pdf(report=report)


class DownloadAiReportView(_ReportPdfDownloadView):
    """
    Descarga el informe de IA estimada en PDF (REQ-CER-05).
    """

    filename_prefix = "informe-ia"
    log_label = "informe de IA"

    def build_pdf(self, report: AnalysisReport) -> bytes:
        return build_ai_report_pdf(report=report)
