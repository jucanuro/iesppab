# Reconstruir el corpus de tesis

El corpus del servidor AWS (UPeU ~747 + ALICIA ~366 tesis en texto completo,
5,77 M huellas) se perdió con el servidor. La cosecha **no guarda PDFs**: el
texto vive solo en la base (`analysis_oairecord`, `analysis_oaifulltext`,
`analysis_oaifulltextchunk`, `analysis_documentfingerprint`). Por eso lo que
sirve es **una base de datos** que lo tenga. Los documentos subidos por
usuarios eran de prueba: no se migran.

Plan: **1)** buscar en tu PC la base con más corpus, **2)** copiarla al
servidor nuevo, **3)** volver a cosechar solo lo que falte (gratis, no usa Brave).

## 1. Revisar en tu PC (WSL, ~5 min)

```bash
cd ~/projects/iesppab && git pull
# a) ¿Hay algún respaldo de PRODUCCIÓN descargado? (sería lo mejor)
ls -lh ~/backups/ ~/*.dump 2>/dev/null
find ~ /mnt/c/Users/*/Downloads -name "*.dump" -size +10M 2>/dev/null
# b) ¿Cuánto corpus tiene tu base local actual?
bash deploy/corpus/exportar_corpus.sh --solo-contar
```

c) ¿Cuánto tiene el respaldo local `pre_codigos_permisos_20261126.dump`? Se
carga en una base aparte (no toca tu base de trabajo):

```bash
U=$(grep ^DB_USER= .env.local | cut -d= -f2)
sudo -u postgres createdb -O "$U" corpus_respaldo
PGPASSWORD=$(grep ^DB_PASSWORD= .env.local | cut -d= -f2) \
  pg_restore -h 127.0.0.1 -U "$U" --no-owner -d corpus_respaldo ~/backups/pre_codigos_permisos_20261126.dump
DB_NAME=corpus_respaldo bash deploy/corpus/exportar_corpus.sh --solo-contar
```

Mándame las cifras de (a), (b) y (c) y elegimos la que tenga más
"texto completo OK".

> Si en (a) aparece un respaldo de **producción** (p. ej.
> `pre_autorizacion_envios_prod.dump`), avísame antes de seguir: se restaura
> entero y recuperamos todo, no solo el corpus.

## 2. Exportar, subir e importar

```bash
# PC: exporta la base elegida (sin DB_NAME= si es tu base local)
DB_NAME=corpus_respaldo bash deploy/corpus/exportar_corpus.sh
scp ~/backups/corpus_AAAAMMDD_HHMM.dump iesppab:~/corpus.dump
```

```bash
# servidor (ubuntu)
cd /var/www/projects/iesppab
sudo bash deploy/corpus/importar_corpus.sh ~/corpus.dump
```

El script hace respaldo antes, carga todo en una sola transacción (si falla, la
base queda igual), borra las huellas de documentos propios de la PC y muestra el
resumen (`python manage.py estado_corpus`).

Si la exportación dice que falta la migración `0010` de analysis, corre antes en
la PC `python manage.py migrate analysis` (sobre `corpus_respaldo`:
`DB_NAME=corpus_respaldo python manage.py migrate analysis`).

## 3. Cosechar lo que falte (en el servidor, dentro de tmux)

La cosecha es reanudable: salta lo que ya está en la base y solo descarga lo nuevo.

```bash
# servidor (ubuntu)
tmux new -s cosecha
cd /var/www/projects/iesppab
bash deploy/corpus/cosechar.sh upeu 1000      # ~4 h si empieza de cero
bash deploy/corpus/cosechar.sh alicia 1000    # ~5 h; 10 s entre consultas a ALICIA
# Ctrl+b y luego d para salir sin cortarlo · volver: tmux attach -t cosecha
# Avance desde otra sesión:
grep -E '^\[' ~/cosecha.log | tail
```

- Respeta robots.txt y pausas por repositorio; si un repositorio se cae, espera
  15 min y sigue (hasta 4 veces). Si aun así se detiene, repite el mismo comando.
- ALICIA busca por área OCDE 5.03.01 (Educación general, ~30 000 tesis); la materia libre "educación" solo daba ~670.
- ALICIA excluye por defecto UCV, UNE, USIL, PUCP (tesis. y repositorio.) y UNI (bloquean descargas o dan 404).
- Al terminar, `venv/bin/python manage.py estado_corpus` y prueba con los 4
  documentos del set de control.

## Tiempos y espacio

| Corpus | Tiempo de cosecha | Disco aprox. |
|---|---|---|
| UPeU (~900 fichas) | ~4 h | ~1 GB |
| ALICIA educación (1 000) | ~5 h | ~0,5 GB |

Con 80 GB de disco hay espacio para crecer a ~10 000 tesis (~8 GB).
