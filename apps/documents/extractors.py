from __future__ import annotations

import logging
import re
import unicodedata
import statistics
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from docx import Document as DocxDocument
from docx.table import Table
from pypdf import PdfReader

from apps.documents.models import Document, DocumentText

logger = logging.getLogger(__name__)


# --- Normalización del texto de PDF ---
#
# pypdf devuelve cada línea VISUAL de la página con su propio "\n", el
# número de página y los encabezados/pies repetidos en medio del texto, y
# las palabras cortadas con guion al final de línea. GPT-2 lee todo eso:
# la misma tesis daba ~60 % de IA en DOCX y ~5-10 % en PDF, y los saltos
# también parten frases en la búsqueda web. Aquí se reconstruyen los
# párrafos para que el PDF quede con la misma forma que ya produce el DOCX
# (un párrafo por bloque, separados por "\n\n").

# Un encabezado/pie se repite en el borde de al menos esta fracción de las
# páginas (y en un mínimo de PDF_RUNNING_MIN_PAGES).
PDF_RUNNING_MIN_PAGE_RATIO = 0.3
PDF_RUNNING_MIN_PAGES = 3
# Líneas del borde superior/inferior de cada página donde se buscan.
PDF_RUNNING_EDGE_LINES = 2
PDF_RUNNING_MAX_CHARS = 120

# Una línea es "corta" (posible fin de párrafo o título) si mide menos de
# esta fracción del ancho típico de las líneas de su página.
PDF_SHORT_LINE_RATIO = 0.75
# Un título que encabeza la prosa siguiente no pasa de este largo.
PDF_HEADING_MAX_CHARS = 100
# Sangría (espacios al inicio) que marca el comienzo de un párrafo.
PDF_INDENT_MIN_SPACES = 3

_PDF_PAGE_NUMBER_RE = re.compile(
    r"^[\W_]*(?:p[áa]g(?:ina)?\.?\s*)?(?:\d{1,4}|[ivxlc]{1,6})"
    r"(?:\s*(?:de|/)\s*\d{1,4})?[\W_]*$",
    re.IGNORECASE,
)
# Viñetas, numeraciones ("1.", "2.3.", "a)", "IV.") y rótulos de tablas o
# figuras: siempre empiezan un bloque nuevo.
_PDF_BLOCK_START_RE = re.compile(
    r"^(?:[•●▪◦■□➢►✓*\-–—]\s*|\d+(?:\.\d+)*\.?\)?\s|[a-zA-Z]\)\s|"
    r"[IVX]+\.\s|(?:Tabla|Figura|Cuadro|Gráfico|Anexo)\s+\d)"
)
_PDF_SENTENCE_END = (".", ":", "?", "!", ";", "»", "”", '"', ")")
_PDF_DIGITS_RE = re.compile(r"\d+")


def _running_line_key(line: str) -> str:
    return _PDF_DIGITS_RE.sub("#", " ".join(line.split()).lower())


def _strip_page_furniture(pages: list[list[str]]) -> list[list[str]]:
    """
    Quita números de página y encabezados/pies repetidos. Solo mira las
    primeras y últimas `PDF_RUNNING_EDGE_LINES` líneas no vacías de cada
    página: ahí vive el mobiliario de página, y una línea repetida en medio
    del cuerpo (una etiqueta de escala, un subtítulo) no se toca.
    """
    def edge_indices(lines: list[str]) -> list[int]:
        filled = [index for index, line in enumerate(lines) if line.strip()]
        edge = PDF_RUNNING_EDGE_LINES
        return sorted(set(filled[:edge] + filled[-edge:]))

    counts: dict[str, int] = {}
    for lines in pages:
        for key in {_running_line_key(lines[i]) for i in edge_indices(lines)}:
            counts[key] = counts.get(key, 0) + 1

    min_pages = max(PDF_RUNNING_MIN_PAGES, len(pages) * PDF_RUNNING_MIN_PAGE_RATIO)
    running = {
        key
        for key, count in counts.items()
        if count >= min_pages and len(key) <= PDF_RUNNING_MAX_CHARS
    }

    cleaned = []
    for lines in pages:
        drop = {
            index
            for index in edge_indices(lines)
            if _PDF_PAGE_NUMBER_RE.match(lines[index].strip())
            or _running_line_key(lines[index]) in running
        }
        cleaned.append([line for i, line in enumerate(lines) if i not in drop])

    return cleaned


def _join_hyphenated(previous: str, line: str) -> str | None:
    """'investi-' + 'gación' -> 'investigación'; None si no hay corte."""
    if (
        len(previous) >= 2
        and previous[-1] in "-‐"
        and previous[-2].isalpha()
        and line[:1].islower()
    ):
        return previous[:-1] + line
    return None


def _page_paragraphs(lines: list[str]) -> list[list]:
    """
    Párrafos de una página como pares [texto, líneas originales unidas].
    """
    widths = sorted(len(line.strip()) for line in lines if line.strip())
    if not widths:
        return []

    # Ancho de una línea "llena": percentil 75, para que los títulos y los
    # finales de párrafo (cortos) no lo arrastren hacia abajo.
    full_width = widths[(len(widths) * 3) // 4 - (1 if len(widths) % 4 == 0 else 0)]
    paragraphs: list[list] = []
    current: list | None = None
    previous = ""

    for raw_line in lines:
        line = raw_line.strip()

        if not line:
            if current:
                paragraphs.append(current)
            current, previous = None, ""
            continue

        if current:
            joined = _join_hyphenated(current[0], line)
            if joined is not None:
                current = [joined, current[1] + 1]
                previous = line
                continue

            indent = len(raw_line) - len(raw_line.lstrip(" "))
            previous_short = len(previous) < full_width * PDF_SHORT_LINE_RATIO
            new_block = (
                indent >= PDF_INDENT_MIN_SPACES
                or _PDF_BLOCK_START_RE.match(line)
                # Fin de párrafo: la línea anterior quedó corta y cerró
                # una oración.
                or (previous_short and previous.endswith(_PDF_SENTENCE_END))
                # Título: línea corta sin puntuación seguida de mayúscula.
                or (
                    previous_short
                    and not previous.endswith((",", "-"))
                    and line[:1].isupper()
                )
            )

            if not new_block:
                current = [f"{current[0]} {line}", current[1] + 1]
                previous = line
                continue

            paragraphs.append(current)

        current = [line, 1]
        previous = line

    if current:
        paragraphs.append(current)

    return paragraphs


def normalize_pdf_pages(pages_text: list[str]) -> str:
    """
    Texto de un PDF (una entrada por página) con los párrafos
    reconstruidos: sin números de página ni encabezados/pies repetidos, sin
    guiones de corte y con las líneas de un mismo párrafo unidas, también
    entre páginas cuando el párrafo continúa en la siguiente.

    Las líneas que quedan solas (títulos, entradas del índice, viñetas,
    filas de tablas, portada) se agrupan entre sí con "\n" en un mismo
    bloque, como venían del PDF: el filtro académico reconoce portadas e
    índices por rachas de líneas cortas dentro de un párrafo. Solo la
    prosa reconstruida va separada por "\n\n".
    """
    pages = _strip_page_furniture([text.split("\n") for text in pages_text])
    paragraphs: list[list] = []

    for lines in pages:
        page_paragraphs = _page_paragraphs(lines)
        if not page_paragraphs:
            continue

        first = page_paragraphs[0]
        if paragraphs and not paragraphs[-1][0].endswith(_PDF_SENTENCE_END):
            last = paragraphs[-1]
            joined = _join_hyphenated(last[0], first[0])
            if joined is None and first[0][:1].islower():
                joined = f"{last[0]} {first[0]}"
            if joined is not None:
                paragraphs[-1] = [joined, last[1] + first[1]]
                page_paragraphs = page_paragraphs[1:]

        paragraphs.extend(page_paragraphs)

    blocks: list[str] = []
    previous_single = False

    for text, line_count in paragraphs:
        single = line_count == 1

        if single and previous_single:
            blocks[-1] = f"{blocks[-1]}\n{text}"
        elif not single and previous_single and blocks:
            # Un título suelto ("Resumen", "Dedicatoria", "2.1. Bases
            # teóricas") encabeza la prosa que le sigue, en el mismo
            # párrafo: el filtro académico descarta secciones no académicas
            # mirando la primera línea del párrafo.
            *rest, heading = blocks[-1].split("\n")
            if len(heading) <= PDF_HEADING_MAX_CHARS and not heading.endswith(
                _PDF_SENTENCE_END
            ):
                if rest:
                    blocks[-1] = "\n".join(rest)
                    blocks.append(f"{heading}\n{text}")
                else:
                    blocks[-1] = f"{heading}\n{text}"
            else:
                blocks.append(text)
        else:
            blocks.append(text)

        previous_single = single

    return rejoin_split_words("\n\n".join(blocks))


# --- Palabras partidas por un espacio dentro de la palabra ---
#
# Algunos PDF (sobre todo los exportados con espaciado entre letras) hacen
# que pypdf meta un espacio en medio de la palabra: "co mprensión",
# "es tá", "comprende r", "cuent a", "eval uar". Esas palabras rotas
# arruinan las frases que se buscan en la web (nunca coinciden con nada),
# la comparación interna y el texto que ve el clasificador de IA (que
# además descarta los trozos con letras sueltas). Se unen dos o tres
# trozos seguidos cuando la palabra unida aparece entera en otra parte del
# MISMO documento y al menos uno de los trozos no es una palabra corriente:
# así "a sí" o "si no", que son español correcto, no se tocan.
SPLIT_WORD_MAX_PARTS = 3
# Palabras cortas y funcionales que, solas, son español correcto.
_COMMON_SPANISH_WORDS = frozenset(
    """
    a al ante bajo cabe con contra de del desde durante en entre hacia hasta
    mediante para por según sin so sobre tras versus vía
    e o u y ni que si no sí ya mas más pero sino aun aún tan tanto como
    cuando donde mientras porque pues luego
    el la lo los las un una uno unos unas
    yo tú él ella ello nos vos os les le me te se mi mis tu tus su sus
    este esta esto estos estas ese esa eso esos esas aquel aquella
    es son era ser fue han ha he hay va van da dan
    muy poco poca bien mal casi solo sólo todo toda todos todas otro otra
    cada cual cuál qué quién quien demás vez veces parte modo
    """.split()
)
_LETTER_TOKEN_RE = re.compile(r"[^\W\d_]+")
# Un trozo: puntuación delante (solo el primero), letras, puntuación detrás
# (solo el último).
_SPLIT_PART_RE = re.compile(r"([^\w\s]*)([^\W\d_]+)([^\w\s]*)")


def rejoin_split_words(text: str) -> str:
    """Une palabras partidas por un espacio interno (ver arriba)."""
    vocabulary: dict[str, int] = {}
    for token in _LETTER_TOKEN_RE.findall(text):
        key = token.lower()
        vocabulary[key] = vocabulary.get(key, 0) + 1

    def is_fragment(word: str, candidate: str) -> bool:
        # No es palabra corriente y es corta o no aparece más veces sola
        # que la palabra unida ("medio ambiente" con "medio" frecuente no
        # se toca).
        key = word.lower()
        if key in _COMMON_SPANISH_WORDS:
            return False
        return len(key) <= 3 or vocabulary.get(key, 0) <= vocabulary.get(candidate, 0)

    def try_join(tokens: list[str]) -> str | None:
        matches = [_SPLIT_PART_RE.fullmatch(token) for token in tokens]
        if not all(matches):
            return None
        last = len(tokens) - 1
        for index, match in enumerate(matches):
            if (index > 0 and match.group(1)) or (index < last and match.group(3)):
                return None
            # Sin mayúscula en medio: "San Miguel" no se une.
            if index > 0 and not match.group(2)[:1].islower():
                return None
        words = [match.group(2) for match in matches]
        candidate = "".join(words).lower()
        if vocabulary.get(candidate, 0) < 1:
            return None
        if not any(is_fragment(word, candidate) for word in words):
            return None
        return matches[0].group(1) + "".join(words) + matches[-1].group(3)

    def fix_line(line: str) -> str:
        tokens = line.split(" ")
        result: list[str] = []
        i = 0
        while i < len(tokens):
            for size in range(SPLIT_WORD_MAX_PARTS, 1, -1):
                if i + size <= len(tokens):
                    joined = try_join(tokens[i:i + size])
                    if joined is not None:
                        result.append(joined)
                        i += size
                        break
            else:
                result.append(tokens[i])
                i += 1
        return " ".join(result)

    return "\n".join(fix_line(line) for line in text.split("\n"))


# Un PDF de Google Docs (y algunos exportados desde Word) coloca cada palabra
# como un fragmento de texto aparte: pypdf devuelve una palabra por línea y
# el texto queda inservible para el clasificador y la similitud. Si la
# mediana de palabras por línea de una página es <= este valor, se reextrae
# con el modo "layout" y, si aun así sigue partida, se unen las líneas.
PDF_SPLIT_MEDIAN_WORDS = 2
# Páginas con menos líneas que esto no sirven para medir (portadas casi vacías).
PDF_SPLIT_MIN_LINES = 5
# Fracción mínima de las palabras crudas que debe conservar el modo layout.
PDF_LAYOUT_MIN_WORD_RATIO = 0.9


def _median_words_per_line(text: str) -> float:
    counts = [len(line.split()) for line in text.split("\n") if line.strip()]
    return float(statistics.median(counts)) if counts else 0.0


# Relación saltos de línea / caracteres a partir de la cual el texto completo
# se considera partido (sano ≈ 0,01; palabra por línea ≈ 0,1).
DAMAGED_NEWLINE_RATIO = 0.05


def text_damage_metrics(content: str) -> dict:
    """Líneas, mediana de palabras por línea y palabras del texto guardado."""
    lines = [line for line in content.split("\n") if line.strip()]
    return {
        "lines": len(lines),
        "median": _median_words_per_line(content),
        "words": len(content.split()),
        "newline_ratio": content.count("\n") / len(content) if content else 0.0,
    }


def is_damaged_text(content: str, threshold: float = PDF_SPLIT_MEDIAN_WORDS) -> bool:
    """
    Detecta el texto de una palabra por línea ya guardado: mediana de palabras
    por línea <= `threshold` (con líneas suficientes) o proporción de saltos
    anómala. Misma regla que `audit_extraccion` y `reextraer_textos`.
    """
    metrics = text_damage_metrics(content)
    if metrics["lines"] < PDF_SPLIT_MIN_LINES:
        return False
    return (
        metrics["median"] <= threshold
        or metrics["newline_ratio"] > DAMAGED_NEWLINE_RATIO
    )


def _is_split_page(text: str) -> bool:
    lines = [line for line in text.split("\n") if line.strip()]
    return (
        len(lines) >= PDF_SPLIT_MIN_LINES
        and _median_words_per_line(text) <= PDF_SPLIT_MEDIAN_WORDS
    )


def _tidy_layout_text(text: str) -> str:
    """
    El modo layout rellena con espacios para imitar las columnas: se quita la
    sangría común de la página (si no, cada línea parecería un párrafo nuevo)
    y se colapsan los espacios repetidos dentro de cada línea.
    """
    lines = text.split("\n")
    margin = min(
        (len(line) - len(line.lstrip(" ")) for line in lines if line.strip()),
        default=0,
    )
    tidy = []
    for line in lines:
        body = line[margin:]
        indent = len(body) - len(body.lstrip(" "))
        tidy.append(" " * indent + re.sub(r" {2,}", " ", body.lstrip(" ")))
    return "\n".join(tidy)


def _join_split_lines(text: str) -> str:
    """Une las líneas sueltas en párrafos; los saltos dobles reales se conservan."""
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        joined = " ".join(block.split())
        if joined:
            paragraphs.append(joined)
    return "\n\n".join(paragraphs)


def _recover_split_page(page, raw_text: str) -> str:
    try:
        layout = _tidy_layout_text(page.extract_text(extraction_mode="layout") or "")
    except Exception:
        logger.warning("No se pudo reextraer la página en modo layout.", exc_info=True)
        layout = ""

    # El modo layout a veces pega palabras contiguas: si pierde palabras
    # respecto a la lectura cruda, no es de fiar y se prefiere unir esta.
    layout_ok = (
        len(layout.split()) >= len(raw_text.split()) * PDF_LAYOUT_MIN_WORD_RATIO
    )

    if layout_ok and not _is_split_page(normalize_pdf_pages([layout])):
        return layout

    return _join_split_lines(raw_text)


def read_pdf_pages(file_obj) -> list[str]:
    """
    Texto crudo de cada página. Lo comparten la extracción de documentos y
    la cosecha de texto completo OAI, para que ambas lean el PDF igual.
    Las páginas con una palabra por línea se recuperan aquí (ver arriba).
    """
    pages = []
    for page in PdfReader(file_obj).pages:
        text = page.extract_text() or ""
        if _is_split_page(text):
            text = _recover_split_page(page, text)
        pages.append(text)
    return pages


class TextExtractionError(Exception):
    """
    Error controlado durante extracción de texto.
    """

    pass


@dataclass(frozen=True)
class ExtractedTextResult:
    content: str
    word_count: int
    character_count: int
    extraction_engine: str


class DocumentTextExtractor:
    """
    Extrae texto desde documentos PDF o DOCX.
    """

    PDF_MIME = "application/pdf"
    DOCX_MIME = (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document"
    )

    @transaction.atomic
    def extract_and_save(self, document: Document) -> DocumentText:
        result = self.extract(document=document)

        document_text, _ = DocumentText.objects.update_or_create(
            document=document,
            defaults={
                "content": result.content,
                "word_count": result.word_count,
                "character_count": result.character_count,
                "extraction_engine": result.extraction_engine,
                "extracted_at": timezone.now(),
            },
        )

        logger.info(
            "Texto extraído correctamente. document_id=%s words=%s",
            document.id,
            result.word_count,
        )

        return document_text

    def repair_if_damaged(
        self, document: Document, existing: DocumentText | None
    ) -> tuple[DocumentText | None, str]:
        """
        Devuelve (texto, estado): "sano", "reparado", "danado" (no se pudo
        reparar: sin archivo o falla la extracción) o "ausente" (sin texto).
        Idempotente: un texto ya sano no se toca.
        """
        if existing is None:
            return None, "ausente"
        if not is_damaged_text(existing.content):
            return existing, "sano"
        if not document.original_file:
            logger.warning(
                "Texto guardado dañado y sin archivo original. document_id=%s",
                document.id,
            )
            return existing, "danado"
        try:
            repaired = self.extract_and_save(document=document)
        except Exception:
            logger.warning(
                "No se pudo reextraer el texto dañado. document_id=%s",
                document.id,
                exc_info=True,
            )
            return existing, "danado"
        if is_damaged_text(repaired.content):
            return repaired, "danado"
        logger.info(
            "Texto dañado reparado reextrayendo del archivo original. "
            "document_id=%s palabras=%s",
            document.id,
            repaired.word_count,
        )
        return repaired, "reparado"

    def extract(self, document: Document) -> ExtractedTextResult:
        if document.mime_type == self.PDF_MIME:
            raw_text = self._extract_pdf(document=document)
            engine = "pypdf"

        elif document.mime_type == self.DOCX_MIME:
            raw_text = self._extract_docx(document=document)
            engine = "python-docx"

        else:
            raise TextExtractionError(
                "Formato no soportado para extracción de texto."
            )

        content = self._normalize_text(raw_text)

        if len(content) < 100:
            raise TextExtractionError(
                "No se pudo extraer suficiente texto del documento."
            )

        words = re.findall(r"\b\w+\b", content, flags=re.UNICODE)

        return ExtractedTextResult(
            content=content,
            word_count=len(words),
            character_count=len(content),
            extraction_engine=engine,
        )

    def _extract_pdf(self, document: Document) -> str:
        try:
            with document.original_file.open("rb") as file_obj:
                return normalize_pdf_pages(read_pdf_pages(file_obj))

        except Exception as exc:
            logger.exception(
                "Error extrayendo PDF. document_id=%s",
                document.id,
            )
            raise TextExtractionError(
                "No se pudo extraer texto del PDF."
            ) from exc

    def _extract_docx(self, document: Document) -> str:
        try:
            with document.original_file.open("rb") as file_obj:
                docx = DocxDocument(file_obj)
                parts: list[str] = []

                # Párrafos y tablas en el orden real del cuerpo: antes las
                # tablas iban todas al final y el texto de una tabla quedaba
                # lejos del párrafo que la presenta (offsets, tramos de la
                # búsqueda web y segmentos de IA desplazados).
                for block in docx.iter_inner_content():
                    if isinstance(block, Table):
                        parts.extend(self._docx_table_rows(block))
                    elif block.text.strip():
                        parts.append(block.text.strip())

                # Cada párrafo de Word va separado por una línea en blanco:
                # el filtro académico, la detección de IA y la búsqueda web
                # parten el texto en párrafos por "\n\n". Con un solo "\n"
                # todo el DOCX quedaba como UN párrafo.
                return "\n\n".join(parts)

        except Exception as exc:
            logger.exception(
                "Error extrayendo DOCX. document_id=%s",
                document.id,
            )
            raise TextExtractionError(
                "No se pudo extraer texto del DOCX."
            ) from exc

    def _docx_table_rows(self, table: Table) -> list[str]:
        """
        Una línea por fila. `row.cells` repite la misma celda por cada
        columna que abarca una combinación horizontal y por cada fila de una
        combinación vertical: cada celda se escribe solo la primera vez, si
        no su texto se duplicaba y contaba doble en la similitud.
        """
        # Se guardan los elementos (no su id()): así siguen vivos y lxml
        # devuelve el mismo objeto para la misma celda.
        seen_cells: set = set()
        rows: list[str] = []

        for row in table.rows:
            row_cells: list[str] = []

            for cell in row.cells:
                if cell._tc in seen_cells:
                    continue

                seen_cells.add(cell._tc)

                if cell.text.strip():
                    row_cells.append(cell.text.strip())

            if row_cells:
                rows.append(" ".join(row_cells))

        return rows

    # Caracteres invisibles que rompen palabras sin verse (anti-detección).
    _INVISIBLE_RE = re.compile(
        "[\u200b\u200c\u200d\u2060\u00ad\ufeff"
        "\x01-\x08\x0b\x0c\x0e-\x1f\x7f]"
    )
    # Homóglifos cirílicos/griegos frecuentes -> letra latina.
    _HOMOGLYPHS = {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
        "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g",
        "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
        "Р": "P", "С": "C", "Т": "T", "Х": "X", "І": "I", "Ѕ": "S", "Ј": "J",
        "ο": "o", "ν": "v", "ρ": "p", "α": "a", "ι": "i", "κ": "k", "τ": "t",
        "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K",
        "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    }
    _HOMOGLYPH_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

    def _replace_homoglyphs(self, text: str) -> str:
        """Cambia homóglifos solo dentro de palabras que mezclan latino con
        cirílico/griego; una palabra totalmente cirílica/griega se respeta."""
        def fix(match):
            word = match.group(0)
            if not any(ch in self._HOMOGLYPHS for ch in word):
                return word
            has_latin = any(
                "LATIN" in unicodedata.name(ch, "")
                for ch in word
                if ch not in self._HOMOGLYPHS
            )
            if not has_latin:
                return word
            return "".join(self._HOMOGLYPHS.get(ch, ch) for ch in word)

        return self._HOMOGLYPH_WORD_RE.sub(fix, text)

    def _normalize_text(self, text: str) -> str:
        text = text.replace("\x00", " ")
        text = self._INVISIBLE_RE.sub("", text)
        text = self._replace_homoglyphs(text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()