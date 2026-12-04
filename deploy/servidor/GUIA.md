# Instalar Originalidad en un servidor nuevo

Sirve para cualquier VPS con **Ubuntu 24.04** (Hetzner, DigitalOcean, Contabo…).
Mínimo recomendado: **4 GB RAM, 2 vCPU, 80 GB disco**. Todo se copia y pega;
no hace falta abrir ningún editor. Los scripts se pueden repetir sin romper nada.

Prompt `jucanuro@Jcarlos` = tu PC (WSL) · `root@…` / `ubuntu@…` = servidor.

## 0. Antes de empezar (en el panel del proveedor)

1. Crea el servidor con Ubuntu 24.04 y **tu llave SSH** (la pública de la PC:
   `cat ~/.ssh/id_ed25519.pub`; si no tienes, `ssh-keygen -t ed25519`).
2. Anota la IP pública.
3. En el DNS del dominio institucional cambia el registro **A** de
   `originalidad.iesp-alfonsobarranteslingan.edu.pe` a esa IP.
   (El de `aniversario` ya no hace falta.)

### Si el servidor es Oracle Cloud (Always Free, ARM Ampere)

Los scripts funcionan igual en ARM (torch se instala desde el índice CPU, sin CUDA).
Solo cambian tres cosas:

1. **No hay `root` por SSH**: entra como `ubuntu` y usa `sudo`. Donde la guía dice
   `ssh root@IP` / `scp … root@IP:/root/instalador/`, usa:
   ```bash
   # PC
   scp -r deploy ubuntu@IP:~/instalador/
   ssh ubuntu@IP
   # servidor
   sudo -i
   mv /home/ubuntu/instalador /root/instalador
   ```
2. **Puertos 80/443**: el paso 1 los abre en el iptables de la imagen, pero además
   hay que abrirlos en la consola: *Networking → Virtual cloud networks → (tu VCN) →
   Subnet → Security List → Add Ingress Rules*: origen `0.0.0.0/0`, TCP, puertos
   `80` y otra regla con `443`.
3. **Que Oracle no recupere la VM**: en cuentas solo gratuitas, una VM con muy poco
   uso de CPU por 7 días puede ser recuperada. Pasa la cuenta a *Pay As You Go*
   (sigue costando 0 mientras uses solo recursos Always Free) y trae los respaldos
   a tu PC cada semana.

## 1. Preparar el servidor (~10 min)

Copia los scripts desde tu PC (así no hace falta token de GitHub en el servidor):

```bash
# PC (WSL)
cd ~/projects/iesppab && git checkout main && git pull
ssh root@IP mkdir -p /root/instalador
scp -r deploy root@IP:/root/instalador/
ssh root@IP
```

```bash
# servidor (root)
cd /root/instalador
bash deploy/servidor/1_preparar_servidor.sh
bash deploy/servidor/2_base_datos.sh
```

## 2. Aplicación (~15 min, torch es lo más lento)

```bash
# servidor (root)
BRAVE_KEY=TU_CLAVE_BRAVE bash deploy/servidor/3_aplicacion.sh
```

La primera vez se detiene y muestra una **llave pública**: pégala en
<https://github.com/jucanuro/iesppab/settings/keys/new> (título "servidor",
sin marcar escritura) y vuelve a correr el mismo comando. Sin `BRAVE_KEY` la
similitud web queda apagada; para activarla después:

```bash
# servidor
cd /var/www/projects/iesppab
sudo sed -i 's|^BRAVE_SEARCH_API_KEY=.*|BRAVE_SEARCH_API_KEY=TU_CLAVE|; s|^WEB_ANALYSIS_ENABLED=.*|WEB_ANALYSIS_ENABLED=True|' .env
sudo systemctl restart iesppab iesppab-celery
```

### 2b. Modelo IA (desde la PC)

El clasificador BETO (~420 MB) no está en git. El paso 1 creó el usuario
**ubuntu** con tu misma llave; deja la conexión estable y copia el modelo:

```bash
# PC (una sola vez)
printf 'Host iesppab\n  HostName IP\n  User ubuntu\n  ServerAliveInterval 30\n' >> ~/.ssh/config
ls ~/models/clasificador_ia/config.json            # debe existir
scp -r ~/models/clasificador_ia iesppab:~/models/
```

Si no lo tienes en la PC, está como `clasificador_ia (1).zip` en los archivos
del proyecto: descárgalo, súbelo con `scp` y en el servidor
`cd ~/models && unzip "clasificador_ia (1).zip"`; revisa que quede
`~/models/clasificador_ia/config.json`.

## 3. Web, HTTPS y respaldos (~5 min)

El DNS ya debe apuntar a la IP (compruébalo en la PC:
`getent hosts originalidad.iesp-alfonsobarranteslingan.edu.pe`).

```bash
# servidor (root)
cd /var/www/projects/iesppab
CORREO=tu@correo.com bash deploy/servidor/4_web.sh
bash deploy/servidor/5_respaldos.sh
rm -rf /root/instalador        # desde aquí los scripts se usan desde la app
```

Si el DNS aún no cambió: `bash deploy/servidor/4_web.sh --sin-certbot` y, cuando
cambie, el comando completo otra vez.

## 4. Usuarios iniciales

```bash
# servidor (ubuntu)
cd /var/www/projects/iesppab
cp deploy/servidor/usuarios.ejemplo.csv ~/usuarios.csv
# Reemplaza los datos SIN editor (un sed por cada dato), por ejemplo:
sed -i 's|CORREO_DE_JUAN_CARLOS|tu@correo.com|' ~/usuarios.csv
# Para agregar más docentes:
echo 'docente2,docente2@iesp-alfonsobarranteslingan.edu.pe,TEACHER,Nombres,Apellidos' >> ~/usuarios.csv
cat ~/usuarios.csv
venv/bin/python manage.py crear_usuarios_iniciales --archivo ~/usuarios.csv \
  --institucion 'IESPP "Alfonso Barrantes Lingán"' \
  --dominio iesp-alfonsobarranteslingan.edu.pe --superusuario jucanuro
rm ~/usuarios.csv
```

- Imprime una **contraseña temporal por usuario, una sola vez**: cópialas y
  pide que la cambien al entrar.
- Roles: `ADMIN`, `DIRECTOR`, `TEACHER`, `STUDENT`. Con `--dominio`, todos
  menos ADMIN deben usar correo `@iesp-alfonsobarranteslingan.edu.pe` (si la
  directora o un docente usa otro correo, quita `--dominio`).
- Se puede repetir: los usuarios que ya existen no se tocan.
- Datos de la institución (logo, RUC, firma del certificado) y "Permisos por
  rol": en `/admin/`.

## 5. Corpus de tesis

Ver [../corpus/PLAN.md](../corpus/PLAN.md).

## 6. Comprobar

```bash
# servidor
sudo systemctl status iesppab iesppab-celery --no-pager | grep -E '●|Active'
journalctl -u iesppab-celery -n 30 --no-pager
free -h && df -h /
```

Luego en el navegador: entrar, subir un documento de prueba, **Analizar** y
abrir el informe (similitud + IA).

## Actualizar a una versión nueva de main

```bash
# servidor (ubuntu)
sudo /usr/local/bin/iesppab-respaldo          # respaldo antes de migrar
cd /var/www/projects/iesppab
sudo bash deploy/servidor/3_aplicacion.sh     # ff-only + pip + migrate --plan/migrate + collectstatic
sudo systemctl restart iesppab iesppab-celery
```

## Respaldos

- Diario 02:00 en `~/backups/diario/` (base + `media/`), se guardan 7 días.
- **Tráelos a tu PC cada semana** (lo de AWS no debe repetirse):
  `bash deploy/servidor/traer_respaldo.sh iesppab` (en la PC, carpeta del proyecto).
- Restaurar una base: `sudo -u postgres pg_restore -d esp_alfonso_db --clean --if-exists ARCHIVO.dump`.

## Qué cambió respecto al servidor AWS

- Redis viene del sistema (`redis-server`), ya no de Docker: se reinicia solo.
- PostgreSQL 17 (igual que tu PC) para que `pg_restore` de la PC funcione.
- `gunicorn` ahora está en `requirements.txt`; torch/transformers del servidor
  en `deploy/servidor/requirements-ia.txt`.
- Una sola tarea cron de `purge_web_cache` (antes estaba duplicada).
- Subdominio de aniversario apagado (`ANIVERSARIO_HOST=` vacío). Para
  reactivarlo: borrar esa línea del `.env` y correr `deploy/aniversario/instalar_nginx.sh`.
