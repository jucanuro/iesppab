# Valores comunes de la instalación. Cada uno se puede cambiar al llamar al
# script, p. ej.:  sudo DOMINIO=otro.dominio.pe bash deploy/servidor/4_web.sh
APP_USER="${APP_USER:-ubuntu}"
APP_DIR="${APP_DIR:-/var/www/projects/iesppab}"
REPO_URL="${REPO_URL:-git@github.com:jucanuro/iesppab.git}"
RAMA="${RAMA:-main}"
DOMINIO="${DOMINIO:-originalidad.iesp-alfonsobarranteslingan.edu.pe}"
DB_NAME="${DB_NAME:-esp_alfonso_db}"
DB_USER="${DB_USER:-iesppab}"
PG_VERSION="${PG_VERSION:-17}"
SWAP_GB="${SWAP_GB:-4}"
GUNICORN_WORKERS="${GUNICORN_WORKERS:-3}"
APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
APP_HOME="${APP_HOME:-/home/$APP_USER}"
MODEL_DIR="${MODEL_DIR:-$APP_HOME/models/clasificador_ia}"
BACKUP_DIR="${BACKUP_DIR:-$APP_HOME/backups}"
DB_SECRETO=/root/iesppab_db.txt

requiere_root() { [[ $EUID -eq 0 ]] || { echo "Ejecutar con sudo."; exit 1; }; }
paso() { echo; echo "==> $*"; }
como_app() { sudo -u "$APP_USER" -H bash -c "cd '$APP_DIR' && $*"; }

# Si un comando falla, decir cuál y en qué línea (antes el script se cortaba sin mensaje).
set -E
trap 'echo "ERROR en $(basename "$0") línea $LINENO: $BASH_COMMAND" >&2' ERR
