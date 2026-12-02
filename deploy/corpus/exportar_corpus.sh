#!/usr/bin/env bash
# En TU PC (WSL), dentro de ~/projects/iesppab. Revisa cuánto corpus (tesis
# cosechadas + huellas) hay en una base local y lo exporta a un archivo para
# subirlo al servidor nuevo. Solo LEE la base; no cambia nada.
#
#   bash deploy/corpus/exportar_corpus.sh                 # base de .env.local
#   bash deploy/corpus/exportar_corpus.sh --solo-contar   # solo muestra cifras
#   DB_NAME=corpus_respaldo bash deploy/corpus/exportar_corpus.sh   # otra base
set -euo pipefail
ENV_FILE="${ENV_FILE:-.env.local}"
[[ -f "$ENV_FILE" ]] || { echo "Corre esto en la carpeta del proyecto (falta $ENV_FILE)."; exit 1; }
leer() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '"'"'"; }
DB_NAME="${DB_NAME:-$(leer DB_NAME)}"
export PGHOST="${DB_HOST:-$(leer DB_HOST)}" PGPORT="${DB_PORT:-$(leer DB_PORT)}"
export PGUSER="${DB_USER:-$(leer DB_USER)}" PGPASSWORD="${DB_PASSWORD:-$(leer DB_PASSWORD)}"
PGHOST="${PGHOST:-127.0.0.1}"; PGPORT="${PGPORT:-5432}"
q() { psql -d "$DB_NAME" -tAX -c "$1"; }

echo "Base: $DB_NAME en $PGHOST:$PGPORT ($(pg_dump --version))"
q "SELECT 1" >/dev/null || { echo "No pude conectar a la base."; exit 1; }

echo
echo "Fichas OAI por repositorio (total | texto completo OK):"
q "SELECT r.repository_name, count(*), count(*) FILTER (WHERE f.status='ok')
   FROM analysis_oairecord r LEFT JOIN analysis_oaifulltext f ON f.record_id=r.id
   GROUP BY 1 ORDER BY 2 DESC" | awk -F'|' '{printf "  %-45s %7s | %6s\n",$1,$2,$3}'
echo "Bloques de texto completo: $(q 'SELECT count(*) FROM analysis_oaifulltextchunk')"
echo "Huellas por tipo:"
q "SELECT source_type, count(*) FROM analysis_documentfingerprint GROUP BY 1 ORDER BY 2 DESC" \
  | awk -F'|' '{printf "  %-20s %10s\n",$1,$2}'
echo "Documentos propios (no se exportan): $(q 'SELECT count(*) FROM documents_document')"

ULTIMA=$(q "SELECT max(name) FROM django_migrations WHERE app='analysis'")
echo "Última migración de analysis: $ULTIMA"
[[ "${1:-}" == "--solo-contar" ]] && exit 0

if [[ "$ULTIMA" < "0010" ]]; then
  echo
  echo "La base no tiene todas las migraciones de analysis (falta 0010). Primero:"
  echo "  python manage.py migrate analysis"
  echo "y vuelve a correr este script."
  exit 1
fi

SALIDA="$HOME/backups/corpus_$(date +%Y%m%d_%H%M).dump"
mkdir -p "$HOME/backups"
echo
echo "Exportando a $SALIDA ..."
pg_dump -d "$DB_NAME" -Fc --data-only \
  -t analysis_oairecord -t analysis_oaifulltext \
  -t analysis_oaifulltextchunk -t analysis_documentfingerprint \
  -f "$SALIDA"
ls -lh "$SALIDA"
echo
echo "Súbelo al servidor (en otra terminal de la PC):"
echo "  scp $SALIDA ubuntu@IP_DEL_SERVIDOR:~/corpus.dump"
