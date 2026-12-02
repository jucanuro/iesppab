#!/usr/bin/env bash
# Paso 5: respaldo diario (02:00) de la base y de media/, guarda 7 días.
# Además limpia el caché web una vez por semana. Idempotente.
#
#   sudo bash deploy/servidor/5_respaldos.sh
#   sudo /usr/local/bin/iesppab-respaldo          (respaldo manual, p. ej. antes de migrar)
#
# OJO: lo perdido en AWS enseña que el respaldo NO puede vivir solo en el
# servidor. Tráelo a tu PC con deploy/servidor/traer_respaldo.sh (semanal).
set -euo pipefail
source "$(dirname "$0")/config.sh"
requiere_root

cat > /usr/local/bin/iesppab-respaldo <<SH
#!/usr/bin/env bash
# Generado por deploy/servidor/5_respaldos.sh
set -euo pipefail
DESTINO="$BACKUP_DIR/diario"
FECHA=\$(date +%Y%m%d_%H%M)
mkdir -p "\$DESTINO"
sudo -u postgres pg_dump -Fc "$DB_NAME" > "\$DESTINO/db_\$FECHA.dump"
tar -czf "\$DESTINO/media_\$FECHA.tar.gz" -C "$APP_DIR" media
chown -R $APP_USER:$APP_USER "$BACKUP_DIR"
find "\$DESTINO" -type f -mtime +7 -delete
echo "Respaldo listo: \$(ls -sh "\$DESTINO"/db_\$FECHA.dump)"
SH
chmod 755 /usr/local/bin/iesppab-respaldo

cat > /etc/cron.d/iesppab <<CRON
# Generado por deploy/servidor/5_respaldos.sh
SHELL=/bin/bash
0 2 * * * root /usr/local/bin/iesppab-respaldo >> /var/log/iesppab-respaldo.log 2>&1
30 3 * * 0 $APP_USER cd $APP_DIR && venv/bin/python manage.py purge_web_cache >> $APP_HOME/purge_web_cache.log 2>&1
CRON
chmod 644 /etc/cron.d/iesppab

echo "Probando un respaldo ahora..."
/usr/local/bin/iesppab-respaldo
echo "Cron instalado: respaldo diario 02:00 (7 días en $BACKUP_DIR/diario)."
