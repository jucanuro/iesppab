#!/usr/bin/env bash
# En el SERVIDOR, como ubuntu y DENTRO de tmux (tarda horas). Vuelve a cosechar
# tesis desde la web. Es reanudable: si se corta, repite el mismo comando.
#
#   tmux new -s cosecha
#   bash deploy/corpus/cosechar.sh upeu 1000       # UPeU (≈ 900 tesis, ~4 h)
#   bash deploy/corpus/cosechar.sh alicia 3000     # ALICIA, área OCDE Educación general (~30 000 fichas)
#   (salir sin cortar: Ctrl+b y luego d · volver: tmux attach -t cosecha)
#   Avance: grep -E '^\[|ok|Error' ~/cosecha.log | tail
set -uo pipefail
cd "$(dirname "$0")/../.."
FUENTE="${1:?Uso: cosechar.sh upeu|alicia LIMITE}"
LIMITE="${2:-1000}"
LOG="$HOME/cosecha.log"
PY="venv/bin/python manage.py"

con_reintentos() {
  # harvest_oai_fulltext se detiene tras 5 errores seguidos (repositorio caído):
  # esperamos y seguimos donde quedó, hasta 4 veces.
  for intento in 1 2 3 4; do
    echo "[$(date '+%F %T')] $* (intento $intento)" | tee -a "$LOG"
    if $PY "$@" 2>&1 | tee -a "$LOG"; then return 0; fi
    echo "[$(date '+%F %T')] Se detuvo; reintento en 15 min." | tee -a "$LOG"
    sleep 900
  done
  return 1
}

case "$FUENTE" in
  upeu)
    con_reintentos harvest_oai --repository UPeU
    con_reintentos harvest_oai_fulltext --repositorio UPeU --limite "$LIMITE"
    ;;
  alicia)
    $PY harvest_alicia --dry-run --limite "$LIMITE" | tee -a "$LOG"
    con_reintentos harvest_alicia --limite "$LIMITE"
    con_reintentos harvest_oai_fulltext --repositorio ALICIA --limite "$LIMITE"
    ;;
  *) echo "Fuente desconocida: $FUENTE (usa upeu o alicia)"; exit 1 ;;
esac
$PY estado_corpus | tee -a "$LOG"
