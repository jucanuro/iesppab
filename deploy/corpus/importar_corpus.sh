#!/usr/bin/env bash
# En el SERVIDOR NUEVO, tras los pasos 1-5. Carga el corpus exportado desde la
# PC (deploy/corpus/exportar_corpus.sh). Hace respaldo antes y todo en una sola
# transacción: si algo falla, la base queda como estaba.
#
#   sudo bash deploy/corpus/importar_corpus.sh ~/corpus.dump
set -euo pipefail
source "$(dirname "$0")/../servidor/config.sh"
requiere_root
ARCHIVO="${1:?Uso: importar_corpus.sh /ruta/corpus.dump}"
[[ -f "$ARCHIVO" ]] || { echo "No existe $ARCHIVO"; exit 1; }
sql() { sudo -u postgres psql -d "$DB_NAME" -v ON_ERROR_STOP=1 -tAX -c "$1"; }

EXISTENTES=$(sql "SELECT count(*) FROM analysis_oairecord")
if [[ "$EXISTENTES" != "0" && "${FORZAR:-0}" != "1" ]]; then
  echo "La base ya tiene $EXISTENTES fichas OAI. Importar encima duplicaría claves."
  echo "Si quieres reemplazarlas: sudo FORZAR=1 bash $0 $ARCHIVO (borra el corpus actual)."
  exit 1
fi

paso "Respaldo previo"
/usr/local/bin/iesppab-respaldo

paso "Detengo el worker mientras cargo"
systemctl stop iesppab-celery

paso "Cargando corpus (puede tardar varios minutos)"
{
  echo "BEGIN;"
  if [[ "${FORZAR:-0}" == "1" ]]; then
    echo "DELETE FROM analysis_documentfingerprint WHERE source_type IN ('oai','oai_fulltext');"
    echo "DELETE FROM analysis_oaifulltextchunk; DELETE FROM analysis_oaifulltext; DELETE FROM analysis_oairecord;"
  fi
  echo "SET session_replication_role = replica;"
  pg_restore --data-only -f - < "$ARCHIVO"
  echo "SET session_replication_role = DEFAULT;"
  echo "SET search_path = public;"   # pg_restore lo deja vacío
  # Huellas de documentos propios de la PC: aquí no existen esos documentos.
  echo "DELETE FROM analysis_documentfingerprint WHERE source_type = 'internal';"
  echo "SELECT setval(pg_get_serial_sequence('analysis_documentfingerprint','id'), coalesce(max(id),1)) FROM analysis_documentfingerprint;"
  echo "COMMIT;"
} | sudo -u postgres psql -d "$DB_NAME" -v ON_ERROR_STOP=1 -q > /dev/null
sudo -u postgres psql -d "$DB_NAME" -q -c "ANALYZE analysis_oairecord, analysis_oaifulltext, analysis_oaifulltextchunk, analysis_documentfingerprint;"

systemctl start iesppab-celery

paso "Resultado"
como_app "venv/bin/python manage.py estado_corpus"
