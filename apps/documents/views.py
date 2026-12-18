from __future__ import annotations

import logging
from typing import Any, cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.models import AdvisorLink, User, UserRole
from apps.documents.exceptions import AuthorizationError, DocumentUploadError
from apps.documents.models import (
    AuthorizationStatus,
    Document,
    DocumentKind,
    DocumentStatus,
)
from apps.documents.services import (
    DocumentUploadDTO,
    DocumentUploadService,
    DocumentVoidService,
    can_manage_document,
    SubmissionAuthorizationService,
    SubmissionPolicy,
    can_decide_authorizations,
)

DOCUMENTS_PER_PAGE = 10
DOCUMENTS_PER_PAGE_CHOICES = (10, 25, 50, 100)

# Filtro «Estado» de la bandeja. Por defecto se ven solo los trabajos
# vigentes (última versión, no anulados); el administrador tiene además
# vistas de seguimiento.
STATUS_FILTER_LABELS = {
    DocumentStatus.UPLOADED: "Sin analizar",
    DocumentStatus.QUEUED: "En cola",
    DocumentStatus.PROCESSING: "Analizando",
    DocumentStatus.COMPLETED: "Analizado",
    DocumentStatus.FAILED: "Falló el análisis",
}
FILTER_WITH_VERSIONS = "CON_VERSIONES"
FILTER_VOIDED = "ANULADOS"
FILTER_SUPERSEDED = "VERSIONES_ANTERIORES"
FILTER_EVERYTHING = "TODO"
ADMIN_FILTERS = (
    (FILTER_VOIDED, "Anulados"),
    (FILTER_SUPERSEDED, "Versiones anteriores"),
    (FILTER_EVERYTHING, "Todo (incluye anulados y versiones)"),
)

logger = logging.getLogger(__name__)


class DocumentUploadView(LoginRequiredMixin, TemplateView):
    """
    Dashboard privado de documentos.

    GET:
        Muestra bandeja de documentos y panel de carga.

    POST:
        Procesa carga segura sin forms.py.
    """

    template_name = "documents/upload.html"
    login_url = reverse_lazy("accounts:login")

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        user = cast(User, self.request.user)

        scoped_documents = self._scoped_documents(user)
        filtered_documents = self._apply_filters(scoped_documents)

        page_size = self._page_size()
        paginator = Paginator(filtered_documents, page_size)
        page = paginator.get_page(self.request.GET.get("page"))

        active_filters = {
            "estado": self.request.GET.get("estado", "").strip(),
            "tipo": self.request.GET.get("tipo", "").strip(),
            "q": self.request.GET.get("q", "").strip(),
        }

        context["document_kinds"] = DocumentKind.choices
        context["students"] = self._get_available_students(user)
        context["advisors"] = self._get_available_advisors(user)
        context["student_links"] = (
            list(
                AdvisorLink.objects.select_related("advisor").filter(
                    student=user,
                    is_active=True,
                    advisor__is_active=True,
                )
            )
            if user.is_student_role
            else []
        )
        context["requires_authorization"] = (
            SubmissionPolicy.requires_authorization(user)
        )
        context["submission_quota"] = SubmissionPolicy.quota(user)

        context["recent_documents"] = page
        context["page_obj"] = page
        context["paginator"] = paginator
        context["documents_total"] = paginator.count
        context["has_any_documents"] = scoped_documents.exists()

        context["status_choices"] = [
            *STATUS_FILTER_LABELS.items(),
            (FILTER_WITH_VERSIONS, "Con varias versiones"),
        ]
        context["admin_status_choices"] = (
            ADMIN_FILTERS if self._sees_everything(user) else ()
        )
        self._attach_version_history(page.object_list)
        context["kind_choices"] = DocumentKind.choices
        context["active_filters"] = active_filters
        context["has_active_filters"] = any(active_filters.values())
        context["filter_querystring"] = self._filter_querystring()

        context["page_size"] = page_size
        context["page_size_choices"] = DOCUMENTS_PER_PAGE_CHOICES

        return context

    def post(
        self,
        request: HttpRequest,
        *args: Any,
        **kwargs: Any,
    ) -> HttpResponse:
        user = cast(User, request.user)

        try:
            uploaded_file = request.FILES.get("document_file")

            if uploaded_file is None:
                messages.error(request, "Debes seleccionar un archivo PDF o DOCX.")
                return redirect("documents:upload")

            dto = DocumentUploadDTO(
                title=request.POST.get("title", ""),
                kind=request.POST.get("kind", ""),
                course_name=request.POST.get("course_name", ""),
                academic_period=request.POST.get("academic_period", ""),
                owner_id=request.POST.get("owner_id") or None,
                advisor_id=request.POST.get("advisor_id") or None,
                uploaded_file=uploaded_file,
                link_id=request.POST.get("link_id") or None,
            )

            service = DocumentUploadService(uploaded_by=user)
            document = service.execute(dto)

            if document.authorization_status == AuthorizationStatus.PENDING:
                advisor_name = (
                    document.advisor.get_full_name().strip()
                    or document.advisor.username
                )
                messages.success(
                    request,
                    f"El documento '{document.title}' se registró y quedó "
                    f"pendiente de autorización de {advisor_name}. Se "
                    "analizará automáticamente cuando lo autorice.",
                )
            else:
                messages.success(
                    request,
                    f"El documento '{document.title}' fue enviado correctamente.",
                )

            return redirect("documents:upload")

        except PermissionDenied as exc:
            logger.warning(
                "Permiso denegado al cargar documento. user_id=%s",
                user.id,
                exc_info=True,
            )
            return HttpResponseForbidden(str(exc))

        except ValidationError as exc:
            logger.warning(
                "Validación fallida al cargar documento. user_id=%s",
                user.id,
                exc_info=True,
            )
            messages.error(request, self._format_validation_error(exc))
            return redirect("documents:upload")

        except DocumentUploadError as exc:
            logger.warning(
                "Error de carga de documento. user_id=%s",
                user.id,
                exc_info=True,
            )
            messages.error(request, str(exc))
            return redirect("documents:upload")

        except Exception:
            logger.exception(
                "Error inesperado en DocumentUploadView. user_id=%s",
                user.id,
            )
            messages.error(
                request,
                "Ocurrió un error inesperado. Intenta nuevamente.",
            )
            return redirect("documents:upload")

    def _get_available_students(self, user: User) -> list[User]:
        if user.is_student_role:
            return []

        students = User.objects.select_related("institution").filter(
            role=UserRole.STUDENT,
            is_active=True,
        )

        if not user.is_superuser:
            students = students.filter(institution_id=user.institution_id)

        return [user, *students.order_by("first_name", "last_name", "username")]

    def _get_available_advisors(self, user: User) -> list[User]:
        advisors = User.objects.select_related("institution").filter(
            role__in=[UserRole.TEACHER, UserRole.DIRECTOR],
            is_active=True,
        )

        if not user.is_superuser:
            advisors = advisors.filter(institution_id=user.institution_id)

        return list(advisors.order_by("first_name", "last_name", "username"))

    def _scoped_documents(self, user: User):
        """Documentos visibles para el usuario, sin filtros de la UI."""
        documents = Document.objects.select_related(
            "institution",
            "owner",
            "uploaded_by",
            "report",
            "report__certificate",
            "voided_by",
        )

        if user.is_superuser or user.is_admin_role:
            if not user.is_superuser:
                documents = documents.filter(institution=user.institution)
        else:
            # Lo anulado desaparece para alumnos, docentes y directores.
            documents = documents.filter(
                Q(owner=user) | Q(uploaded_by=user) | Q(advisor=user),
                is_voided=False,
            )

        return documents.order_by("-created_at")

    @staticmethod
    def _sees_everything(user: User) -> bool:
        return bool(user.is_superuser or user.is_admin_role)

    def _apply_filters(self, documents):
        """Aplica los filtros de la bandeja (estado, tipo, búsqueda)."""
        estado = self.request.GET.get("estado", "").strip()
        admin = self._sees_everything(cast(User, self.request.user))

        if admin and estado == FILTER_VOIDED:
            documents = documents.filter(is_voided=True)
        elif admin and estado == FILTER_SUPERSEDED:
            documents = documents.filter(is_voided=False, is_superseded=True)
        elif admin and estado == FILTER_EVERYTHING:
            pass
        else:
            # Vigentes: la última versión de cada trabajo, sin anulados.
            documents = documents.filter(is_voided=False, is_superseded=False)

            if estado in DocumentStatus.values:
                documents = documents.filter(status=estado)
            elif estado == FILTER_WITH_VERSIONS:
                documents = documents.filter(version_number__gt=1)

        tipo = self.request.GET.get("tipo", "").strip()
        if tipo in DocumentKind.values:
            documents = documents.filter(kind=tipo)

        query = self.request.GET.get("q", "").strip()
        if query:
            documents = documents.filter(
                Q(title__icontains=query)
                | Q(owner__first_name__icontains=query)
                | Q(owner__last_name__icontains=query)
                | Q(owner__username__icontains=query)
                | Q(owner__email__icontains=query)
            )

        return documents

    def _attach_version_history(self, documents) -> None:
        """
        Pone en cada documento de la página `version_history`: todas las
        versiones de su trabajo (con su reporte), en una sola consulta.
        Alumnos y docentes no ven las versiones anuladas.
        """
        documents = list(documents)
        work_ids = {document.work_root_id for document in documents}

        if not work_ids:
            return

        versions = Document.objects.select_related("report").filter(
            Q(pk__in=work_ids) | Q(work_id__in=work_ids)
        )

        if not self._sees_everything(cast(User, self.request.user)):
            versions = versions.filter(is_voided=False)

        by_work: dict[Any, list[Document]] = {}
        for version in versions.order_by("version_number", "created_at"):
            by_work.setdefault(version.work_root_id, []).append(version)

        user = cast(User, self.request.user)

        for document in documents:
            history = by_work.get(document.work_root_id, [])
            document.version_history = history if len(history) > 1 else []
            # Permisos de las acciones del menú ⋯ de la fila.
            document.can_void = DocumentVoidService.can_void(user, document)
            document.can_restore = DocumentVoidService.can_restore(user, document)
            document.can_new_version = (
                not document.is_voided
                and not document.is_superseded
                and can_manage_document(user, document)
            )

    def _page_size(self) -> int:
        """Documentos por página (`?por_pagina=`), 10 por defecto."""
        raw_value = self.request.GET.get("por_pagina", "").strip()

        try:
            value = int(raw_value)
        except ValueError:
            return DOCUMENTS_PER_PAGE

        return value if value in DOCUMENTS_PER_PAGE_CHOICES else DOCUMENTS_PER_PAGE

    def _filter_querystring(self) -> str:
        """Querystring de los filtros activos (sin `page`), con `&` inicial."""
        params = self.request.GET.copy()
        params.pop("page", None)
        encoded = params.urlencode()
        return f"&{encoded}" if encoded else ""

    def _format_validation_error(self, error: ValidationError) -> str:
        if hasattr(error, "message_dict"):
            first_errors = next(iter(error.message_dict.values()), [])
            if first_errors:
                return str(first_errors[0])

        if hasattr(error, "messages") and error.messages:
            return str(error.messages[0])

        return "Los datos enviados no son válidos."


class _AuthorizationAccessMixin(LoginRequiredMixin):
    """Solo docentes, directores y administradores deciden envíos."""

    login_url = reverse_lazy("accounts:login")

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if request.user.is_authenticated and not can_decide_authorizations(
            cast(User, request.user)
        ):
            return HttpResponseForbidden(
                "No tienes permisos para autorizar envíos."
            )

        return super().dispatch(request, *args, **kwargs)


class AuthorizationInboxView(_AuthorizationAccessMixin, TemplateView):
    """
    Bandeja de solicitudes de autorización: envíos de alumnos que esperan la
    decisión del asesor (o del admin), más las últimas decisiones propias.
    """

    template_name = "documents/authorizations.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        service = SubmissionAuthorizationService(cast(User, self.request.user))

        context["pending_documents"] = list(service.pending_documents())
        context["recent_decisions"] = list(service.recent_decisions())

        return context


class AuthorizationDecisionView(_AuthorizationAccessMixin, View):
    """
    POST con ``decision``: ``approve``, ``approve_validate`` (validar como
    egresado y autorizar) o ``reject`` (con ``note`` opcional).
    """

    def post(self, request: HttpRequest, pk: Any, *args: Any, **kwargs: Any) -> HttpResponse:
        user = cast(User, request.user)
        service = SubmissionAuthorizationService(user)
        decision = request.POST.get("decision", "")

        try:
            if decision in ("approve", "approve_validate"):
                document = service.approve(
                    pk,
                    validate_alumni=decision == "approve_validate",
                )
                if decision == "approve_validate":
                    messages.success(
                        request,
                        f"Validaste a {document.owner} como egresado y "
                        f"autorizaste «{document.title}». El análisis ya "
                        "está en cola; sus próximos envíos no necesitarán "
                        "autorización.",
                    )
                else:
                    messages.success(
                        request,
                        f"Autorizaste «{document.title}». El análisis ya "
                        "está en cola.",
                    )

            elif decision == "reject":
                document = service.reject(pk, note=request.POST.get("note", ""))
                messages.success(
                    request,
                    f"Rechazaste el análisis de «{document.title}».",
                )

            else:
                messages.error(request, "Acción no válida.")

        except PermissionDenied as exc:
            logger.warning(
                "Permiso denegado al decidir envío. user_id=%s doc_id=%s",
                user.id,
                pk,
                exc_info=True,
            )
            return HttpResponseForbidden(str(exc))

        except AuthorizationError as exc:
            messages.error(request, str(exc))

        return redirect("documents:authorizations")


class MarkAlumniView(_AuthorizationAccessMixin, View):
    """Marca a un alumno como egresado validado (asesor o admin)."""

    def post(self, request: HttpRequest, pk: Any, *args: Any, **kwargs: Any) -> HttpResponse:
        user = cast(User, request.user)

        try:
            student = SubmissionAuthorizationService(user).mark_alumni(pk)
        except PermissionDenied as exc:
            logger.warning(
                "Permiso denegado al marcar egresado. user_id=%s student_id=%s",
                user.id,
                pk,
                exc_info=True,
            )
            return HttpResponseForbidden(str(exc))

        quota = SubmissionPolicy.quota(student)
        limit_text = (
            f" (máximo {quota.limit} envíos)" if quota.limit is not None else ""
        )
        messages.success(
            request,
            f"{student} quedó marcado como egresado: desde ahora usa sus "
            f"envíos libres sin autorización{limit_text}.",
        )

        if request.POST.get("next") == "my-students":
            return redirect("accounts:pending-students")
        return redirect("documents:authorizations")


class _DocumentActionView(LoginRequiredMixin, View):
    """POST sobre un documento de la bandeja; vuelve a la bandeja."""

    login_url = reverse_lazy("accounts:login")

    def post(self, request: HttpRequest, pk: Any, *args: Any, **kwargs: Any) -> HttpResponse:
        user = cast(User, request.user)

        try:
            self.apply(request, user, pk)
        except PermissionDenied as exc:
            logger.warning(
                "Permiso denegado en acción de documento. user_id=%s doc_id=%s",
                user.id,
                pk,
                exc_info=True,
            )
            return HttpResponseForbidden(str(exc))
        except ValidationError as exc:
            messages.error(request, DocumentUploadView()._format_validation_error(exc))
        except DocumentUploadError as exc:
            messages.error(request, str(exc))

        next_url = request.POST.get("next", "")
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect("documents:upload")

    def apply(self, request: HttpRequest, user: User, pk: Any) -> None:
        raise NotImplementedError


class DocumentVoidView(_DocumentActionView):
    """Anula un documento (motivo obligatorio)."""

    def apply(self, request: HttpRequest, user: User, pk: Any) -> None:
        document = DocumentVoidService(user).void(
            pk,
            reason=request.POST.get("reason", ""),
        )
        messages.success(
            request,
            f"Anulaste «{document.title}». Ya no aparece en la bandeja; "
            "queda registrado quién lo anuló y por qué.",
        )


class DocumentRestoreView(_DocumentActionView):
    """Restaura un documento anulado (solo administrador)."""

    def apply(self, request: HttpRequest, user: User, pk: Any) -> None:
        document = DocumentVoidService(user).restore(pk)
        messages.success(request, f"Restauraste «{document.title}».")


class DocumentNewVersionView(_DocumentActionView):
    """Sube una versión nueva del mismo trabajo."""

    def apply(self, request: HttpRequest, user: User, pk: Any) -> None:
        document = DocumentUploadService(uploaded_by=user).execute_new_version(
            pk,
            uploaded_file=request.FILES.get("document_file"),
        )

        if document.authorization_status == AuthorizationStatus.PENDING:
            messages.success(
                request,
                f"Subiste la versión {document.version_number} de "
                f"«{document.title}». Queda pendiente de autorización de tu "
                "asesor.",
            )
        else:
            messages.success(
                request,
                f"Subiste la versión {document.version_number} de "
                f"«{document.title}». Ya puedes analizarla desde el menú ⋯.",
            )
