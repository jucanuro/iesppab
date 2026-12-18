from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.documents.exceptions import AuthorizationError, DocumentUploadError
from apps.documents.models import (
    AuthorizationStatus,
    Document,
    DocumentEvent,
    DocumentEventAction,
    DocumentStatus,
)
from apps.documents.services import (
    DocumentUploadService,
    DocumentVoidService,
    SubmissionPolicy,
    ensure_analysis_authorized,
)
from apps.documents.tests_autorizacion import AuthorizationTestBase


def _pdf(text: str) -> SimpleUploadedFile:
    payload = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
        + f"% {text}\n".encode()
        + b"trailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return SimpleUploadedFile("v.pdf", payload, content_type="application/pdf")


class VoidTests(AuthorizationTestBase):
    def test_upload_leaves_a_trace(self) -> None:
        document = self.upload(self.advisor)

        event = DocumentEvent.objects.get(document=document)
        self.assertEqual(event.action, DocumentEventAction.UPLOADED)
        self.assertEqual(event.actor, self.advisor)
        self.assertEqual(event.metadata["sha256"], document.sha256_hash)

    def test_reason_is_required(self) -> None:
        document = self.upload(self.advisor)

        with self.assertRaisesMessage(DocumentUploadError, "motivo"):
            DocumentVoidService(self.advisor).void(document.id, reason="  ")

    def test_student_voids_own_document_and_it_disappears(self) -> None:
        document = self.upload(self.student, advisor=self.advisor)

        DocumentVoidService(self.student).void(document.id, reason="Archivo equivocado")

        document.refresh_from_db()
        self.assertTrue(document.is_voided)
        self.assertEqual(document.voided_by, self.student)
        # Lo anula el alumno: sigue en la base de comparación.
        self.assertFalse(document.void_removed_from_base)
        event = document.events.get(action=DocumentEventAction.VOIDED)
        self.assertEqual(event.note, "Archivo equivocado")

        for user in (self.student, self.advisor):
            self.client.force_login(user)
            response = self.client.get(reverse("documents:upload"))
            self.assertNotIn(document, list(response.context["recent_documents"]))

        # El pendiente ya no aparece en la bandeja de solicitudes.
        self.client.force_login(self.advisor)
        response = self.client.get(reverse("documents:authorizations"))
        self.assertNotIn(document, response.context["pending_documents"])

    def test_admin_sees_voided_only_in_its_filter(self) -> None:
        document = self.upload(self.advisor)
        DocumentVoidService(self.advisor).void(document.id, reason="Prueba")
        self.client.force_login(self.admin)

        default = self.client.get(reverse("documents:upload"))
        voided = self.client.get(reverse("documents:upload"), {"estado": "ANULADOS"})

        self.assertNotIn(document, list(default.context["recent_documents"]))
        self.assertIn(document, list(voided.context["recent_documents"]))
        self.assertContains(voided, "Restaurar documento")

    def test_non_admin_cannot_use_admin_filters(self) -> None:
        document = self.upload(self.advisor)
        DocumentVoidService(self.advisor).void(document.id, reason="Prueba")
        self.client.force_login(self.advisor)

        response = self.client.get(reverse("documents:upload"), {"estado": "ANULADOS"})

        self.assertNotIn(document, list(response.context["recent_documents"]))

    def test_staff_void_removes_from_base_and_restore_brings_back(self) -> None:
        from apps.analysis.models import DocumentKnowledgeChunk

        document = self.upload(self.student, advisor=self.advisor)
        chunk = DocumentKnowledgeChunk.objects.create(
            document=document,
            start_offset=0,
            end_offset=10,
            text_excerpt="texto",
            normalized_text="texto",
            content_hash="h",
            is_active=True,
        )

        DocumentVoidService(self.advisor).void(document.id, reason="Copia de prueba")
        chunk.refresh_from_db()
        self.assertFalse(chunk.is_active)

        with self.assertRaises(PermissionDenied):
            DocumentVoidService(self.advisor).restore(document.id)

        DocumentVoidService(self.admin).restore(document.id)
        chunk.refresh_from_db()
        document.refresh_from_db()
        self.assertTrue(chunk.is_active)
        self.assertFalse(document.is_voided)
        self.assertTrue(
            document.events.filter(action=DocumentEventAction.RESTORED).exists()
        )

    def test_other_teacher_cannot_void(self) -> None:
        document = self.upload(self.student, advisor=self.advisor)

        with self.assertRaises(PermissionDenied):
            DocumentVoidService(self.other_teacher).void(document.id, reason="x")

    def test_voided_document_cannot_be_analyzed_or_seen(self) -> None:
        document = self.upload(self.advisor)
        DocumentVoidService(self.advisor).void(document.id, reason="Prueba")
        document.refresh_from_db()

        with self.assertRaisesMessage(AuthorizationError, "anulado"):
            ensure_analysis_authorized(document)

        self.client.force_login(self.advisor)
        response = self.client.get(reverse("reports:detail", args=[document.id]))
        self.assertNotEqual(response.status_code, 200)

    def test_cannot_void_while_analyzing(self) -> None:
        document = self.upload(self.advisor)
        Document.objects.filter(pk=document.pk).update(status=DocumentStatus.PROCESSING)

        with self.assertRaisesMessage(DocumentUploadError, "análisis en curso"):
            DocumentVoidService(self.advisor).void(document.id, reason="x")

    def test_voided_unanalyzed_upload_does_not_spend_a_submission(self) -> None:
        document = self.upload(self.advisor)
        used = SubmissionPolicy.quota(self.advisor).used

        DocumentVoidService(self.advisor).void(document.id, reason="Equivocado")

        self.assertEqual(SubmissionPolicy.quota(self.advisor).used, used - 1)

    def test_void_view(self) -> None:
        document = self.upload(self.advisor)
        self.client.force_login(self.advisor)

        response = self.client.post(
            reverse("documents:void", args=[document.id]),
            {"reason": "Subida de prueba"},
        )

        self.assertRedirects(response, reverse("documents:upload"), fetch_redirect_response=False)
        document.refresh_from_db()
        self.assertTrue(document.is_voided)


class VersionTests(AuthorizationTestBase):
    def test_new_version_keeps_data_and_replaces_in_tray(self) -> None:
        first = self.upload(self.advisor)

        second = DocumentUploadService(self.advisor).execute_new_version(
            first.id, uploaded_file=_pdf("v2")
        )

        first.refresh_from_db()
        self.assertEqual(second.version_number, 2)
        self.assertEqual(second.work, first)
        self.assertEqual(second.title, first.title)
        self.assertEqual(second.owner, first.owner)
        self.assertTrue(first.is_superseded)
        self.assertFalse(second.is_superseded)
        self.assertEqual(
            second.events.get().action, DocumentEventAction.NEW_VERSION
        )

        self.client.force_login(self.advisor)
        response = self.client.get(reverse("documents:upload"))
        rows = list(response.context["recent_documents"])
        self.assertIn(second, rows)
        self.assertNotIn(first, rows)
        row = rows[rows.index(second)]
        self.assertEqual([v.version_number for v in row.version_history], [1, 2])

        with_versions = self.client.get(
            reverse("documents:upload"), {"estado": "CON_VERSIONES"}
        )
        self.assertEqual(list(with_versions.context["recent_documents"]), [second])

    def test_version_three_and_only_from_latest(self) -> None:
        first = self.upload(self.advisor)
        service = DocumentUploadService(self.advisor)
        second = service.execute_new_version(first.id, uploaded_file=_pdf("v2"))

        with self.assertRaisesMessage(DocumentUploadError, "más reciente"):
            service.execute_new_version(first.id, uploaded_file=_pdf("v3"))

        third = service.execute_new_version(second.id, uploaded_file=_pdf("v3"))
        self.assertEqual(third.version_number, 3)
        self.assertEqual(third.work_id, first.id)

    def test_voiding_latest_version_brings_back_previous(self) -> None:
        first = self.upload(self.advisor)
        second = DocumentUploadService(self.advisor).execute_new_version(
            first.id, uploaded_file=_pdf("v2")
        )

        DocumentVoidService(self.advisor).void(second.id, reason="Versión mala")

        first.refresh_from_db()
        self.assertFalse(first.is_superseded)

    def test_student_version_needs_authorization_and_spends_submission(self) -> None:
        first = self.upload(self.student, advisor=self.advisor)

        second = DocumentUploadService(self.student).execute_new_version(
            first.id, uploaded_file=_pdf("v2")
        )

        self.assertEqual(second.authorization_status, AuthorizationStatus.PENDING)
        self.assertEqual(second.advisor, self.advisor)
        self.assertEqual(SubmissionPolicy._counted_submissions(self.student).count(), 2)

    def test_stranger_cannot_upload_version(self) -> None:
        first = self.upload(self.student, advisor=self.advisor)

        with self.assertRaises(PermissionDenied):
            DocumentUploadService(self.other_teacher).execute_new_version(
                first.id, uploaded_file=_pdf("v2")
            )

    def test_admin_sees_previous_versions_filter(self) -> None:
        first = self.upload(self.advisor)
        DocumentUploadService(self.advisor).execute_new_version(
            first.id, uploaded_file=_pdf("v2")
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("documents:upload"), {"estado": "VERSIONES_ANTERIORES"}
        )

        self.assertEqual(list(response.context["recent_documents"]), [first])

    def test_new_version_view(self) -> None:
        first = self.upload(self.advisor)
        self.client.force_login(self.advisor)

        self.client.post(
            reverse("documents:new-version", args=[first.id]),
            {"document_file": _pdf("v2")},
        )

        self.assertTrue(Document.objects.filter(work=first, version_number=2).exists())
