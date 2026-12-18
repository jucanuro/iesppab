from __future__ import annotations

import difflib
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.utils import timezone

from apps.accounts.models import User
from apps.analysis.models import OaiRecord
from apps.documents.models import Document, PermissionProfile
from apps.documents.services import SubmissionPolicy
from apps.redaccion import llm
from apps.redaccion.location import body_start, describe, locate, split_blocks
from apps.redaccion.exceptions import (
    AssistantDisabledError,
    AssistantFragmentError,
    AssistantLimitError,
    AssistantProviderError,
)
from apps.redaccion.models import (
    AssistantConfig,
    AssistantMode,
    AssistantRolePolicy,
    AssistantUsage,
    FragmentKind,
    UsageStatus,
)
from apps.redaccion.prompts import (
    SYSTEM_PROMPT,
    build_batch_prompt,
    build_prompt,
    build_summary_prompt,
)
from apps.reports.models import AnalysisReport, FindingType, ReportSource
from apps.reports.services import resolve_analyzed_content

MAX_FRAGMENT_CHARS = 2000
# Solo se sugiere sobre pasajes que de verdad pesan: las coincidencias vecinas
# (misma fuente y mismo párrafo, a menos de MERGE_GAP_CHARS) se unen en una, y
# se descartan las de menos de MIN_FRAGMENT_WORDS palabras o casi solo cifras.
MERGE_GAP_CHARS = 150
MIN_FRAGMENT_WORDS = 12
MAX_NUMERIC_RATIO = 0.35
MAX_SUMMARY_CHARS = 12000
# Una solicitud general atiende hasta MAX_BATCH_FRAGMENTS fragmentos, en
# grupos de BATCH_GROUP_SIZE por llamada al modelo (los grupos van en paralelo).
MAX_BATCH_FRAGMENTS = 20
BATCH_GROUP_SIZE = 5

# Valores si falta la fila del perfil (la migración las crea).
DEFAULT_POLICIES = {
    PermissionProfile.STUDENT: (True, 20),
    PermissionProfile.ALUMNI: (True, 20),
    PermissionProfile.TEACHER: (True, 50),
    PermissionProfile.DIRECTOR: (True, None),
    PermissionProfile.ADMIN: (True, None),
}

# Modos por tipo de fragmento. Un fragmento marcado como posible IA solo
# recibe orientación: reescribirlo con un modelo sería un "humanizador".
MODES_BY_KIND = {
    FragmentKind.SIMILARITY: [
        AssistantMode.GUIDANCE,
        AssistantMode.PARAPHRASE_STANDARD,
        AssistantMode.PARAPHRASE_FLUENT,
        AssistantMode.GRAMMAR,
    ],
    FragmentKind.AI: [AssistantMode.GUIDANCE],
}


# --------------------------------------------------------------------------
# Política de uso
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class UsageAllowance:
    enabled: bool
    limit: int | None
    used: int
    reason: str = ""

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(self.limit - self.used, 0)

    @property
    def can_use(self) -> bool:
        return self.enabled and (self.remaining is None or self.remaining > 0)


class AssistantPolicy:
    @staticmethod
    def rule_for(user: User) -> AssistantRolePolicy:
        profile = SubmissionPolicy.profile_for(user)
        rule = AssistantRolePolicy.objects.filter(profile=profile).first()
        if rule is None:
            enabled, limit = DEFAULT_POLICIES[profile]
            rule = AssistantRolePolicy(profile=profile, is_enabled=enabled, monthly_limit=limit)
        return rule

    @staticmethod
    def used_this_month(user: User) -> int:
        now = timezone.localtime()
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        rows = AssistantUsage.objects.filter(
            user=user, status=UsageStatus.OK, created_at__gte=start
        )
        # Las sugerencias pedidas juntas (mismo lote) cuentan como una consulta.
        singles = rows.filter(batch__isnull=True).count()
        batches = rows.exclude(batch__isnull=True).values("batch").distinct().count()
        return singles + batches

    @classmethod
    def allowance(cls, user: User) -> UsageAllowance:
        if not AssistantConfig.current().is_enabled:
            return UsageAllowance(False, 0, 0, "El asistente de redacción no está activo.")
        rule = cls.rule_for(user)
        if not rule.is_enabled:
            return UsageAllowance(False, 0, 0, "El asistente no está habilitado para tu perfil.")
        limit = None if user.is_superuser else rule.monthly_limit
        return UsageAllowance(True, limit, cls.used_this_month(user))


# --------------------------------------------------------------------------
# Fragmentos marcados (se leen del reporte; nunca del navegador)
# --------------------------------------------------------------------------


@dataclass
class Fragment:
    ref: str
    kind: str
    text: str
    reason: str
    source: ReportSource | None = None
    citation: dict = field(default_factory=dict)
    location: dict = field(default_factory=dict)
    offset: int | None = None
    end: int | None = None

    @property
    def source_label(self) -> str:
        if self.kind != FragmentKind.SIMILARITY or self.source is None:
            return "Posible texto de IA" if self.kind == FragmentKind.AI else ""
        return f"{self.source.display_title[:110]} · {self.source.display_subtitle}"

    @property
    def location_text(self) -> str:
        return describe(self.location)

    @property
    def modes(self) -> list[tuple[str, str]]:
        return [(mode.value, mode.label) for mode in MODES_BY_KIND[self.kind]]


def _trim(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:MAX_FRAGMENT_CHARS]


def similarity_reason(source: ReportSource | None) -> str:
    if source is None:
        return (
            "Este fragmento coincide con texto ya existente. Si usaste una fuente, cítala; "
            "si no, revisa que la idea esté escrita con tus palabras."
        )
    if source.is_web:
        origin = f"la página «{source.display_title}» ({source.display_subtitle})"
    elif source.is_oai:
        origin = f"la tesis o artículo «{source.display_title}» ({source.display_subtitle})"
    else:
        origin = "un trabajo del repositorio interno de la institución"
    return (
        f"Las palabras de este fragmento coinciden con {origin}. Puede que la hayas leído "
        "o que otra persona la haya usado sin que lo sepas. Lo correcto es citarla y "
        "expresar la idea con tu propia estructura, conservando los términos técnicos."
    )


AI_REASON = (
    "El detector encontró en este fragmento rasgos frecuentes en textos generados por IA "
    "(es una señal indicativa, no una prueba). Suele ocurrir con ideas muy generales, sin "
    "ejemplos, datos ni experiencias propias. El asistente te orienta para que lo escribas "
    "con tu voz; no lo reescribe por ti."
)


def list_fragments(report: AnalysisReport) -> list[Fragment]:
    fragments = _collect_fragments(report)
    content = resolve_analyzed_content(report)
    blocks = split_blocks(content) if content else []
    start_of_body = body_start(blocks) if blocks else 0
    kept: list[Fragment] = []
    for fragment in fragments:
        offset = fragment.offset
        if offset is None:
            index = content.find(fragment.text[:60]) if content else -1
            offset = index if index >= 0 else None
        # Portada, dedicatoria e índice no se reescriben.
        if offset is not None and offset < start_of_body:
            continue
        if blocks and offset is not None:
            fragment.location = locate(blocks, offset)
        kept.append(fragment)
    return [f for f in _merge_nearby(kept, content) if _is_relevant(f)]


def _source_id(fragment: Fragment):
    return fragment.source.id if fragment.source else None


def _merge_nearby(fragments: list[Fragment], content: str) -> list[Fragment]:
    """Une coincidencias contiguas de la misma fuente y párrafo en un solo pasaje."""
    merged: list[Fragment] = []
    for fragment in fragments:
        previous = merged[-1] if merged else None
        if (
            previous is not None
            and previous.kind == FragmentKind.SIMILARITY
            and fragment.kind == FragmentKind.SIMILARITY
            and previous.end is not None
            and fragment.offset is not None
            and 0 <= fragment.offset - previous.end <= MERGE_GAP_CHARS
            and _source_id(previous) == _source_id(fragment)
            and previous.location.get("paragraph") == fragment.location.get("paragraph")
        ):
            previous.end = max(previous.end, fragment.end or previous.end)
            if content and previous.offset is not None:
                previous.text = _trim(content[previous.offset : previous.end])
            else:
                previous.text = _trim(f"{previous.text} {fragment.text}")
            continue
        merged.append(fragment)
    return merged


def _is_relevant(fragment: Fragment) -> bool:
    if fragment.kind != FragmentKind.SIMILARITY:
        return True
    words = fragment.text.split()
    if len(words) < MIN_FRAGMENT_WORDS:
        return False
    numeric = sum(any(char.isdigit() for char in word) or word in {"%", "–", "-"} for word in words)
    return numeric / len(words) <= MAX_NUMERIC_RATIO


def _collect_fragments(report: AnalysisReport) -> list[Fragment]:
    fragments: list[Fragment] = []

    findings = (
        report.findings.select_related("source")
        .filter(finding_type=FindingType.SIMILARITY)
        .order_by("start_offset")
    )
    for finding in findings:
        if finding.source is not None and finding.source.is_excluded:
            continue
        text = _trim(finding.text_excerpt)
        if not text:
            continue
        fragments.append(
            Fragment(
                ref=f"sim:{finding.id}",
                kind=FragmentKind.SIMILARITY,
                text=text,
                reason=similarity_reason(finding.source),
                source=finding.source,
                citation=build_citation(finding.source),
                offset=finding.start_offset,
                end=finding.end_offset,
            )
        )

    pieces = report.ai_classifier_flagged_pieces
    if pieces is not None:
        for index, piece in enumerate(pieces):
            fragments.append(
                Fragment(ref=f"iap:{index}", kind=FragmentKind.AI, text=_trim(piece["text"]), reason=AI_REASON)
            )
    else:
        for finding in report.findings.filter(finding_type=FindingType.AI_GENERATED).order_by("start_offset"):
            fragments.append(
                Fragment(ref=f"ia:{finding.id}", kind=FragmentKind.AI, text=_trim(finding.text_excerpt), reason=AI_REASON, offset=finding.start_offset)
            )

    return fragments


def get_fragment(report: AnalysisReport, ref: str) -> Fragment:
    for fragment in list_fragments(report):
        if fragment.ref == ref:
            return fragment
    raise AssistantFragmentError("El fragmento ya no está en el reporte. Actualiza la página.")


# --------------------------------------------------------------------------
# Cita APA sugerida
# --------------------------------------------------------------------------

_YEAR = re.compile(r"(19|20)\d{2}")


def _apa_author(name: str) -> str:
    """«Pérez Gómez, Ana María» -> «Pérez Gómez, A. M.»."""
    name = name.strip()
    if "," not in name:
        return name
    surname, given = (part.strip() for part in name.split(",", 1))
    initials = " ".join(f"{word[0]}." for word in given.split() if word)
    return f"{surname}, {initials}".strip().rstrip(",")


def _split_authors(raw: str) -> list[str]:
    return [part.strip() for part in re.split(r"[;\n|]+", raw or "") if part.strip()]


def _in_text(authors: list[str], year: str) -> str:
    surnames = [author.split(",")[0].strip() for author in authors]
    if not surnames:
        return ""
    if len(surnames) == 1:
        who = surnames[0]
    elif len(surnames) == 2:
        who = f"{surnames[0]} y {surnames[1]}"
    else:
        who = f"{surnames[0]} et al."
    return f"({who}, {year})"


def build_citation(source: ReportSource | None) -> dict:
    """
    Cita APA 7 sugerida a partir de lo que el sistema sabe de la fuente.
    Siempre se acompaña de un aviso: el alumno debe verificarla en el original.
    """
    if source is None:
        return {}

    note = "Verifica autor, año y título en la fuente original antes de usarla."

    if source.is_oai:
        record = OaiRecord.objects.filter(
            oai_identifier=(source.metadata or {}).get("oai_identifier", "")
        ).first()
        authors = _split_authors(record.authors if record else "")
        year_match = _YEAR.search(record.source_date if record else "")
        year = year_match.group(0) if year_match else "s. f."
        apa_authors = [_apa_author(author) for author in authors]
        if len(apa_authors) > 1:
            author_text = ", ".join(apa_authors[:-1]) + " y " + apa_authors[-1]
        else:
            author_text = apa_authors[0] if apa_authors else ""
        title = source.display_title
        repository = source.display_subtitle
        url = source.link_url
        head = f"{author_text} ({year}). " if author_text else f"{title}. ({year}). "
        body = f"{title} [Tesis]. " if author_text else "[Tesis]. "
        reference = f"{head}{body}{repository}.{(' ' + url) if url else ''}"
        in_text = _in_text(authors, year) or f"({title[:40]}, {year})"
        return {"reference": reference, "in_text": in_text, "note": note}

    if source.is_web:
        title = source.display_title
        reference = f"{title}. (s. f.). {source.domain}.{(' ' + source.url) if source.url else ''}"
        return {
            "reference": reference,
            "in_text": f"({title[:40]}, s. f.)",
            "note": note + " Las páginas web suelen indicar autor y fecha al pie o al inicio.",
        }

    return {
        "reference": "",
        "in_text": "",
        "note": (
            "La coincidencia es con un trabajo interno de la institución, que no es público. "
            "Consulta con tu docente: si es una versión anterior tuya o de tu grupo, "
            "díselo para que lo revise."
        ),
    }


# --------------------------------------------------------------------------
# Comparación lado a lado
# --------------------------------------------------------------------------


def word_diff(original: str, proposal: str) -> dict:
    """
    Segmentos para pintar el original (palabras quitadas) y la propuesta
    (palabras nuevas). Cada segmento es {"text", "changed"}.
    """
    left_words = original.split()
    right_words = proposal.split()
    matcher = difflib.SequenceMatcher(a=left_words, b=right_words, autojunk=False)
    left: list[dict] = []
    right: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if i2 > i1:
            left.append({"text": " ".join(left_words[i1:i2]), "changed": tag != "equal"})
        if j2 > j1:
            right.append({"text": " ".join(right_words[j1:j2]), "changed": tag != "equal"})
    return {"left": left, "right": right}


# --------------------------------------------------------------------------
# Consulta
# --------------------------------------------------------------------------


def _clean_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()][:8]


def normalize_answer(data: dict, mode: str) -> dict:
    proposal = str(data.get("propuesta") or "").strip()
    if mode == AssistantMode.GUIDANCE:
        proposal = ""
    return {
        "explicacion": str(data.get("explicacion") or "").strip(),
        "propuesta": proposal,
        "terminos_clave": _clean_list(data.get("terminos_clave")),
        "sugerencias": _clean_list(data.get("sugerencias")),
    }


class WritingAssistantService:
    """Única entrada para pedir una sugerencia: valida, consulta y registra."""

    @staticmethod
    def request(*, user: User, document: Document, report: AnalysisReport, ref: str, mode: str) -> AssistantUsage:
        allowance = AssistantPolicy.allowance(user)
        if not allowance.enabled:
            raise AssistantDisabledError(allowance.reason)
        if not allowance.can_use:
            raise AssistantLimitError(
                "Alcanzaste el tope de consultas de este mes. Podrás volver a usarlo el próximo mes."
            )

        fragment = get_fragment(report, ref)
        if mode not in MODES_BY_KIND[fragment.kind]:
            raise AssistantFragmentError("Ese modo no está disponible para este fragmento.")

        citation = fragment.citation or {}
        prompt = build_prompt(
            kind=fragment.kind,
            mode=mode,
            fragment=fragment.text,
            location=fragment.location_text,
            source_title=fragment.source.display_title if fragment.source else "",
            in_text_citation=citation.get("in_text", ""),
            reference=citation.get("reference", ""),
        )

        usage = AssistantUsage(
            user=user,
            document=document,
            fragment_kind=fragment.kind,
            fragment_ref=ref,
            fragment_location=fragment.location_text,
            fragment_text=fragment.text,
            mode=mode,
            source_title=(fragment.source.display_title if fragment.source else "")[:300],
            suggested_citation=citation.get("reference", ""),
        )
        try:
            answer = llm.ask_json(SYSTEM_PROMPT, prompt)
        except AssistantProviderError as exc:
            usage.status = UsageStatus.ERROR
            usage.error_message = str(exc)[:300]
            usage.provider, usage.model_name = llm.provider_settings()[:2] if llm.is_configured() else ("", "")
            usage.save()
            raise

        usage.response = {**normalize_answer(answer.data, mode), "citation": citation, "reason": fragment.reason, "location": fragment.location_text}
        usage.provider = answer.provider
        usage.model_name = answer.model
        usage.save()
        return usage


    @staticmethod
    def summarize(*, user: User, document: Document) -> AssistantUsage:
        """Resumen del documento para que el autor compruebe qué se entiende y qué falta."""
        allowance = AssistantPolicy.allowance(user)
        if not allowance.enabled:
            raise AssistantDisabledError(allowance.reason)
        if not allowance.can_use:
            raise AssistantLimitError(
                "Alcanzaste el tope de consultas de este mes. Podrás volver a usarlo el próximo mes."
            )
        extracted = getattr(document, "extracted_text", None)
        text = re.sub(r"\s+", " ", (extracted.content if extracted else "") or "").strip()
        if len(text) < 200:
            raise AssistantFragmentError("El documento no tiene texto suficiente para resumir.")

        usage = AssistantUsage(
            user=user,
            document=document,
            fragment_kind=FragmentKind.DOCUMENT,
            fragment_ref="doc",
            fragment_text=text[:500],
            mode=AssistantMode.SUMMARY,
        )
        try:
            answer = llm.ask_json(SYSTEM_PROMPT, build_summary_prompt(text[:MAX_SUMMARY_CHARS]))
        except AssistantProviderError as exc:
            usage.status = UsageStatus.ERROR
            usage.error_message = str(exc)[:300]
            usage.save()
            raise
        data = answer.data
        usage.response = {
            "resumen": str(data.get("resumen") or "").strip(),
            "ideas_principales": _clean_list(data.get("ideas_principales")),
            "vacios": _clean_list(data.get("vacios")),
            "truncated": len(text) > MAX_SUMMARY_CHARS,
        }
        usage.provider = answer.provider
        usage.model_name = answer.model
        usage.save()
        return usage


    @classmethod
    def request_batch(
        cls, *, user: User, document: Document, report: AnalysisReport, mode: str, offset: int = 0
    ) -> dict:
        """
        Sugerencias para varios fragmentos con una sola solicitud (una consulta
        del tope mensual). Los fragmentos de posible IA siempre reciben solo
        orientación, sea cual sea el modo elegido.
        """
        allowance = AssistantPolicy.allowance(user)
        if not allowance.enabled:
            raise AssistantDisabledError(allowance.reason)
        if not allowance.can_use:
            raise AssistantLimitError(
                "Alcanzaste el tope de consultas de este mes. Podrás volver a usarlo el próximo mes."
            )
        if mode not in MODES_BY_KIND[FragmentKind.SIMILARITY]:
            raise AssistantFragmentError("Elige una forma de ayuda válida.")

        fragments = list_fragments(report)
        offset = max(offset, 0)
        chunk = fragments[offset : offset + MAX_BATCH_FRAGMENTS]
        if not chunk:
            raise AssistantFragmentError("No hay fragmentos por revisar.")

        items = []
        for fragment in chunk:
            effective = mode if fragment.kind == FragmentKind.SIMILARITY else AssistantMode.GUIDANCE
            citation = fragment.citation or {}
            items.append(
                {
                    "fragment": fragment,
                    "mode": effective,
                    "payload": {
                        "id": fragment.ref,
                        "kind": fragment.kind,
                        "mode": effective,
                        "text": fragment.text,
                        "location": fragment.location_text,
                        "source_title": fragment.source.display_title if fragment.source else "",
                        "in_text": citation.get("in_text", ""),
                        "reference": citation.get("reference", ""),
                    },
                }
            )

        groups = [items[i : i + BATCH_GROUP_SIZE] for i in range(0, len(items), BATCH_GROUP_SIZE)]

        def run(group):
            return llm.ask_json(SYSTEM_PROMPT, build_batch_prompt([g["payload"] for g in group]))

        outcomes: list = []
        with ThreadPoolExecutor(max_workers=min(len(groups), 4)) as pool:
            futures = [pool.submit(run, group) for group in groups]
            for future in futures:
                try:
                    outcomes.append(future.result())
                except AssistantProviderError as exc:
                    outcomes.append(exc)

        if all(isinstance(outcome, AssistantProviderError) for outcome in outcomes):
            error = outcomes[0]
            AssistantUsage.objects.create(
                user=user,
                document=document,
                fragment_kind=FragmentKind.DOCUMENT,
                fragment_ref=f"lote:{offset}",
                fragment_text=f"Sugerencias para {len(chunk)} fragmentos",
                mode=mode,
                status=UsageStatus.ERROR,
                error_message=str(error)[:300],
            )
            raise error

        batch_id = uuid.uuid4()
        results: dict[str, dict] = {}
        failed = 0
        for group, outcome in zip(groups, outcomes):
            if isinstance(outcome, AssistantProviderError):
                failed += len(group)
                continue
            by_id = {
                str(entry.get("id")): entry
                for entry in (outcome.data.get("items") or [])
                if isinstance(entry, dict)
            }
            for item in group:
                fragment = item["fragment"]
                entry = by_id.get(fragment.ref)
                if not entry:
                    failed += 1
                    continue
                citation = fragment.citation or {}
                response = {
                    **normalize_answer(entry, item["mode"]),
                    "citation": citation,
                    "reason": fragment.reason,
                    "location": fragment.location_text,
                }
                AssistantUsage.objects.create(
                    user=user,
                    document=document,
                    batch=batch_id,
                    fragment_kind=fragment.kind,
                    fragment_ref=fragment.ref,
                    fragment_location=fragment.location_text,
                    fragment_text=fragment.text,
                    mode=item["mode"],
                    source_title=(fragment.source.display_title if fragment.source else "")[:300],
                    suggested_citation=citation.get("reference", ""),
                    response=response,
                    provider=outcome.provider,
                    model_name=outcome.model,
                )
                results[fragment.ref] = {
                    "ref": fragment.ref,
                    "mode": item["mode"],
                    "mode_label": AssistantMode(item["mode"]).label,
                    "original": fragment.text,
                    "answer": response,
                    "diff": word_diff(fragment.text, response["propuesta"]) if response["propuesta"] else None,
                }

        return {
            "results": results,
            "failed": failed,
            "processed": len(chunk),
            "total": len(fragments),
            "next_offset": offset + len(chunk) if offset + len(chunk) < len(fragments) else None,
            "start": offset + 1,
            "end": offset + len(chunk),
        }
