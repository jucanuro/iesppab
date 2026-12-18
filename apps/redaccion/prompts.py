"""
Instrucciones del modelo. Regla central del módulo: el asistente ayuda a que
el alumno AVANCE (entender, citar, escribir con su voz). No es un
"humanizador" y nunca usa el detector como objetivo.
"""

from __future__ import annotations

from apps.redaccion.models import AssistantMode, FragmentKind

SYSTEM_PROMPT = """Eres un tutor de redacción académica de un instituto pedagógico peruano. Respondes siempre en español, con tono cercano y respetuoso, dirigido a un estudiante.

Tu propósito es que el estudiante mejore su texto y aprenda a usar sus fuentes con honestidad académica.

Reglas obligatorias:
- Nunca ayudes a ocultar, disfrazar ni evadir detectores de similitud o de IA. No menciones porcentajes, puntajes ni cómo "bajar" un resultado.
- Si un fragmento coincide con una fuente, la solución correcta es citarla (APA 7) y expresar la idea con palabras y estructura propias, conservando los términos técnicos.
- No inventes datos, autores, años ni referencias. Usa solo la fuente que se te indique; si falta información, dilo.
- Conserva el significado original y los términos clave de la disciplina.
- Responde únicamente con un objeto JSON válido, sin texto adicional."""

JSON_SHAPE = """Devuelve exactamente este JSON:
{
  "explicacion": "por qué se marcó el fragmento y qué conviene mejorar (2 a 4 oraciones)",
  "propuesta": "texto propuesto o cadena vacía si este modo no reescribe",
  "terminos_clave": ["términos técnicos que deben conservarse"],
  "sugerencias": ["3 a 5 acciones concretas para que el estudiante mejore por su cuenta"]
}"""

MODE_INSTRUCTIONS = {
    AssistantMode.GUIDANCE: (
        "No reescribas el fragmento: deja \"propuesta\" vacío. Explica por qué se marcó y "
        "da sugerencias concretas para que el estudiante lo mejore con sus propias palabras."
    ),
    AssistantMode.PARAPHRASE_STANDARD: (
        "Propón un parafraseo ESTÁNDAR: cambia la estructura de las oraciones y el "
        "vocabulario común, mantén el registro académico, el significado y los términos "
        "clave. La propuesta debe terminar con la cita en el texto indicada (autor, año)."
    ),
    AssistantMode.PARAPHRASE_FLUENT: (
        "Propón un parafraseo FLUIDO: reorganiza las ideas para que se lean con naturalidad "
        "y cohesión, con conectores adecuados, sin perder precisión ni términos clave. La "
        "propuesta debe incluir la cita en el texto indicada (autor, año)."
    ),
    AssistantMode.GRAMMAR: (
        "Corrige ortografía, puntuación, concordancia y claridad, con cambios mínimos y sin "
        "alterar las ideas. Si el fragmento usa una fuente, la propuesta debe incluir la "
        "cita en el texto indicada."
    ),
}

AI_CONTEXT = (
    "Un detector automático señaló este fragmento como posible texto generado por IA. "
    "Esa señal es indicativa y no es prueba. No reescribas el texto. Explica qué rasgos "
    "suelen hacer que un texto parezca poco personal (ideas genéricas, sin ejemplos ni "
    "datos del contexto del estudiante, sin fuentes) y sugiere cómo el estudiante puede "
    "aportar su propia experiencia, análisis, ejemplos del aula y fuentes citadas."
)


def build_prompt(
    *,
    kind: str,
    mode: str,
    fragment: str,
    location: str = "",
    source_title: str = "",
    in_text_citation: str = "",
    reference: str = "",
) -> str:
    lines = []
    if kind == FragmentKind.SIMILARITY:
        lines.append("El fragmento coincide con una fuente detectada por el sistema.")
        if source_title:
            lines.append(f"Fuente detectada: {source_title}")
        if in_text_citation:
            lines.append(f"Cita en el texto sugerida: {in_text_citation}")
        if reference:
            lines.append(f"Referencia sugerida: {reference}")
        lines.append(
            "El estudiante pudo haber usado la fuente sin saberlo: explícale que debe "
            "citarla y escribir la idea con su propia estructura."
        )
    else:
        lines.append(AI_CONTEXT)
    if location:
        lines.append(f"Ubicación en el documento: {location}")
    lines.append("")
    lines.append(f"Modo: {MODE_INSTRUCTIONS[mode]}")
    lines.append("")
    lines.append("Fragmento del estudiante (entre triples comillas):")
    lines.append(f'"""{fragment}"""')
    lines.append("")
    lines.append(JSON_SHAPE)
    return "\n".join(lines)


SUMMARY_SHAPE = """Devuelve exactamente este JSON:
{
  "resumen": "resumen de 4 a 6 oraciones del contenido del documento",
  "ideas_principales": ["3 a 6 ideas centrales, una oración cada una"],
  "vacios": ["2 a 4 aspectos que el texto desarrolla poco y que el estudiante podría reforzar con su propio análisis o con fuentes citadas"]
}"""


def build_summary_prompt(text: str) -> str:
    return (
        "Resume el siguiente trabajo académico para que su autor compruebe si sus ideas "
        "centrales se entienden y detecte qué le falta desarrollar. No reescribas el "
        "trabajo ni inventes contenido que no esté en el texto.\n\n"
        f'Texto (entre triples comillas):\n"""{text}"""\n\n{SUMMARY_SHAPE}'
    )


BATCH_SHAPE = """Devuelve exactamente este JSON, con un elemento por fragmento y el mismo "id" que recibiste:
{
  "items": [
    {
      "id": "id del fragmento",
      "explicacion": "por qué se marcó y qué conviene mejorar (2 a 3 oraciones)",
      "propuesta": "texto propuesto o cadena vacía si el modo no reescribe",
      "terminos_clave": ["términos técnicos que deben conservarse"],
      "sugerencias": ["2 a 4 acciones concretas para que el estudiante mejore por su cuenta"]
    }
  ]
}"""


def build_batch_prompt(items: list[dict]) -> str:
    """Cada item: id, kind, mode, text, location, source_title, in_text, reference."""
    blocks = []
    for item in items:
        lines = [f'--- Fragmento id="{item["id"]}" ---']
        if item["kind"] == FragmentKind.SIMILARITY:
            lines.append("Coincide con una fuente detectada por el sistema.")
            if item.get("source_title"):
                lines.append(f"Fuente detectada: {item['source_title']}")
            if item.get("in_text"):
                lines.append(f"Cita en el texto sugerida: {item['in_text']}")
            if item.get("reference"):
                lines.append(f"Referencia sugerida: {item['reference']}")
        else:
            lines.append(AI_CONTEXT)
        if item.get("location"):
            lines.append(f"Ubicación en el documento: {item['location']}")
        lines.append(f"Modo: {MODE_INSTRUCTIONS[item['mode']]}")
        lines.append(f'Texto del estudiante: """{item["text"]}"""')
        blocks.append("\n".join(lines))
    return (
        "Atiende cada fragmento por separado, con las reglas de su modo.\n\n"
        + "\n\n".join(blocks)
        + "\n\n"
        + BATCH_SHAPE
    )
