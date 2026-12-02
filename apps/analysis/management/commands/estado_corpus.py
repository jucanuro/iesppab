"""Resumen del corpus de comparación: cuánto hay y de dónde viene.

Sirve para decidir si una base (local o respaldo) vale la pena copiarla al
servidor nuevo antes de volver a cosechar.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.analysis.models import (
    DocumentFingerprint,
    OaiFullText,
    OaiFullTextChunk,
    OaiFullTextStatus,
    OaiRecord,
)
from apps.documents.models import Document


class Command(BaseCommand):
    help = "Muestra cuántas tesis, textos completos y huellas tiene la base actual."

    def handle(self, *args, **options) -> None:
        self.stdout.write("Registros OAI por repositorio (fichas / texto completo OK):")
        ok_por_repo = dict(
            OaiFullText.objects.filter(status=OaiFullTextStatus.OK)
            .values_list("record__repository_name")
            .annotate(n=Count("id"))
        )
        filas = (
            OaiRecord.objects.values_list("repository_name")
            .annotate(n=Count("id"))
            .order_by("-n")
        )
        for nombre, total in filas:
            self.stdout.write(f"  {nombre:<45} {total:>7} / {ok_por_repo.get(nombre, 0):>6}")
        if not filas:
            self.stdout.write("  (ninguno)")

        self.stdout.write("Texto completo por estado:")
        for estado, total in (
            OaiFullText.objects.values_list("status").annotate(n=Count("id")).order_by("-n")
        ):
            self.stdout.write(f"  {estado:<20} {total:>7}")
        self.stdout.write(f"Bloques de texto completo: {OaiFullTextChunk.objects.count()}")

        self.stdout.write("Huellas por tipo:")
        for tipo, total in (
            DocumentFingerprint.objects.values_list("source_type")
            .annotate(n=Count("id"))
            .order_by("-n")
        ):
            self.stdout.write(f"  {tipo:<20} {total:>10}")
        self.stdout.write(f"Documentos propios subidos: {Document.objects.count()}")
