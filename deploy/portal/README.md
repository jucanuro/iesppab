# Sitio web institucional (app `portal`)

El dominio raíz `iesp-alfonsobarranteslingan.edu.pe` (y `www`) sirve el portal; `originalidad.` sigue
igual. El mismo Django decide por el host (`PortalHostMiddleware`, igual que aniversario).

## Puesta en marcha en el VPS

1. `git pull` + `python manage.py migrate` + `python manage.py collectstatic --noinput`.
2. Contenido inicial (de la maqueta de la dirección, idempotente): `python manage.py poblar_portal`.
3. Reiniciar Gunicorn (`systemctl restart iesppab`).
4. DNS: registros A de `@` y `www` → IP del VPS (hoy el raíz está en cPanel; **no tocar los MX** del correo).
5. `sudo bash deploy/portal/instalar_nginx.sh` (Nginx + certificado de `@` y `www`).

En producción `PORTAL_HOSTS` vale por defecto el dominio raíz y `www`; `PORTAL_HOSTS=` vacío en el `.env`
lo apaga. Enlace del botón Originalidad: `PORTAL_URL_ORIGINALIDAD`.

## Local

`PORTAL_HOSTS=portal.localhost python manage.py runserver` y abrir http://portal.localhost:8000/
(o, con `DEBUG`, http://localhost:8000/sitio/).

## Administración

**★ Imágenes y videos del sitio** (primer lugar para cambiar fotos): una sola pantalla en
`https://<dominio principal>/admin/portal/medios/`, ordenada como la página. Usar el admin del dominio
principal: en el de originalidad las miniaturas no se ven. Los videos admiten hasta 15 MB.
El directorio se arma en «directorio: grupos» y «directorio: personas».

Todo se edita en `/admin/` › «Sitio web institucional»: configuración (contacto, redes, mensaje y video de
la directora), menú (pestaña › columna › enlace), páginas con sus PDF, portada (imagen o video MP4),
noticias, galería, directorio, cifras, recorrido, plataformas, historia y mensajes recibidos.
Los textos entre corchetes `[ ]` son marcadores a reemplazar por información oficial.
