#!/usr/bin/env bash
# En TU PC (WSL): copia el último respaldo del servidor a ~/backups/servidor/.
# Correr al menos una vez por semana (o antes de cualquier cambio grande).
#
#   bash deploy/servidor/traer_respaldo.sh ubuntu@IP_DEL_SERVIDOR [ruta_llave]
set -euo pipefail
DESTINO_SSH="${1:?Uso: traer_respaldo.sh ubuntu@IP [ruta_llave]}"
LLAVE=()
[[ -n "${2:-}" ]] && LLAVE=(-i "$2")
LOCAL="$HOME/backups/servidor"
mkdir -p "$LOCAL"
ULTIMO_DB=$(ssh "${LLAVE[@]}" "$DESTINO_SSH" 'ls -t ~/backups/diario/db_*.dump | head -1')
ULTIMO_MEDIA=$(ssh "${LLAVE[@]}" "$DESTINO_SSH" 'ls -t ~/backups/diario/media_*.tar.gz | head -1')
scp "${LLAVE[@]}" "$DESTINO_SSH:$ULTIMO_DB" "$DESTINO_SSH:$ULTIMO_MEDIA" "$LOCAL/"
ls -lh "$LOCAL" | tail -n 4
# Conserva solo los 8 más recientes de cada tipo.
ls -t "$LOCAL"/db_*.dump 2>/dev/null | tail -n +9 | xargs -r rm -f
ls -t "$LOCAL"/media_*.tar.gz 2>/dev/null | tail -n +9 | xargs -r rm -f
