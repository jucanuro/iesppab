#!/usr/bin/env bash
# Paso 4: servicios systemd (iesppab = Gunicorn, iesppab-celery = worker),
# Nginx y certificado HTTPS. Idempotente.
#
#   sudo CORREO=tu@correo.com bash deploy/servidor/4_web.sh
#   sudo bash deploy/servidor/4_web.sh --sin-certbot   (si el DNS aún no apunta aquí)
set -euo pipefail
source "$(dirname "$0")/config.sh"
requiere_root
CON_CERTBOT=1
[[ "${1:-}" == "--sin-certbot" ]] && CON_CERTBOT=0
[[ -f "$APP_DIR/.env" ]] || { echo "Falta $APP_DIR/.env: corre antes 3_aplicacion.sh"; exit 1; }

paso "Servicios systemd"
cat > /etc/systemd/system/iesppab.service <<UNIT
[Unit]
Description=IESPP Originalidad (Gunicorn)
After=network.target postgresql.service redis-server.service

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers $GUNICORN_WORKERS --timeout 120 --access-logfile - --error-logfile -
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/iesppab-celery.service <<UNIT
[Unit]
Description=IESPP Originalidad (worker Celery)
After=network.target postgresql.service redis-server.service

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/celery -A config worker -l info -c 1
Restart=always
RestartSec=10
# Deja terminar el análisis en curso al reiniciar.
TimeoutStopSec=300
KillMode=mixed

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable iesppab iesppab-celery
systemctl restart iesppab iesppab-celery
sleep 3
systemctl --no-pager --lines=0 status iesppab iesppab-celery | grep -E '●|Active:' || true

paso "Nginx para $DOMINIO"
SITE=/etc/nginx/sites-available/iesppab
if [[ -f "$SITE" ]] && grep -q 'managed by Certbot' "$SITE"; then
  echo "El sitio ya tiene HTTPS de certbot: no lo sobrescribo."
else
  cat > "$SITE" <<CONF
# Generado por deploy/servidor/4_web.sh
server {
    listen 80;
    server_name $DOMINIO;

    client_max_body_size 30m;

    location /.well-known/acme-challenge/ { root /var/www/html; }

    location /static/ {
        alias $APP_DIR/staticfiles/;
        expires 7d;
        access_log off;
    }
    # media/ guarda tesis y certificados privados: nunca se sirve directo.
    location /media/ { return 404; }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
CONF
  if ! grep -qsE '^\s*server_names_hash_bucket_size' /etc/nginx/nginx.conf /etc/nginx/conf.d/*.conf; then
    echo "server_names_hash_bucket_size 128;" > /etc/nginx/conf.d/hash_bucket.conf
  fi
  ln -sf "$SITE" /etc/nginx/sites-enabled/iesppab
  rm -f /etc/nginx/sites-enabled/default
fi
nginx -t
systemctl reload nginx

if [[ $CON_CERTBOT -eq 1 ]]; then
  paso "Certificado HTTPS"
  IP_PUBLICA="$(curl -fs4 https://api.ipify.org || true)"
  IP_DNS="$(getent ahostsv4 "$DOMINIO" | awk 'NR==1{print $1}' || true)"
  if [[ -n "$IP_PUBLICA" && "$IP_DNS" != "$IP_PUBLICA" ]]; then
    echo "El DNS de $DOMINIO apunta a '${IP_DNS:-nada}' y este servidor es $IP_PUBLICA."
    echo "Cambia el registro A, espera unos minutos y vuelve a correr este script."
    exit 1
  fi
  if [[ -n "${CORREO:-}" ]]; then REG=(--email "$CORREO"); else REG=(--register-unsafely-without-email); fi
  certbot --nginx -d "$DOMINIO" --redirect --agree-tos --non-interactive "${REG[@]}"
  systemctl reload nginx
fi

paso "Verificación"
for ruta in / /admin/login/ /media/private/; do
  printf '  %-16s %s\n' "$ruta" "$(curl -s -o /dev/null -w '%{http_code}' "https://$DOMINIO$ruta" || echo '-')"
done
echo "Esperado: / 200, /admin/login/ 200, /media/private/ 404."
echo "Siguiente: sudo bash deploy/servidor/5_respaldos.sh"
