#!/usr/bin/env bash
# Paso 1 (servidor nuevo, como root o con sudo). Idempotente.
# Instala paquetes, PostgreSQL 17, Redis, Nginx, certbot; crea el usuario de
# la app, swap, zona horaria y firewall.
#
#   sudo bash deploy/servidor/1_preparar_servidor.sh
set -euo pipefail
source "$(dirname "$0")/config.sh"
requiere_root
export DEBIAN_FRONTEND=noninteractive

paso "Paquetes del sistema"
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q \
  git curl ca-certificates gnupg tmux htop unattended-upgrades ufw fail2ban \
  python3 python3-venv python3-dev build-essential \
  libmagic1 libpq-dev \
  libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libffi-dev fonts-dejavu \
  nginx certbot python3-certbot-nginx redis-server

paso "PostgreSQL $PG_VERSION (repositorio oficial, igual a tu PC para pg_restore)"
if ! dpkg -s "postgresql-$PG_VERSION" >/dev/null 2>&1; then
  install -d /usr/share/postgresql-common/pgdg
  curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc
  . /etc/os-release
  echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
    > /etc/apt/sources.list.d/pgdg.list
  apt-get update -q
  apt-get install -y -q "postgresql-$PG_VERSION" "postgresql-client-$PG_VERSION"
fi
systemctl enable --now postgresql

paso "Redis solo en localhost"
grep -qE '^bind 127\.0\.0\.1' /etc/redis/redis.conf \
  || echo "bind 127.0.0.1 -::1" >> /etc/redis/redis.conf
systemctl enable redis-server
systemctl restart redis-server

paso "Usuario $APP_USER"
if ! id "$APP_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$APP_USER"
  usermod -aG sudo "$APP_USER"
  echo "$APP_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$APP_USER"
  chmod 440 "/etc/sudoers.d/90-$APP_USER"
  if [[ -f /root/.ssh/authorized_keys ]]; then
    install -d -m 700 -o "$APP_USER" -g "$APP_USER" "/home/$APP_USER/.ssh"
    install -m 600 -o "$APP_USER" -g "$APP_USER" /root/.ssh/authorized_keys "/home/$APP_USER/.ssh/authorized_keys"
  fi
  echo "Creado $APP_USER (entra con la misma llave SSH que root)."
fi
APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
install -d -o "$APP_USER" -g "$APP_USER" "$(dirname "$APP_DIR")" "$APP_HOME/models" "$APP_HOME/backups"

paso "Swap de ${SWAP_GB} GB"
if ! swapon --show | grep -q .; then
  fallocate -l "${SWAP_GB}G" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo 'vm.swappiness=10' > /etc/sysctl.d/90-swap.conf
  sysctl -q -p /etc/sysctl.d/90-swap.conf
else
  echo "Ya hay swap: $(swapon --show --noheadings | awk '{print $1, $3}')"
fi

paso "Zona horaria America/Lima"
timedatectl set-timezone America/Lima

paso "Firewall (SSH + HTTP/HTTPS)"
if [[ -f /etc/iptables/rules.v4 ]] && grep -q -- '-j REJECT' /etc/iptables/rules.v4; then
  # Imagen de Oracle Cloud: trae iptables propio que rechaza todo salvo SSH.
  # No se mezcla con ufw: se abren 80/443 antes del REJECT y se guarda.
  for puerto in 80 443; do
    iptables -C INPUT -p tcp -m state --state NEW --dport "$puerto" -j ACCEPT 2>/dev/null \
      || iptables -I INPUT "$(iptables -L INPUT --line-numbers | awk '/REJECT/{print $1; exit}')" \
           -p tcp -m state --state NEW --dport "$puerto" -j ACCEPT
  done
  netfilter-persistent save
  echo "Oracle: 80/443 abiertos en iptables. Ábrelos también en la Security List de la VCN (ver GUIA)."
else
  ufw allow OpenSSH
  ufw allow 'Nginx Full'
  ufw --force enable
fi
systemctl enable --now fail2ban unattended-upgrades

paso "Listo"
echo "PostgreSQL: $(psql --version)"
echo "Redis: $(redis-cli ping)"
echo "Swap: $(free -h | awk '/Swap/{print $2}')"
echo "Siguiente: sudo bash deploy/servidor/2_base_datos.sh"
