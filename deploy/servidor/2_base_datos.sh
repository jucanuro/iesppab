#!/usr/bin/env bash
# Paso 2: crea el usuario y la base de PostgreSQL con contraseña aleatoria.
# La contraseña queda en /root/iesppab_db.txt (solo root) y el paso 3 la usa.
#
#   sudo bash deploy/servidor/2_base_datos.sh
set -euo pipefail
source "$(dirname "$0")/config.sh"
requiere_root

if [[ -f "$DB_SECRETO" ]]; then
  echo "Ya existe $DB_SECRETO: no creo otra contraseña."
  DB_PASSWORD="$(grep '^DB_PASSWORD=' "$DB_SECRETO" | cut -d= -f2-)"
else
  DB_PASSWORD="$(openssl rand -hex 24)"
  umask 077
  printf 'DB_NAME=%s\nDB_USER=%s\nDB_PASSWORD=%s\n' "$DB_NAME" "$DB_USER" "$DB_PASSWORD" > "$DB_SECRETO"
fi

if sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -q 1; then
  sudo -u postgres psql -q -c "ALTER ROLE \"$DB_USER\" WITH LOGIN PASSWORD '$DB_PASSWORD';"
  echo "Rol $DB_USER ya existía: contraseña sincronizada."
else
  sudo -u postgres psql -q -c "CREATE ROLE \"$DB_USER\" WITH LOGIN PASSWORD '$DB_PASSWORD';"
  echo "Rol $DB_USER creado."
fi

if sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1; then
  echo "La base $DB_NAME ya existe: no se toca."
else
  sudo -u postgres createdb -O "$DB_USER" -E UTF8 -T template0 "$DB_NAME"
  echo "Base $DB_NAME creada."
fi

echo "Siguiente: sudo bash deploy/servidor/3_aplicacion.sh"
