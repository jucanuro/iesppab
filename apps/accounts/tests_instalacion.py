from __future__ import annotations

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.accounts.models import User, UserRole
from apps.core.models import Institution

CABECERA = "usuario,correo,rol,nombres,apellidos\n"


class CrearUsuariosInicialesTests(TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def csv(self, filas: str) -> str:
        ruta = Path(self.tmp.name) / "usuarios.csv"
        ruta.write_text(CABECERA + filas, encoding="utf-8")
        return str(ruta)

    def run_cmd(self, archivo: str, *extra: str) -> str:
        salida = StringIO()
        call_command(
            "crear_usuarios_iniciales",
            "--archivo",
            archivo,
            "--institucion",
            "IESPP Prueba",
            "--dominio",
            "inst.edu.pe",
            *extra,
            stdout=salida,
        )
        return salida.getvalue()

    def test_crea_institucion_y_usuarios_con_roles(self) -> None:
        archivo = self.csv(
            "jucanuro,jc@gmail.com,ADMIN,Juan,Núñez\n"
            "directora,directora@inst.edu.pe,director,Ana,Ruiz\n"
            "docente1,docente1@inst.edu.pe,TEACHER,Luis,Paz\n"
        )
        salida = self.run_cmd(archivo, "--superusuario", "jucanuro")

        inst = Institution.objects.get()
        self.assertTrue(inst.is_active)
        self.assertEqual(inst.email_domain, "inst.edu.pe")
        admin = User.objects.get(username="jucanuro")
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertEqual(admin.role, UserRole.ADMIN)
        directora = User.objects.get(username="directora")
        self.assertEqual(directora.role, UserRole.DIRECTOR)
        self.assertFalse(directora.is_staff)
        self.assertTrue(directora.must_change_password)
        self.assertEqual(User.objects.get(username="docente1").role, UserRole.TEACHER)
        self.assertIn("Contraseñas temporales", salida)

    def test_es_reejecutable_y_no_cambia_clave(self) -> None:
        archivo = self.csv("docente1,docente1@inst.edu.pe,TEACHER,Luis,Paz\n")
        self.run_cmd(archivo)
        clave = User.objects.get(username="docente1").password
        salida = self.run_cmd(archivo)
        self.assertIn("ya existe", salida)
        self.assertEqual(User.objects.get(username="docente1").password, clave)
        self.assertEqual(Institution.objects.count(), 1)

    def test_correo_fuera_del_dominio_falla_sin_crear_nada(self) -> None:
        archivo = self.csv(
            "docente1,docente1@inst.edu.pe,TEACHER,Luis,Paz\n"
            "docente2,docente2@gmail.com,TEACHER,Eva,Sol\n"
        )
        with self.assertRaises(CommandError):
            self.run_cmd(archivo)
        self.assertFalse(User.objects.exists())
        self.assertFalse(Institution.objects.exists())

    def test_rol_invalido(self) -> None:
        archivo = self.csv("x,x@inst.edu.pe,JEFE,X,Y\n")
        with self.assertRaisesMessage(CommandError, "rol"):
            self.run_cmd(archivo)


class EstadoCorpusTests(TestCase):
    def test_muestra_resumen_con_base_vacia(self) -> None:
        salida = StringIO()
        call_command("estado_corpus", stdout=salida)
        self.assertIn("Huellas por tipo", salida.getvalue())
        self.assertIn("Documentos propios subidos: 0", salida.getvalue())
