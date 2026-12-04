#!/usr/bin/env bash
# Paso 3: clona el repo, crea el venv, genera el .env (solo si no existe),
# migra y junta estáticos. Re-ejecutable (sirve también para actualizar).
#
#   sudo BRAVE_KEY=tu_clave bash deploy/servidor/3_aplicacion.sh
#   (BRAVE_KEY es opcional: sin ella la similitud web queda apagada)
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
source "$AQUI/config.sh"
requiere_root
[[ -f "$DB_SECRETO" ]] || { echo "Falta $DB_SECRETO: corre antes 2_base_datos.sh"; exit 1; }

paso "Código en $APP_DIR (rama $RAMA)"
if [[ ! -d "$APP_DIR/.git" ]]; then
  LLAVE="$APP_HOME/.ssh/id_ed25519"
  if [[ ! -f "$LLAVE" ]]; then
    sudo -u "$APP_USER" -H ssh-keygen -q -t ed25519 -N "" -C "servidor-iesppab" -f "$LLAVE"
  fi
  # ssh-keyscan puede devolver error aunque haya obtenido la llave: no debe cortar el script.
  if ! grep -qs '^github.com ' "$APP_HOME/.ssh/known_hosts"; then
    sudo -u "$APP_USER" -H ssh-keyscan -t ed25519 github.com 2>/dev/null >> "$APP_HOME/.ssh/known_hosts" || true
  fi
  chown "$APP_USER:$APP_USER" "$APP_HOME/.ssh/known_hosts" 2>/dev/null || true
  grep -qs '^github.com ' "$APP_HOME/.ssh/known_hosts" \
    || { echo "No pude obtener la llave de github.com (¿red?). Prueba: ssh-keyscan github.com"; exit 1; }
  if ! sudo -u "$APP_USER" -H git clone -q --branch "$RAMA" "$REPO_URL" "$APP_DIR"; then
    echo
    echo "GitHub no aceptó la llave. Agrega esta llave como Deploy key (solo lectura) en"
    echo "https://github.com/jucanuro/iesppab/settings/keys/new y vuelve a correr este script:"
    echo
    cat "$LLAVE.pub"
    exit 1
  fi
else
  como_app "git fetch -q origin $RAMA && git merge --ff-only origin/$RAMA"
fi
como_app "git log --oneline -1"

paso "Entorno virtual y dependencias (torch tarda unos minutos)"
[[ -x "$APP_DIR/venv/bin/python" ]] || como_app "python3 -m venv venv"
como_app "venv/bin/pip install -q --upgrade pip"
como_app "venv/bin/pip install -q -r requirements.txt"
# torch solo CPU. En ARM (Oracle Ampere) PyPI trae CUDA (varios GB): se usa el índice CPU.
como_app "venv/bin/pip install -q -r deploy/servidor/requirements-ia.txt" \
  || como_app "venv/bin/pip install -q torch==2.13.0 --index-url https://download.pytorch.org/whl/cpu \
               && venv/bin/pip install -q transformers==5.15.0"
como_app "venv/bin/python -c 'import torch, transformers; print(\"torch\", torch.__version__, \"| CUDA:\", torch.cuda.is_available())'"

paso ".env de producción"
if [[ -f "$APP_DIR/.env" ]]; then
  echo "Ya existe .env: no se toca."
else
  DB_PASSWORD="$(grep '^DB_PASSWORD=' "$DB_SECRETO" | cut -d= -f2-)"
  SECRET_KEY="$(openssl rand -base64 48 | tr -d '\n/+=')"
  WEB_ENABLED=False
  [[ -n "${BRAVE_KEY:-}" ]] && WEB_ENABLED=True
  sed -e "s|__SECRET_KEY__|$SECRET_KEY|" \
      -e "s|__DOMINIO__|$DOMINIO|g" \
      -e "s|__DB_NAME__|$DB_NAME|" \
      -e "s|__DB_USER__|$DB_USER|" \
      -e "s|__DB_PASSWORD__|$DB_PASSWORD|" \
      -e "s|__BRAVE_KEY__|${BRAVE_KEY:-}|" \
      -e "s|__WEB_ENABLED__|$WEB_ENABLED|" \
      -e "s|__MODEL_DIR__|$MODEL_DIR|" \
      "$AQUI/env.produccion.plantilla" > "$APP_DIR/.env"
  chown "$APP_USER:$APP_USER" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo ".env creado (similitud web: $WEB_ENABLED)."
fi

paso "Migraciones"
como_app "venv/bin/python manage.py migrate --plan | tail -n 5"
como_app "venv/bin/python manage.py migrate --noinput"

paso "Estáticos y revisión de seguridad"
como_app "venv/bin/python manage.py collectstatic --noinput -v 0"
install -d -o "$APP_USER" -g "$APP_USER" "$APP_DIR/media"
como_app "venv/bin/python manage.py check --deploy" || true

if [[ -f "$MODEL_DIR/config.json" ]]; then
  echo "Modelo IA encontrado en $MODEL_DIR."
else
  echo "AVISO: falta el modelo IA en $MODEL_DIR (ver la guía, paso 3b). El análisis funciona sin él, pero sin % IA."
fi
echo "Siguiente: sudo bash deploy/servidor/4_web.sh"
