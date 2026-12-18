"""
Ubicación de un fragmento dentro del documento: sección (título más cercano
hacia arriba) y número de párrafo. El texto guardado no conserva las páginas
(el extractor las une), así que no se afirma un número de página.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_BREAK = re.compile(r"\n\s*\n")
_NUMBERED = re.compile(r"^\s*((\d+(\.\d+)*[.)]?)|([IVXLC]+[.)])|(cap[ií]tulo\s+\w+))\s+\S", re.IGNORECASE)


@dataclass(frozen=True)
class Block:
    start: int
    end: int
    text: str
    is_heading: bool


def looks_like_heading(text: str) -> bool:
    text = text.strip()
    words = text.split()
    if not words or len(words) > 12 or len(text) > 90:
        return False
    if text.endswith((".", ",", ";")) and not _NUMBERED.match(text):
        return False
    # Portadas y listas de nombres («AUTOR : APELLIDO, Nombre») no son secciones.
    if ":" in text or "," in text:
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    mostly_upper = sum(c.isupper() for c in letters) / len(letters) > 0.7
    return bool(mostly_upper or _NUMBERED.match(text) or (len(words) <= 6 and not text.endswith(".")))


def split_blocks(content: str) -> list[Block]:
    pieces = _BREAK.split(content)
    if len(pieces) <= 1:
        pieces = content.split("\n")
    blocks: list[Block] = []
    cursor = 0
    for piece in pieces:
        start = content.find(piece, cursor) if piece else cursor
        if start < 0:
            start = cursor
        end = start + len(piece)
        cursor = end
        if piece.strip():
            blocks.append(Block(start, end, piece.strip(), looks_like_heading(piece)))
    return blocks


def locate(blocks: list[Block], offset: int) -> dict:
    """Sección y párrafo (de la sección y del documento) donde cae `offset`."""
    section = ""
    in_section = 0
    overall = 0
    total = sum(not b.is_heading for b in blocks)
    for block in blocks:
        if block.is_heading:
            if block.start <= offset:
                section = block.text
                in_section = 0
            continue
        overall += 1
        in_section += 1
        if block.start <= offset < block.end + 1:
            return {
                "section": section[:80],
                "paragraph_in_section": in_section,
                "paragraph": overall,
                "total": total,
                "starts_with": " ".join(block.text.split()[:8]),
            }
    return {}


def describe(loc: dict) -> str:
    if not loc:
        return ""
    where = f"Sección «{loc['section']}», " if loc.get("section") else ""
    text = f"{where}párrafo {loc['paragraph_in_section'] if loc.get('section') else loc['paragraph']}"
    text += f" (párrafo {loc['paragraph']} de {loc['total']} del documento)"
    return text


MIN_PROSE_WORDS = 40


def body_start(blocks: list[Block]) -> int:
    """
    Offset donde empieza el cuerpo del trabajo: el primer párrafo de prosa (40+
    palabras). Lo anterior es portada, dedicatoria o índice: no se sugiere nada ahí.
    """
    for block in blocks:
        if not block.is_heading and len(block.text.split()) >= MIN_PROSE_WORDS:
            return block.start
    return 0
