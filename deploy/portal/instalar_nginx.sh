#!/usr/bin/env bash
# Nginx + HTTPS del sitio web institucional (dominio raíz y www) en el servidor
# de originalidad. Idempotente. NO toca los bloques de originalidad ni aniversario.
# Requisito: el DNS de iesp-alfonsobarranteslingan.edu.pe y www ya apunta a este VPS.
#
#   sudo bash deploy/portal/instalar_nginx.sh               # Nginx + certbot
#   sudo bash deploy/portal/instalar_nginx.sh --sin-certbot
#
# Variables opcionales: PORTAL_DOMINIO, PORTAL_APP_DIR, PORTAL_UPSTREAM.
set -euo pipefail

HOST="${PORTAL_DOMINIO:-iesp-alfonsobarranteslingan.edu.pe}"
WWW="www.$HOST"
APP_DIR="${PORTAL_APP_DIR:-/var/www/projects/iesppab}"
SITE=/etc/nginx/sites-available/portal
CERT=/etc/letsencrypt/live/$HOST/fullchain.pem
CON_CERTBOT=1
[[ "${1:-}" == "--sin-certbot" ]] && CON_CERTBOT=0

[[ $EUID -eq 0 ]] || { echo "Ejecutar con sudo."; exit 1; }
[[ -d "$APP_DIR/staticfiles" ]] || { echo "Falta $APP_DIR/staticfiles: corre collectstatic primero."; exit 1; }

UPSTREAM="${PORTAL_UPSTREAM:-}"
if [[ -z "$UPSTREAM" ]]; then
  UPSTREAM=$(grep -RhoE 'proxy_pass\s+[^;]+' /etc/nginx/sites-enabled/ 2>/dev/null \
    | grep -v portal | awk '{print $2}' | sort | uniq -c | sort -rn | awk 'NR==1{print $2}' || true)
fi
[[ -n "$UPSTREAM" ]] || { echo "No encontré proxy_pass. Usa PORTAL_UPSTREAM=http://127.0.0.1:8000"; exit 1; }
echo "Upstream de Gunicorn: $UPSTREAM"

STAMP=$(date +%Y%m%d_%H%M%S)
mkdir -p /root/nginx_backups
[[ -f "$SITE" ]] && cp "$SITE" "/root/nginx_backups/portal.$STAMP"

# Solo media/portal/ es público (fotos, videos y PDF del sitio). Las tesis siguen privadas.
MEDIA="$APP_DIR/media"
mkdir -p "$MEDIA/portal"
chown --reference="$MEDIA" "$MEDIA/portal"

cuerpo() {
cat <<CONF
    client_max_body_size 60m;

    location /static/ {
        alias $APP_DIR/staticfiles/;
        expires 7d;
        access_log off;
    }
    location /media/portal/ {
        alias $MEDIA/portal/;
        expires 7d;
    }
    location /media/ { return 404; }

    location / {
        proxy_pass $UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 60s;
    }
CONF
}

escribir_sitio() {
  SSL_EXTRA="    ssl_protocols TLSv1.2 TLSv1.3;"
  [[ -f /etc/letsencrypt/options-ssl-nginx.conf ]] && SSL_EXTRA="    include /etc/letsencrypt/options-ssl-nginx.conf;"
  [[ -f /etc/letsencrypt/ssl-dhparams.pem ]] && SSL_EXTRA="$SSL_EXTRA
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;"
  {
    echo "# Generado por deploy/portal/instalar_nginx.sh — no editar a mano."
    if [[ -f "$CERT" ]]; then
      cat <<CONF
server {
    listen 80;
    server_name $HOST $WWW;
    location /.well-known/acme-challenge/ { root /var/www/html; }
    location / { return 301 https://$HOST\$request_uri; }
}
server {
    listen 443 ssl http2;
    server_name $WWW;
    ssl_certificate $CERT;
    ssl_certificate_key /etc/letsencrypt/live/$HOST/privkey.pem;
$SSL_EXTRA
    return 301 https://$HOST\$request_uri;
}
server {
    listen 443 ssl http2;
    server_name $HOST;
    ssl_certificate $CERT;
    ssl_certificate_key /etc/letsencrypt/live/$HOST/privkey.pem;
$SSL_EXTRA

CONF
    else
      cat <<CONF
server {
    listen 80;
    server_name $HOST $WWW;
    location /.well-known/acme-challenge/ { root /var/www/html; }

CONF
    fi
    cuerpo
    echo "}"
  } > "$SITE"
  ln -sf "$SITE" /etc/nginx/sites-enabled/portal
}

recargar() {
  if ! nginx -t; then
    echo "nginx -t falló: restauro y no recargo."
    b="/root/nginx_backups/portal.$STAMP"
    if [[ -f "$b" ]]; then cp "$b" "$SITE"; else rm -f "$SITE" /etc/nginx/sites-enabled/portal; fi
    exit 1
  fi
  systemctl reload nginx
}

escribir_sitio
recargar
echo "Nginx listo para $HOST y $WWW."

if [[ ! -f "$CERT" && $CON_CERTBOT -eq 1 ]]; then
  mkdir -p /var/www/html
  certbot certonly --webroot -w /var/www/html -d "$HOST" -d "$WWW" --non-interactive --keep-until-expiring
  sed -i '/^renew_hook/d' "/etc/letsencrypt/renewal/$HOST.conf" 2>/dev/null || true
  grep -q '^\[renewalparams\]' "/etc/letsencrypt/renewal/$HOST.conf" && \
    sed -i '/^\[renewalparams\]/a renew_hook = systemctl reload nginx' "/etc/letsencrypt/renewal/$HOST.conf"
  escribir_sitio
  recargar
  echo "HTTPS listo: https://$HOST/"
fi

echo
echo "Verificación:"
for ruta in / /noticias/ /media/private/; do
  printf '  %-16s %s\n' "$ruta" "$(curl -s -o /dev/null -w '%{http_code}' -k "https://$HOST$ruta" || echo '-')"
done
echo "Esperado: / 200, /noticias/ 200, /media/private/ 404."
