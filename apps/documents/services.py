from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import magic
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Max, Q, QuerySet
from django.utils import timezone

from apps.accounts.models import AdvisorLink, StudentStatus, User, UserRole
from apps.documents.exceptions import (
    AuthorizationError,
    DocumentUploadError,
    InvalidDocumentFileError,
    InvalidDocumentOwnerError,
    SubmissionLimitError,
)
from apps.documents.models import (
    AuthorizationStatus,
    Document,
    DocumentEvent,
    DocumentEventAction,
    DocumentKind,
    DocumentStatus,
    PermissionProfile,
    RolePermission,
)
from apps.documents.validators import ALLOWED_DOCUMENT_MIME_TYPES

logger = logging.getLogger(__name__)


# Roles que pueden ser asesor de un alumno (y generar código de invitación).
ADVISOR_ROLES = [UserRole.TEACHER, UserRole.DIRECTOR, UserRole.ADMIN]


@dataclass(frozen=True)
class SubmissionQuota:
    """Tope de envíos de un usuario. ``limit`` None = sin tope."""

    limit: int | None
    used: int

    @property
    def remaining(self) -> int | None:
        if self.limit is None:
            return None
        return max(0, self.limit - self.used)

    @property
    def exhausted(self) -> bool:
        return self.limit is not None and self.used >= self.limit


# Valores por defecto si falta la fila del perfil en «Permisos por rol».
_DEFAULT_PERMISSIONS = {
    PermissionProfile.STUDENT: (True, False, 0, None),
    PermissionProfile.ALUMNI: (True, True, 3, 3),
    PermissionProfile.TEACHER: (False, False, 0, 5),
    PermissionProfile.DIRECTOR: (False, False, 0, None),
    PermissionProfile.ADMIN: (False, False, 0, None),
}


class SubmissionPolicy:
    """
    Reglas de envío por perfil. La fuente de verdad es el modelo
    RolePermission («Permisos por rol» en /admin); valores iniciales:

    - Alumno: cada envío requiere autorización del asesor; sin tope.
    - Exalumno: el primer envío lo valida el asesor; luego 3 envíos libres
      sin autorización; tope de 3.
    - Docente / Asesor: sin autorización; tope de 5.
    - Director y Administrador: sin autorización ni tope.
    - Superusuario: nunca tiene tope ni requiere autorización.

    [Supuesto] Un «envío» es un documento propio subido (owner = el usuario),
    sin contar los fallidos ni los rechazados; reanalizar no es un envío
    nuevo. ``User.extra_submissions`` suma envíos al tope del perfil.
    """

    @staticmethod
    def profile_for(user: User) -> str:
        if user.is_admin_role:
            return PermissionProfile.ADMIN
        if user.is_director_role:
            return PermissionProfile.DIRECTOR
        if user.is_teacher_role:
            return PermissionProfile.TEACHER
        if user.is_alumni:
            return PermissionProfile.ALUMNI
        return PermissionProfile.STUDENT

    @classmethod
    def rule_for(cls, user: User) -> RolePermission:
        profile = cls.profile_for(user)
        rule = RolePermission.objects.filter(profile=profile).first()

        if rule is None:
            autoriza, valida, libres, maximo = _DEFAULT_PERMISSIONS[profile]
            rule = RolePermission(
                profile=profile,
                requires_authorization=autoriza,
                requires_first_validation=valida,
                free_submissions=libres,
                max_submissions=maximo,
            )

        return rule

    @staticmethod
    def _counted_submissions(user: User) -> QuerySet[Document]:
        return (
            Document.objects.filter(owner=user)
            .exclude(status=DocumentStatus.FAILED)
            .exclude(authorization_status=AuthorizationStatus.REJECTED)
            # Anulado sin llegar a analizarse (subida equivocada): no gasta
            # envío. Si ya se analizó, sí cuenta aunque se anule.
            .exclude(is_voided=True, status=DocumentStatus.UPLOADED)
        )

    @classmethod
    def quota(cls, user: User) -> SubmissionQuota:
        if user.is_superuser:
            return SubmissionQuota(limit=None, used=0)

        rule = cls.rule_for(user)

        if rule.max_submissions is None:
            return SubmissionQuota(limit=None, used=0)

        return SubmissionQuota(
            limit=rule.max_submissions + user.extra_submissions,
            used=cls._counted_submissions(user).count(),
        )

    @classmethod
    def requires_authorization(cls, user: User) -> bool:
        if user.is_superuser:
            return False

        rule = cls.rule_for(user)

        if (
            rule.requires_first_validation
            and user.is_alumni
            and not user.is_validated_alumni
        ):
            return True

        if not rule.requires_authorization:
            return False

        if rule.free_submissions <= 0:
            return True

        free_used = (
            cls._counted_submissions(user)
            .filter(authorization_status=AuthorizationStatus.NOT_REQUIRED)
            .count()
        )

        return free_used >= rule.free_submissions


def ensure_analysis_authorized(document: Document) -> None:
    """
    Impide analizar un documento que espera, o no obtuvo, la autorización de
    su asesor. Los NOT_REQUIRED y APPROVED se analizan como siempre. Un
    documento anulado no se analiza.
    """

    if document.is_voided:
        raise AuthorizationError(
            "Este documento fue anulado; no se puede analizar."
        )

    if document.authorization_status == AuthorizationStatus.PENDING:
        raise AuthorizationError(
            "Este documento espera la autorización de su asesor. Se analizará "
            "automáticamente cuando la apruebe."
        )

    if document.authorization_status == AuthorizationStatus.REJECTED:
        note = document.authorization_note.strip()
        raise AuthorizationError(
            "El asesor rechazó el análisis de este documento"
            + (f": {note}" if note else ".")
        )


@dataclass(frozen=True)
class DocumentUploadDTO:
    title: str
    kind: str
    course_name: str
    academic_period: str
    owner_id: str | UUID | None
    advisor_id: str | UUID | None
    uploaded_file: UploadedFile
    link_id: str | UUID | None = None


class DocumentUploadService:
    """
    Servicio profesional para registrar documentos.
    No usamos forms.py. Toda la validación de negocio vive aquí.
    """

    def __init__(self, uploaded_by: User) -> None:
        self.uploaded_by = uploaded_by

    @transaction.atomic
    def execute_new_version(
        self,
        previous_id: str | UUID,
        uploaded_file: UploadedFile | None,
    ) -> Document:
        """
        Sube una versión nueva de un trabajo: mismo título, tipo, alumno,
        asesor y curso que la versión vigente. Gasta un envío y pide
        autorización igual que una subida normal.
        """

        previous = (
            Document.objects.select_for_update()
            .select_related("owner", "advisor")
            .filter(pk=previous_id)
            .first()
        )

        if previous is None or not can_manage_document(self.uploaded_by, previous):
            raise PermissionDenied(
                "No puedes subir una versión nueva de este documento."
            )

        if previous.is_voided:
            raise DocumentUploadError(
                "Este documento fue anulado; no admite versiones nuevas."
            )

        if previous.is_superseded:
            raise DocumentUploadError(
                "Este trabajo ya tiene una versión más reciente: sube la "
                "nueva versión desde la última."
            )

        dto = DocumentUploadDTO(
            title=previous.title,
            kind=previous.kind,
            course_name=previous.course_name,
            academic_period=previous.academic_period,
            owner_id=previous.owner_id,
            advisor_id=previous.advisor_id,
            uploaded_file=uploaded_file,
        )

        return self.execute(dto, previous=previous)

    @transaction.atomic
    def execute(
        self,
        dto: DocumentUploadDTO,
        previous: Document | None = None,
    ) -> Document:
        try:
            self._validate_payload(dto)
            owner = previous.owner if previous is not None else self._resolve_owner(dto.owner_id)

            if owner.institution_id is None:
                raise InvalidDocumentOwnerError(
                    "El alumno seleccionado no tiene institución asignada."
                )

            if not owner.is_enabled:
                raise ValidationError(
                    "Este alumno aún no ha sido habilitado por un docente."
                )

            # Los topes y la autorización aplican a los envíos propios. Un
            # docente que sube en nombre de un alumno actúa como asesor.
            # [Supuesto] ese envío no consume tope ni requiere autorización.
            own_submission = owner.pk == self.uploaded_by.pk

            if own_submission:
                self._check_quota(owner)

            requires_authorization = (
                own_submission
                and SubmissionPolicy.requires_authorization(owner)
            )

            course_name = dto.course_name.strip()
            academic_period = dto.academic_period.strip()

            # El alumno sube para uno de sus vínculos (docente + curso): el
            # documento guarda ese docente y ese curso.
            if previous is not None:
                # La versión nueva sigue con el mismo asesor y curso.
                advisor = previous.advisor
            elif own_submission and owner.is_student_role:
                link = self._resolve_link(owner, dto.link_id)
                advisor = link.advisor
                course_name = link.course_name
                academic_period = academic_period or link.academic_period
            else:
                advisor = self._resolve_advisor(dto.advisor_id, owner=owner)

            if requires_authorization and advisor is None:
                raise DocumentUploadError(
                    "Elige a tu asesor o docente: él debe autorizar el "
                    "análisis de tu documento."
                )

            self._validate_file(dto.uploaded_file)

            detected_mime = self._detect_mime_type(dto.uploaded_file)
            sha256_hash = self._calculate_sha256(dto.uploaded_file)

            dto.uploaded_file.seek(0)

            document = Document(
                institution=owner.institution,
                owner=owner,
                uploaded_by=self.uploaded_by,
                advisor=advisor,
                title=dto.title.strip(),
                kind=dto.kind,
                course_name=course_name,
                academic_period=academic_period,
                original_file=dto.uploaded_file,
                original_filename=dto.uploaded_file.name,
                mime_type=detected_mime,
                file_size_bytes=dto.uploaded_file.size,
                sha256_hash=sha256_hash,
                language="es",
                status=DocumentStatus.UPLOADED,
                authorization_status=(
                    AuthorizationStatus.PENDING
                    if requires_authorization
                    else AuthorizationStatus.NOT_REQUIRED
                ),
            )

            if previous is not None:
                work_id = previous.work_root_id
                document.work_id = work_id
                document.version_number = (
                    Document.objects.filter(Q(pk=work_id) | Q(work_id=work_id))
                    .aggregate(top=Max("version_number"))["top"]
                    or 1
                ) + 1

            document.full_clean()
            document.save()

            if previous is not None:
                refresh_latest_version(work_id)

            DocumentEvent.objects.create(
                document=document,
                action=(
                    DocumentEventAction.NEW_VERSION
                    if previous is not None
                    else DocumentEventAction.UPLOADED
                ),
                actor=self.uploaded_by,
                metadata={
                    "sha256": sha256_hash,
                    "filename": document.original_filename,
                    "version": document.version_number,
                    "previous_id": str(previous.pk) if previous else "",
                },
            )

            logger.info(
                "Documento registrado correctamente. document_id=%s user_id=%s",
                document.id,
                self.uploaded_by.id,
            )

            return document

        except (DocumentUploadError, ValidationError, PermissionDenied):
            logger.warning(
                "Error controlado al registrar documento. user_id=%s",
                self.uploaded_by.id,
                exc_info=True,
            )
            raise

        except Exception as exc:
            logger.exception(
                "Error inesperado al registrar documento. user_id=%s",
                self.uploaded_by.id,
            )
            raise DocumentUploadError(
                "Ocurrió un error inesperado al registrar el documento."
            ) from exc

    def _resolve_link(self, owner: User, link_id: str | UUID | None) -> AdvisorLink:
        links = list(
            AdvisorLink.objects.select_related("advisor").filter(
                student=owner,
                is_active=True,
                advisor__is_active=True,
            )
        )

        if not links:
            raise DocumentUploadError(
                "Primero agrega el código de tu docente o asesor: así sabe a "
                "quién llega tu documento."
            )

        if link_id:
            for link in links:
                if str(link.pk) == str(link_id):
                    return link
            raise DocumentUploadError(
                "El docente y curso elegidos no están entre tus vínculos."
            )

        if len(links) == 1:
            return links[0]

        raise DocumentUploadError(
            "Elige el docente y curso para el que subes el documento."
        )

    def _check_quota(self, owner: User) -> None:
        # Bloquea la fila del usuario para que dos subidas simultáneas no
        # pasen ambas el último envío disponible.
        User.objects.select_for_update().filter(pk=owner.pk).first()

        quota = SubmissionPolicy.quota(owner)

        if not quota.exhausted:
            return

        if owner.is_teacher_role:
            raise SubmissionLimitError(
                f"Alcanzaste el máximo de {quota.limit} envíos de prueba para "
                "docentes. Si necesitas más, pídeselos a un administrador."
            )

        if owner.is_alumni:
            raise SubmissionLimitError(
                f"Alcanzaste el máximo de {quota.limit} envíos para exalumnos. "
                "Si necesitas más, pídeselos a tu asesor o a un administrador."
            )

        raise SubmissionLimitError(
            f"Alcanzaste el máximo de {quota.limit} envíos permitidos para tu "
            "perfil. Si necesitas más, pídeselos a un administrador."
        )

    def _validate_payload(self, dto: DocumentUploadDTO) -> None:
        if not dto.title.strip():
            raise DocumentUploadError("El título del documento es obligatorio.")

        valid_kinds = {value for value, _label in DocumentKind.choices}

        if dto.kind not in valid_kinds:
            raise DocumentUploadError("El tipo de documento no es válido.")

        if dto.uploaded_file is None:
            raise InvalidDocumentFileError("Debe seleccionar un archivo.")

    def _resolve_owner(self, owner_id: str | UUID | None) -> User:
        if self.uploaded_by.is_student_role:
            return self.uploaded_by

        if not owner_id:
            raise InvalidDocumentOwnerError(
                "Debe seleccionar el alumno propietario del documento."
            )

        if str(owner_id) == str(self.uploaded_by.id):
            return self.uploaded_by

        students = User.objects.select_related("institution").filter(
            id=owner_id,
            role=UserRole.STUDENT,
            is_active=True,
        )

        if not self.uploaded_by.is_superuser:
            if self.uploaded_by.institution_id is None:
                raise PermissionDenied(
                    "Tu usuario no tiene institución asignada."
                )

            students = students.filter(
                institution_id=self.uploaded_by.institution_id
            )

        owner = students.first()

        if owner is None:
            raise InvalidDocumentOwnerError(
                "El alumno seleccionado no existe o no pertenece a tu institución."
            )

        return owner

    def _resolve_advisor(
        self,
        advisor_id: str | UUID | None,
        owner: User,
    ) -> User | None:
        if not advisor_id:
            return None

        advisors = User.objects.filter(
            id=advisor_id,
            role__in=ADVISOR_ROLES,
            is_active=True,
        )

        if not self.uploaded_by.is_superuser:
            advisors = advisors.filter(institution_id=owner.institution_id)

        advisor = advisors.first()

        if advisor is None:
            raise DocumentUploadError(
                "El asesor seleccionado no existe o no pertenece a la institución del alumno."
            )

        return advisor

    def _validate_file(self, uploaded_file: UploadedFile) -> None:
        filename = uploaded_file.name.lower()

        if not filename.endswith((".pdf", ".docx")):
            raise InvalidDocumentFileError(
                "Solo se permiten archivos PDF o Word .docx."
            )

        if uploaded_file.size <= 0:
            raise InvalidDocumentFileError("El archivo está vacío.")

        max_size_bytes = 25 * 1024 * 1024

        if uploaded_file.size > max_size_bytes:
            raise InvalidDocumentFileError(
                "El archivo supera el tamaño máximo permitido de 25 MB."
            )

    def _detect_mime_type(self, uploaded_file: UploadedFile) -> str:
        current_position = uploaded_file.tell()

        try:
            uploaded_file.seek(0)
            header = uploaded_file.read(4096)
            detected_mime = magic.from_buffer(header, mime=True)
        finally:
            uploaded_file.seek(current_position)

        if detected_mime not in ALLOWED_DOCUMENT_MIME_TYPES:
            raise InvalidDocumentFileError(
                "El archivo no corresponde a un PDF o DOCX válido."
            )

        return detected_mime

    def _calculate_sha256(self, uploaded_file: UploadedFile) -> str:
        sha256 = hashlib.sha256()
        current_position = uploaded_file.tell()

        try:
            uploaded_file.seek(0)

            for chunk in uploaded_file.chunks():
                sha256.update(chunk)

        finally:
            uploaded_file.seek(current_position)

        return sha256.hexdigest()


def can_decide_authorizations(user: User) -> bool:
    """Docentes, directores y admin ven la bandeja de solicitudes."""

    return bool(
        user.is_superuser
        or user.is_admin_role
        or user.is_director_role
        or user.is_teacher_role
    )


class SubmissionAuthorizationService:
    """
    Autoriza o rechaza los envíos pendientes y valida egresados.

    Decide el asesor elegido en el documento, o un administrador de la misma
    institución (el superusuario, de cualquiera). Al autorizar se encola el
    análisis. Se registra quién y cuándo.
    """

    def __init__(self, actor: User) -> None:
        self.actor = actor

    # --- Consultas -------------------------------------------------------

    def pending_documents(self) -> QuerySet[Document]:
        if not can_decide_authorizations(self.actor):
            raise PermissionDenied(
                "No tienes permisos para autorizar envíos."
            )

        documents = Document.objects.select_related(
            "owner",
            "owner__alumni_validated_by",
            "advisor",
        ).filter(
            authorization_status=AuthorizationStatus.PENDING,
            is_voided=False,
        )

        if self.actor.is_superuser:
            return documents.order_by("created_at")

        if self.actor.is_admin_role:
            return documents.filter(
                institution_id=self.actor.institution_id,
            ).order_by("created_at")

        return documents.filter(advisor=self.actor).order_by("created_at")

    def recent_decisions(self, limit: int = 10) -> QuerySet[Document]:
        return (
            Document.objects.select_related("owner", "advisor")
            .filter(
                authorized_by=self.actor,
                authorization_status__in=[
                    AuthorizationStatus.APPROVED,
                    AuthorizationStatus.REJECTED,
                ],
            )
            .order_by("-authorized_at")[:limit]
        )

    # --- Decisiones ------------------------------------------------------

    @transaction.atomic
    def approve(
        self,
        document_id: str | UUID,
        validate_alumni: bool = False,
    ) -> Document:
        document = self._get_pending_for_decision(document_id)

        if validate_alumni:
            if not document.owner.is_alumni:
                raise AuthorizationError(
                    "Este alumno no se registró como exalumno."
                )
            self._set_validated_alumni(document.owner)

        document.authorization_status = AuthorizationStatus.APPROVED
        document.authorized_by = self.actor
        document.authorized_at = timezone.now()
        document.save(
            update_fields=[
                "authorization_status",
                "authorized_by",
                "authorized_at",
                "updated_at",
            ]
        )

        logger.info(
            "Envío autorizado. document_id=%s actor_id=%s valida_egresado=%s",
            document.id,
            self.actor.id,
            validate_alumni,
        )

        document_pk, actor_pk = document.pk, self.actor.pk
        transaction.on_commit(lambda: _enqueue_after_approval(document_pk, actor_pk))

        return document

    @transaction.atomic
    def reject(self, document_id: str | UUID, note: str = "") -> Document:
        document = self._get_pending_for_decision(document_id)

        document.authorization_status = AuthorizationStatus.REJECTED
        document.authorized_by = self.actor
        document.authorized_at = timezone.now()
        document.authorization_note = note.strip()[:1000]
        document.save(
            update_fields=[
                "authorization_status",
                "authorized_by",
                "authorized_at",
                "authorization_note",
                "updated_at",
            ]
        )

        logger.info(
            "Envío rechazado. document_id=%s actor_id=%s",
            document.id,
            self.actor.id,
        )

        return document

    @transaction.atomic
    def mark_alumni(self, student_id: str | UUID) -> User:
        """
        Marca a un alumno como egresado validado: desde entonces sube y
        analiza sin autorización (con el tope de exalumno). Lo hace el admin
        o un asesor de alguno de los documentos del alumno.
        """

        student = (
            User.objects.select_for_update()
            .filter(pk=student_id, role=UserRole.STUDENT)
            .first()
        )

        if student is None or not self._can_manage_student(student):
            raise PermissionDenied(
                "No puedes marcar como egresado a este alumno."
            )

        self._set_validated_alumni(student)

        logger.info(
            "Alumno marcado como egresado. student_id=%s actor_id=%s",
            student.id,
            self.actor.id,
        )

        return student

    # --- Internos --------------------------------------------------------

    def _get_pending_for_decision(self, document_id: str | UUID) -> Document:
        document = (
            Document.objects.select_for_update()
            .filter(pk=document_id)
            .first()
        )

        if document is None or not self._can_decide(document):
            raise PermissionDenied(
                "Solo el asesor elegido o un administrador puede decidir "
                "este envío."
            )

        if document.is_voided:
            raise AuthorizationError("Este documento fue anulado.")

        if document.authorization_status != AuthorizationStatus.PENDING:
            raise AuthorizationError("Esta solicitud ya fue resuelta.")

        return document

    def _is_admin_for(self, institution_id: Any) -> bool:
        if self.actor.is_superuser:
            return True

        return bool(
            self.actor.is_admin_role
            and self.actor.institution_id is not None
            and self.actor.institution_id == institution_id
        )

    def _can_decide(self, document: Document) -> bool:
        if self._is_admin_for(document.institution_id):
            return True

        return (
            document.advisor_id is not None
            and document.advisor_id == self.actor.pk
            and self.actor.role in ADVISOR_ROLES
        )

    def _can_manage_student(self, student: User) -> bool:
        if self._is_admin_for(student.institution_id):
            return True

        if not (self.actor.is_teacher_role or self.actor.is_director_role):
            return False

        if AdvisorLink.objects.filter(student=student, advisor=self.actor).exists():
            return True

        return Document.objects.filter(
            owner=student,
            advisor=self.actor,
        ).exists()

    def _set_validated_alumni(self, student: User) -> None:
        student.student_status = StudentStatus.ALUMNI

        if student.alumni_validated_at is None:
            student.alumni_validated_at = timezone.now()
            student.alumni_validated_by = self.actor

        student.save(
            update_fields=[
                "student_status",
                "alumni_validated_at",
                "alumni_validated_by",
            ]
        )


def _enqueue_after_approval(document_id: Any, actor_id: Any) -> None:
    from apps.analysis.queueing import enqueue_document_analysis

    try:
        enqueue_document_analysis(document_id, actor_id)
    except Exception:
        logger.exception(
            "No se pudo encolar el análisis tras autorizar. document_id=%s",
            document_id,
        )


def pending_authorizations_count(user: User) -> int:
    if not getattr(user, "is_authenticated", False):
        return 0

    if not can_decide_authorizations(user):
        return 0

    return SubmissionAuthorizationService(user).pending_documents().count()


# --- Anulación y versiones ------------------------------------------------

VOID_REASON_MAX_LENGTH = 500
CERTIFICATE_VOID_REASON = "El documento fue anulado."


def is_institution_admin(user: User, institution_id: Any) -> bool:
    """Superusuario, o administrador de esa institución."""

    if user.is_superuser:
        return True

    return bool(
        user.is_admin_role
        and user.institution_id is not None
        and user.institution_id == institution_id
    )


def can_manage_document(user: User, document: Document) -> bool:
    """
    Puede anular o subir versión: el alumno dueño, quien lo subió, su asesor
    y el administrador de la institución.
    """

    if is_institution_admin(user, document.institution_id):
        return True

    return user.pk in (
        document.owner_id,
        document.uploaded_by_id,
        document.advisor_id,
    )


def refresh_latest_version(work_id: Any) -> None:
    """
    Deja vigente (no reemplazada) solo la versión más alta no anulada del
    trabajo; las demás no anuladas quedan como versiones anteriores.
    """

    versions = Document.objects.filter(
        Q(pk=work_id) | Q(work_id=work_id),
        is_voided=False,
    )
    latest = versions.order_by("-version_number", "-created_at").first()

    if latest is None:
        return

    versions.exclude(pk=latest.pk).filter(is_superseded=False).update(
        is_superseded=True,
        updated_at=timezone.now(),
    )

    if latest.is_superseded:
        Document.objects.filter(pk=latest.pk).update(
            is_superseded=False,
            updated_at=timezone.now(),
        )


class DocumentVoidService:
    """
    Anula un documento: deja de verse en la bandeja (el administrador lo ve
    en el filtro «Anulados»), no se analiza más, se revoca su certificado y
    queda un registro con quién, cuándo, por qué y el resultado que tenía.

    Si lo anula el personal (docente, director, administrador) sale también
    de la base de comparación. Si lo anula el alumno, sigue en la base: un
    trabajo ya analizado no deja de servir para detectar copias.
    """

    def __init__(self, actor: User) -> None:
        self.actor = actor

    @staticmethod
    def can_void(user: User, document: Document) -> bool:
        return (
            not document.is_voided
            and document.status
            not in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING)
            and can_manage_document(user, document)
        )

    @staticmethod
    def can_restore(user: User, document: Document) -> bool:
        return document.is_voided and is_institution_admin(
            user, document.institution_id
        )

    @transaction.atomic
    def void(self, document_id: str | UUID, reason: str) -> Document:
        reason = (reason or "").strip()

        if not reason:
            raise DocumentUploadError("Indica el motivo para anular el documento.")

        if len(reason) > VOID_REASON_MAX_LENGTH:
            raise DocumentUploadError(
                f"El motivo no puede superar los {VOID_REASON_MAX_LENGTH} caracteres."
            )

        document = self._get_for_update(document_id)

        if not can_manage_document(self.actor, document):
            raise PermissionDenied("No puedes anular este documento.")

        if document.is_voided:
            raise DocumentUploadError("Este documento ya está anulado.")

        if document.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
            raise DocumentUploadError(
                "Hay un análisis en curso; espera a que termine para anularlo."
            )

        remove_from_base = not self.actor.is_student_role
        report = getattr(document, "report", None)

        document.is_voided = True
        document.voided_at = timezone.now()
        document.voided_by = self.actor
        document.void_reason = reason
        document.void_removed_from_base = remove_from_base
        document.save(
            update_fields=[
                "is_voided",
                "voided_at",
                "voided_by",
                "void_reason",
                "void_removed_from_base",
                "updated_at",
            ]
        )

        if remove_from_base:
            self._set_in_base(document, active=False)

        revoked = self._revoke_certificate(document)
        refresh_latest_version(document.work_root_id)

        DocumentEvent.objects.create(
            document=document,
            action=DocumentEventAction.VOIDED,
            actor=self.actor,
            note=reason,
            metadata={
                "status": document.status,
                "sha256": document.sha256_hash,
                "version": document.version_number,
                "similarity_percent": (
                    str(report.similarity_percent) if report is not None else ""
                ),
                "removed_from_base": remove_from_base,
                "certificate_revoked": revoked,
            },
        )

        logger.info(
            "Documento anulado. document_id=%s actor_id=%s fuera_de_base=%s",
            document.id,
            self.actor.id,
            remove_from_base,
        )

        return document

    @transaction.atomic
    def restore(self, document_id: str | UUID) -> Document:
        document = self._get_for_update(document_id)

        if not is_institution_admin(self.actor, document.institution_id):
            raise PermissionDenied(
                "Solo un administrador puede restaurar un documento anulado."
            )

        if not document.is_voided:
            raise DocumentUploadError("Este documento no está anulado.")

        if document.void_removed_from_base:
            self._set_in_base(document, active=True)

        document.is_voided = False
        document.void_removed_from_base = False
        document.save(
            update_fields=["is_voided", "void_removed_from_base", "updated_at"]
        )
        refresh_latest_version(document.work_root_id)

        DocumentEvent.objects.create(
            document=document,
            action=DocumentEventAction.RESTORED,
            actor=self.actor,
            metadata={"previous_reason": document.void_reason},
        )

        logger.info(
            "Documento restaurado. document_id=%s actor_id=%s",
            document.id,
            self.actor.id,
        )

        return document

    def _get_for_update(self, document_id: str | UUID) -> Document:
        document = (
            Document.objects.select_for_update()
            .filter(pk=document_id)
            .first()
        )

        if document is None:
            raise PermissionDenied("El documento no existe.")

        return document

    @staticmethod
    def _set_in_base(document: Document, active: bool) -> None:
        from apps.analysis.models import DocumentKnowledgeChunk

        DocumentKnowledgeChunk.objects.filter(document=document).update(
            is_active=active,
        )

    @staticmethod
    def _revoke_certificate(document: Document) -> bool:
        from apps.certificates.models import Certificate

        return bool(
            Certificate.objects.filter(
                report__document=document,
                is_active=True,
            ).update(
                is_active=False,
                revoked_at=timezone.now(),
                revoke_reason=CERTIFICATE_VOID_REASON,
                updated_at=timezone.now(),
            )
        )
