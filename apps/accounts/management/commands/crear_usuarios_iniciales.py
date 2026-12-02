"""Crea la institución y los usuarios iniciales de una instalación nueva.

Uso (servidor recién instalado):

    python manage.py crear_usuarios_iniciales \
        --institucion "IESPP Alfonso Barrantes Lingán" \
        --dominio iesp-alfonsobarranteslingan.edu.pe \
        --archivo usuarios.csv --superusuario jucanuro

El CSV lleva cabecera: usuario,correo,rol,nombres,apellidos
(rol = ADMIN, DIRECTOR, TEACHER o STUDENT). Es re-ejecutable: los usuarios
que ya existen no se tocan. La contraseña temporal de cada usuario nuevo se
muestra UNA sola vez al final.
"""

from __future__ import annotations

import csv
import secrets
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from apps.accounts.models import User, UserRole
from apps.core.models import Institution

COLUMNAS = ("usuario", "correo", "rol", "nombres", "apellidos")


def generar_clave() -> str:
    return secrets.token_urlsafe(9)


class Command(BaseCommand):
    help = (
        "Crea la institución activa (si no hay una) y los usuarios de un CSV "
        "(usuario,correo,rol,nombres,apellidos) con contraseña temporal."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--archivo", required=True, help="Ruta del CSV de usuarios.")
        parser.add_argument(
            "--institucion",
            default="",
            help="Nombre de la institución. Solo se usa si aún no hay una activa.",
        )
        parser.add_argument(
            "--dominio",
            default="",
            help="Dominio de correo institucional (sin @). Vacío = sin restricción.",
        )
        parser.add_argument(
            "--superusuario",
            nargs="*",
            default=[],
            help="Usuarios del CSV que además serán superusuarios (p. ej. jucanuro).",
        )

    def handle(self, *args, **options) -> None:
        filas = self._leer_csv(Path(options["archivo"]))
        superusuarios = {u.strip().lower() for u in options["superusuario"]}

        with transaction.atomic():
            institucion = self._institucion(options["institucion"], options["dominio"])
            creados: list[tuple[User, str]] = []
            for numero, fila in enumerate(filas, start=2):
                usuario = fila["usuario"].strip()
                if User.objects.filter(username__iexact=usuario).exists():
                    self.stdout.write(f"- {usuario}: ya existe, no se modifica.")
                    continue
                clave = generar_clave()
                user = self._crear(fila, institucion, usuario.lower() in superusuarios, clave, numero)
                creados.append((user, clave))

        self.stdout.write(self.style.SUCCESS(f"Institución: {institucion.name}"))
        if not creados:
            self.stdout.write("No se creó ningún usuario nuevo.")
            return
        self.stdout.write(
            self.style.WARNING(
                "Contraseñas temporales (se muestran UNA vez; entrégalas y pide cambiarlas):"
            )
        )
        for user, clave in creados:
            extra = " +superusuario" if user.is_superuser else ""
            self.stdout.write(f"  {user.username:<20} {user.role:<9}{extra:<14} {clave}")

    def _leer_csv(self, ruta: Path) -> list[dict[str, str]]:
        if not ruta.is_file():
            raise CommandError(f"No existe el archivo {ruta}.")
        with ruta.open(encoding="utf-8-sig", newline="") as fh:
            lector = csv.DictReader(fh)
            faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
            if faltan:
                raise CommandError(
                    f"Faltan columnas en el CSV: {', '.join(faltan)}. "
                    f"Cabecera esperada: {','.join(COLUMNAS)}"
                )
            filas = [f for f in lector if (f.get("usuario") or "").strip()]
        if not filas:
            raise CommandError("El CSV no tiene usuarios.")
        return filas

    def _institucion(self, nombre: str, dominio: str) -> Institution:
        institucion = Institution.objects.filter(is_active=True).first()
        dominio = dominio.strip().lstrip("@").lower()
        if institucion is None:
            if not nombre.strip():
                raise CommandError("No hay institución activa: indica --institucion.")
            institucion = Institution.objects.create(
                name=nombre.strip(),
                slug=slugify(nombre)[:120] or "institucion",
                email_domain=dominio,
                is_active=True,
            )
            self.stdout.write(f"Institución creada: {institucion.name}")
        elif dominio and institucion.email_domain != dominio:
            institucion.email_domain = dominio
            institucion.save(update_fields=["email_domain", "updated_at"])
            self.stdout.write(f"Dominio de correo actualizado a {dominio}.")
        return institucion

    def _crear(
        self,
        fila: dict[str, str],
        institucion: Institution,
        es_superusuario: bool,
        clave: str,
        numero: int,
    ) -> User:
        rol = fila["rol"].strip().upper()
        if rol not in UserRole.values:
            raise CommandError(
                f"Fila {numero}: rol '{fila['rol']}' no válido "
                f"(usa {', '.join(UserRole.values)})."
            )
        user = User(
            username=fila["usuario"].strip(),
            email=fila["correo"].strip().lower(),
            first_name=fila["nombres"].strip(),
            last_name=fila["apellidos"].strip(),
            role=rol,
            institution=institucion,
            is_staff=rol == UserRole.ADMIN or es_superusuario,
            is_superuser=es_superusuario,
            must_change_password=True,
        )
        user.set_password(clave)
        try:
            user.full_clean()
        except ValidationError as exc:
            mensajes = "; ".join(
                f"{campo}: {' '.join(errores)}" for campo, errores in exc.message_dict.items()
            )
            raise CommandError(f"Fila {numero} ({user.username}): {mensajes}") from exc
        user.save()
        return user
