from pathlib import Path
import os

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

LOCAL_ENV_FILE = BASE_DIR / ".env.local"
PRODUCTION_ENV_FILE = BASE_DIR / ".env"
ENV_FILE_OVERRIDE = os.getenv("DJANGO_ENV_FILE", "").strip()

if ENV_FILE_OVERRIDE:
    ENV_FILE = Path(ENV_FILE_OVERRIDE).expanduser()

    if not ENV_FILE.is_absolute():
        ENV_FILE = BASE_DIR / ENV_FILE
elif LOCAL_ENV_FILE.exists():
    ENV_FILE = LOCAL_ENV_FILE
else:
    ENV_FILE = PRODUCTION_ENV_FILE

if not ENV_FILE.exists():
    raise RuntimeError(
        f"No se encontró el archivo de entorno: {ENV_FILE}"
    )

load_dotenv(ENV_FILE, override=False)


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return int(default)


def env_list(name, default=""):
    return [
        value.strip()
        for value in os.getenv(name, default).split(",")
        if value.strip()
    ]


DJANGO_ENV = os.getenv(
    "DJANGO_ENV",
    "local" if ENV_FILE == LOCAL_ENV_FILE else "production",
).strip().lower()

if DJANGO_ENV not in {
    "local",
    "production",
}:
    raise RuntimeError(
        "DJANGO_ENV debe ser 'local' o 'production'"
    )

IS_PRODUCTION = DJANGO_ENV == "production"


SECRET_KEY = os.getenv("SECRET_KEY", "").strip()

if not SECRET_KEY:
    raise RuntimeError(
        f"SECRET_KEY no está configurada en {ENV_FILE.name}"
    )


DEBUG = env_bool(
    "DEBUG",
    not IS_PRODUCTION,
)

if IS_PRODUCTION and DEBUG:
    raise RuntimeError(
        "DEBUG no puede estar activado en producción"
    )


ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS",
    "127.0.0.1,localhost" if not IS_PRODUCTION else "",
)

CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    "",
)

if IS_PRODUCTION and not ALLOWED_HOSTS:
    raise RuntimeError(
        "ALLOWED_HOSTS no está configurado en producción"
    )


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.accounts.apps.AccountsConfig",
    "apps.documents",
    "apps.analysis",
    "apps.reports",
    "apps.redaccion",
    "apps.certificates",
    "apps.manual",
    # Votación Miss y Mister del aniversario (temporal, subdominio propio).
    "apps.aniversario",
    # Sitio web institucional (dominio principal), administrable desde /admin/.
    "apps.portal",
]


AUTH_USER_MODEL = "accounts.User"


MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Solo actúa si el host es ANIVERSARIO_HOST: le asigna su propio urlconf.
    # Para cualquier otro host (originalidad) no hace nada.
    "apps.aniversario.middleware.HostUrlconfMiddleware",
    # Igual para el dominio principal: sirve el sitio web institucional.
    "apps.portal.middleware.PortalHostMiddleware",
    # Sirve los estáticos ya recogidos por collectstatic sin depender de
    # DEBUG ni de un servidor web aparte (útil detrás del túnel Cloudflare).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


ROOT_URLCONF = "config.urls"


# --- Aniversario (votación Miss y Mister) -----------------------------------
# Host público del concurso; vacío = app desactivada en cualquier host.
ANIVERSARIO_HOST_PRODUCCION = "aniversario.iesp-alfonsobarranteslingan.edu.pe"
# En producción el subdominio queda activo sin tocar el .env; ANIVERSARIO_HOST=
# (vacío) en el .env lo apaga, y en local se usa p. ej. aniversario.localhost.
ANIVERSARIO_HOST = os.getenv(
    "ANIVERSARIO_HOST",
    ANIVERSARIO_HOST_PRODUCCION if IS_PRODUCTION else "",
).strip().lower()

# Cada subdominio sirve su propia app (ver HostUrlconfMiddleware); el de
# aniversario se agrega solo a ALLOWED_HOSTS y CSRF_TRUSTED_ORIGINS.
if ANIVERSARIO_HOST:
    if ANIVERSARIO_HOST not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(ANIVERSARIO_HOST)
    _origen_aniversario = (
        f"https://{ANIVERSARIO_HOST}" if IS_PRODUCTION else f"http://{ANIVERSARIO_HOST}:8000"
    )
    if _origen_aniversario not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_origen_aniversario)
# --- Portal (sitio web institucional) ---------------------------------------
# Hosts que sirven el portal en vez de originalidad. En producción el dominio
# raíz y www; PORTAL_HOSTS= (vacío) lo apaga. En local: p. ej. portal.localhost
# (o /sitio/ con DEBUG).
PORTAL_HOSTS = env_list(
    "PORTAL_HOSTS",
    "iesp-alfonsobarranteslingan.edu.pe,www.iesp-alfonsobarranteslingan.edu.pe"
    if IS_PRODUCTION else "",
)
PORTAL_HOSTS = [h.strip().lower() for h in PORTAL_HOSTS if h.strip()]
for _h in PORTAL_HOSTS:
    if _h not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_h)
    _o = f"https://{_h}" if IS_PRODUCTION else f"http://{_h}:8000"
    if _o not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_o)
PORTAL_URL_ORIGINALIDAD = os.getenv(
    "PORTAL_URL_ORIGINALIDAD", "https://originalidad.iesp-alfonsobarranteslingan.edu.pe"
)

# Desde qué REMOTE_ADDR se creen X-Real-IP / X-Forwarded-For (Nginx local).
ANIVERSARIO_PROXIES_CONFIANZA = env_list(
    "ANIVERSARIO_PROXIES_CONFIANZA",
    "127.0.0.1,::1",
)
ANIVERSARIO_CONTEO_TTL = env_int("ANIVERSARIO_CONTEO_TTL", 20)
ANIVERSARIO_RATE_POR_MINUTO = env_int("ANIVERSARIO_RATE_POR_MINUTO", 30)
# Botón flotante de consultas por WhatsApp (solo dígitos, con código de país). Vacío = sin botón.
ANIVERSARIO_WHATSAPP = "".join(ch for ch in os.getenv("ANIVERSARIO_WHATSAPP", "51952416604") if ch.isdigit())
# Redis para conteo y rate limit compartidos entre workers. Usar un número de
# BD distinto al de Celery (p. ej. redis://127.0.0.1:6379/3).
ANIVERSARIO_CACHE_URL = os.getenv("ANIVERSARIO_CACHE_URL", "").strip()
if not ANIVERSARIO_CACHE_URL and IS_PRODUCTION:
    # Mismo Redis que Celery, pero en la BD 3 para no mezclar claves.
    _broker = os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0").strip()
    if _broker.startswith(("redis://", "rediss://")):
        from urllib.parse import urlsplit, urlunsplit

        ANIVERSARIO_CACHE_URL = urlunsplit(urlsplit(_broker)._replace(path="/3"))

# "default" es exactamente la caché implícita que Django ya usaba (LocMem):
# originalidad no cambia. Solo se agrega el alias "aniversario".
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    },
    "aniversario": (
        {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": ANIVERSARIO_CACHE_URL,
            "KEY_PREFIX": "aniv",
        }
        if ANIVERSARIO_CACHE_URL
        else {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "aniversario",
        }
    ),
}


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.institution_status",
                "apps.portal.context_processors.portal",
                "apps.documents.context_processors.pending_authorizations",
            ],
        },
    },
]


WSGI_APPLICATION = "config.wsgi.application"


DB_ENGINE = os.getenv(
    "DB_ENGINE",
    "django.db.backends.postgresql",
).strip()


if DB_ENGINE == "django.db.backends.sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    DB_NAME = os.getenv("DB_NAME", "").strip()
    DB_USER = os.getenv("DB_USER", "").strip()
    DB_PASSWORD = os.getenv("DB_PASSWORD", "").strip()
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1").strip()
    DB_PORT = os.getenv("DB_PORT", "5432").strip()
    DB_SSLMODE = os.getenv("DB_SSLMODE", "").strip()

    missing_database_variables = [
        variable
        for variable, value in {
            "DB_NAME": DB_NAME,
            "DB_USER": DB_USER,
            "DB_PASSWORD": DB_PASSWORD,
            "DB_HOST": DB_HOST,
            "DB_PORT": DB_PORT,
        }.items()
        if not value
    ]

    if missing_database_variables:
        raise RuntimeError(
            "Faltan variables de PostgreSQL: "
            + ", ".join(missing_database_variables)
        )

    DB_OPTIONS = {
        "connect_timeout": env_int(
            "DB_CONNECT_TIMEOUT",
            10,
        ),
    }

    if DB_SSLMODE:
        DB_OPTIONS["sslmode"] = DB_SSLMODE

    DATABASES = {
        "default": {
            "ENGINE": DB_ENGINE,
            "NAME": DB_NAME,
            "USER": DB_USER,
            "PASSWORD": DB_PASSWORD,
            "HOST": DB_HOST,
            "PORT": DB_PORT,
            "CONN_MAX_AGE": env_int(
                "DB_CONN_MAX_AGE",
                60 if IS_PRODUCTION else 0,
            ),
            "CONN_HEALTH_CHECKS": True,
            "ATOMIC_REQUESTS": env_bool(
                "DB_ATOMIC_REQUESTS",
                False,
            ),
            "OPTIONS": DB_OPTIONS,
        }
    }


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


LANGUAGE_CODE = "es-pe"

TIME_ZONE = "America/Lima"

USE_I18N = True

USE_TZ = True


STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"

STATICFILES_DIRS = (
    [BASE_DIR / "static"]
    if (BASE_DIR / "static").exists()
    else []
)

# Con DEBUG=False se usa el almacenamiento con manifiesto de WhiteNoise. Si
# `collectstatic` no se ha ejecutado (tests, primer arranque), no queremos que
# `{% static %}` reviente: se sirve la ruta sin hashear.
WHITENOISE_MANIFEST_STRICT = False

# En modo local (DJANGO_ENV=local) aunque DEBUG=False, WhiteNoise sirve también
# los archivos de STATICFILES_DIRS sin necesidad de collectstatic previo.
WHITENOISE_USE_FINDERS = not IS_PRODUCTION


MEDIA_URL = "/media/"

MEDIA_ROOT = BASE_DIR / "media"


if DEBUG:
    STORAGES = {
        "default": {
            "BACKEND": (
                "django.core.files.storage.FileSystemStorage"
            ),
        },
        "staticfiles": {
            "BACKEND": (
                "django.contrib.staticfiles.storage."
                "StaticFilesStorage"
            ),
        },
    }
else:
    STORAGES = {
        "default": {
            "BACKEND": (
                "django.core.files.storage.FileSystemStorage"
            ),
        },
        "staticfiles": {
            "BACKEND": (
                "whitenoise.storage."
                "CompressedManifestStaticFilesStorage"
            ),
        },
    }


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


LOGIN_URL = "/"

LOGIN_REDIRECT_URL = "/documentos/subir/"

LOGOUT_REDIRECT_URL = "/"


SECURE_PROXY_SSL_HEADER = (
    "HTTP_X_FORWARDED_PROTO",
    "https",
)

USE_X_FORWARDED_HOST = env_bool(
    "USE_X_FORWARDED_HOST",
    False,
)

SECURE_SSL_REDIRECT = env_bool(
    "SECURE_SSL_REDIRECT",
    IS_PRODUCTION,
)

SESSION_COOKIE_SECURE = env_bool(
    "SESSION_COOKIE_SECURE",
    IS_PRODUCTION,
)

CSRF_COOKIE_SECURE = env_bool(
    "CSRF_COOKIE_SECURE",
    IS_PRODUCTION,
)

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SAMESITE = "Lax"

# Página amable de "sesión expirada" en vez del 403 crudo de Django cuando
# falla la verificación CSRF (formulario enviado con la sesión ya caducada).
# El despachador del aniversario delega en apps.core.views.csrf_failure para
# cualquier host que no sea ANIVERSARIO_HOST (originalidad no cambia).
CSRF_FAILURE_VIEW = "apps.aniversario.views.csrf_failure"

SECURE_CONTENT_TYPE_NOSNIFF = True

SECURE_REFERRER_POLICY = "same-origin"

SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

X_FRAME_OPTIONS = "DENY"


SECURE_HSTS_SECONDS = env_int(
    "SECURE_HSTS_SECONDS",
    0,
)

SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool(
    "SECURE_HSTS_INCLUDE_SUBDOMAINS",
    False,
)

SECURE_HSTS_PRELOAD = env_bool(
    "SECURE_HSTS_PRELOAD",
    False,
)


# HSTS se activa solo para cada host (SECURE_HSTS_SECONDS). A propósito NO se
# extiende a todos los subdominios ni se inscribe en la lista «preload»: obligaría
# a HTTPS a cPanel, correo u otros subdominios y es muy difícil de revertir.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]


DATA_UPLOAD_MAX_MEMORY_SIZE = env_int(
    "DATA_UPLOAD_MAX_MEMORY_SIZE",
    52428800,
)

FILE_UPLOAD_MAX_MEMORY_SIZE = env_int(
    "FILE_UPLOAD_MAX_MEMORY_SIZE",
    5242880,
)

FILE_UPLOAD_PERMISSIONS = 0o644

FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755


BRAVE_SEARCH_API_KEY = os.getenv(
    "BRAVE_SEARCH_API_KEY",
    "",
).strip()

WEB_ANALYSIS_ENABLED = env_bool(
    "WEB_ANALYSIS_ENABLED",
    True,
)

BRAVE_SEARCH_COUNTRY = os.getenv(
    "BRAVE_SEARCH_COUNTRY",
    "ALL",
).strip()

BRAVE_SEARCH_LANG = os.getenv(
    "BRAVE_SEARCH_LANG",
    "es",
).strip()

WEB_ANALYSIS_TIMEOUT_SECONDS = env_int(
    "WEB_ANALYSIS_TIMEOUT_SECONDS",
    10,
)


# Señal experimental de detección de IA por perplejidad + burstiness
# (apps/analysis/engines/perplexity_detector.py). Requiere `torch` y
# `transformers` (ver requirements-local.txt) y carga un modelo de ~250MB en
# memoria. Default False a propósito: NO activar en producción hasta medir
# el impacto de tiempo/RAM en un servidor real (el actual tiene solo 2GB).
PERPLEXITY_AI_DETECTION_ENABLED = env_bool(
    "PERPLEXITY_AI_DETECTION_ENABLED",
    False,
)

# Cómo se aplica la señal de perplejidad (solo si la anterior está activa):
# - "global": una perplejidad para los primeros 900 tokens (motor actual).
# - "segments": todo el documento en segmentos de ~150-250 palabras; el %
#   es el de palabras evaluables en segmentos con score >= 50 (estilo
#   Turnitin). Ver apps/analysis/engines/ai_segments.py.
AI_DETECTION_MODE = os.getenv("AI_DETECTION_MODE", "global").strip().lower()

if AI_DETECTION_MODE not in {"global", "segments", "classifier"}:
    raise RuntimeError(
        "AI_DETECTION_MODE debe ser 'global', 'segments' o 'classifier'."
    )

# Modo "classifier": BETO afinado (apps/analysis/engines/ai_classifier.py).
# Solo INDICATIVO: queda en ai_score_breakdown["classifier"] y no cambia el
# % IA, el riesgo ni los certificados. El modelo (~420MB) vive fuera de git.
AI_CLASSIFIER_MODEL_DIR = os.getenv(
    "AI_CLASSIFIER_MODEL_DIR",
    str(Path.home() / "models" / "clasificador_ia"),
)

# Cómo se eligen las consultas a Brave:
# - "parrafos": una frase distintiva (8-14 palabras, sin citas ni cifras)
#   por párrafo de prosa, entre comillas, en orden de prioridad: prosa sin
#   citas, con citas (Autor, año), listas/tablas y al final los párrafos que
#   ya coincidieron con la base interna.
# - "tramos": modo anterior (8 tramos, 2 frases con comillas + 1 sin).
# Banco 2026-11-02, tesis completas con Brave real: recall de palabras web
# 10,9 % (tramos, 24 consultas) -> 26,0 % (parrafos, 40), FP de originales
# sin subir (6,76 -> 6,57 en los mismos 5).
WEB_QUERY_MODE = os.getenv("WEB_QUERY_MODE", "parrafos").strip().lower()

if WEB_QUERY_MODE not in {"parrafos", "tramos"}:
    raise RuntimeError("WEB_QUERY_MODE debe ser 'parrafos' o 'tramos'.")

# Solo modo "tramos": tramos en que se divide el documento.
WEB_ANALYSIS_MAX_QUERY_PHRASES = env_int(
    "WEB_ANALYSIS_MAX_QUERY_PHRASES",
    8,
)

WEB_ANALYSIS_MAX_PAGES_TOTAL = env_int(
    "WEB_ANALYSIS_MAX_PAGES_TOTAL",
    16,
)

# Tope de consultas a Brave por documento (cada una cuesta; $5 por 1000).
WEB_ANALYSIS_MAX_QUERIES = env_int(
    "WEB_ANALYSIS_MAX_QUERIES",
    40,
)

# Páginas que aporta como máximo cada consulta en el reparto por rondas.
WEB_ANALYSIS_MAX_PAGES_PER_QUERY = env_int(
    "WEB_ANALYSIS_MAX_PAGES_PER_QUERY",
    3,
)

# Resultados pedidos a Brave por consulta (máx. 20, mismo costo) y cuántos
# de ellos usa el análisis; extra_snippets trae hasta 5 fragmentos más por
# resultado.
BRAVE_SEARCH_COUNT = env_int("BRAVE_SEARCH_COUNT", 20)
BRAVE_EXTRA_SNIPPETS = env_bool("BRAVE_EXTRA_SNIPPETS", True)
WEB_RESULTS_PER_QUERY = env_int("WEB_RESULTS_PER_QUERY", 20)
WEB_USE_EXTRA_SNIPPETS = env_bool("WEB_USE_EXTRA_SNIPPETS", True)

# Solo modo "parrafos":
# - SNIPPET_MATCH: si un snippet trae >= 8 palabras seguidas de la frase
#   buscada, ese resultado se compara también por sus snippets (aunque la
#   página no se pueda descargar).
# - UNQUOTED_RETRY: una consulta con comillas sin resultados se repite sin
#   comillas solo si un párrafo vecino tuvo coincidencia.
# - ADAPTIVE_NEIGHBORS: una coincidencia adelanta la consulta de los
#   párrafos vecinos (la copia viene en bloques).
# - PAGE_VOTES: se descargan primero las URLs con la frase en el snippet y
#   las que salieron en varias consultas.
WEB_SNIPPET_MATCH = env_bool("WEB_SNIPPET_MATCH", True)
WEB_UNQUOTED_RETRY = env_bool("WEB_UNQUOTED_RETRY", True)
WEB_ADAPTIVE_NEIGHBORS = env_bool("WEB_ADAPTIVE_NEIGHBORS", True)
WEB_PAGE_VOTES = env_bool("WEB_PAGE_VOTES", True)

# PDFs web con el extractor de documentos (hasta WEB_PDF_MAX_MB) y fichas
# de repositorio que siguen su citation_pdf_url, respetando robots.txt.
WEB_FOLLOW_PDF = env_bool("WEB_FOLLOW_PDF", True)
WEB_PDF_MAX_MB = env_int("WEB_PDF_MAX_MB", 20)

# Tope de tiempo total por descarga de página o PDF (el timeout anterior es
# por lectura y no corta un servidor que manda a goteo).
WEB_PAGE_MAX_DOWNLOAD_SECONDS = env_int("WEB_PAGE_MAX_DOWNLOAD_SECONDS", 30)

# Vigencia de las caches web (apps/analysis/web_cache.py). Las respuestas de
# Brave y las páginas leídas se reutilizan: menos cuota y el mismo % web al
# reanalizar. Un fallo (bloqueo, timeout) se recuerda menos tiempo para
# volver a intentarlo pronto. 0 desactiva esa caché. Las entradas vencidas
# se borran con `python manage.py purge_web_cache`.
WEB_SEARCH_CACHE_DAYS = env_int("WEB_SEARCH_CACHE_DAYS", 30)
WEB_PAGE_CACHE_DAYS = env_int("WEB_PAGE_CACHE_DAYS", 30)
WEB_PAGE_FAILURE_CACHE_HOURS = env_int("WEB_PAGE_FAILURE_CACHE_HOURS", 24)


OAI_HARVEST_ENABLED = env_bool(
    "OAI_HARVEST_ENABLED",
    True,
)

# Motor de similitud (interna, OAI y web):
# - "chunk": fragmentos de 85 palabras con shingles y umbral (motor actual).
# - "span": tramos de palabras idénticas >= SIMILARITY_MIN_MATCH_WORDS,
#   unidos si los separan <= SIMILARITY_MAX_GAP_WORDS palabras, y cada
#   palabra atribuida a una sola fuente (estilo Turnitin).
SIMILARITY_ENGINE = os.getenv("SIMILARITY_ENGINE", "chunk").strip().lower()

if SIMILARITY_ENGINE not in {"chunk", "span"}:
    raise RuntimeError(
        "SIMILARITY_ENGINE debe ser 'chunk' o 'span'."
    )

# Recuperación de candidatos para el motor "chunk" ("span" usa siempre la
# nueva):
# - "vieja": top-40 fragmentos/registros por huellas compartidas.
# - "nueva": solo huellas raras (ver SIMILARITY_MAX_DOCUMENT_FREQUENCY),
#   agrupadas por documento y filtradas antes del corte.
SIMILARITY_RETRIEVAL = os.getenv("SIMILARITY_RETRIEVAL", "vieja").strip().lower()

if SIMILARITY_RETRIEVAL not in {"vieja", "nueva"}:
    raise RuntimeError(
        "SIMILARITY_RETRIEVAL debe ser 'vieja' o 'nueva'."
    )

SIMILARITY_MIN_MATCH_WORDS = env_int("SIMILARITY_MIN_MATCH_WORDS", 8)
SIMILARITY_MAX_GAP_WORDS = env_int("SIMILARITY_MAX_GAP_WORDS", 2)

# Paráfrasis ligera del motor "span": tramos cortos de
# >= SIMILARITY_MIN_SHORT_RUN palabras idénticas, en el mismo orden en el
# documento y la fuente y separados por <= SIMILARITY_MAX_GAP_WORDS
# palabras, se unen en un bloque si suma >= SIMILARITY_MIN_FUZZY_SPAN
# palabras con al menos SIMILARITY_MIN_FUZZY_RATIO idénticas. Se marcan como
# "paráfrasis/coincidencia aproximada". Se desactiva con
# SIMILARITY_MIN_SHORT_RUN >= SIMILARITY_MIN_MATCH_WORDS.
SIMILARITY_MIN_SHORT_RUN = env_int("SIMILARITY_MIN_SHORT_RUN", 4)
SIMILARITY_MIN_FUZZY_SPAN = env_int("SIMILARITY_MIN_FUZZY_SPAN", 15)
SIMILARITY_MIN_FUZZY_RATIO = float(os.getenv("SIMILARITY_MIN_FUZZY_RATIO", "0.7"))

# Una huella compartida por más fuentes que esto es una frase común ("de la
# presente investigación...") y no sirve para elegir candidatos.
SIMILARITY_MAX_DOCUMENT_FREQUENCY = env_int(
    "SIMILARITY_MAX_DOCUMENT_FREQUENCY",
    50,
)

# Documentos internos + registros OAI que pasan a la alineación.
SIMILARITY_MAX_CANDIDATES = env_int("SIMILARITY_MAX_CANDIDATES", 1000)

# Texto común (solo motor span): un tramo con al menos
# SIMILARITY_COMMON_TEXT_MIN_RATIO de sus huellas presentes en
# >= SIMILARITY_COMMON_TEXT_MIN_DOCS documentos distintos del corpus no cuenta
# para el % y se muestra en gris. Con 5 cae la plantilla de 7-10 tesis
# (Cronbach, V de Aiken); con 20 casi nada. 0 lo apaga.
SIMILARITY_COMMON_TEXT_MIN_DOCS = env_int("SIMILARITY_COMMON_TEXT_MIN_DOCS", 5)
SIMILARITY_COMMON_TEXT_MIN_RATIO = float(
    os.getenv("SIMILARITY_COMMON_TEXT_MIN_RATIO", "0.7")
)
# Frases genéricas: un tramo de menos de SIMILARITY_COMMON_TEXT_SHORT_RUN_WORDS
# palabras es común con SIMILARITY_COMMON_TEXT_SHORT_MIN_DOCS documentos (si
# es menor que el umbral general; 0 = el mismo umbral). Banco: con 4 los
# originales bajan 6,07 -> 5,39 % sin perder recall; con 3 las frases
# sueltas en PDF caen a 42,2.
SIMILARITY_COMMON_TEXT_SHORT_RUN_WORDS = env_int("SIMILARITY_COMMON_TEXT_SHORT_RUN_WORDS", 15)
SIMILARITY_COMMON_TEXT_SHORT_MIN_DOCS = env_int("SIMILARITY_COMMON_TEXT_SHORT_MIN_DOCS", 4)

# Plantilla que no cuenta para el %: recibo de Turnitin pegado (trn:oid,
# "Página X de Y - ...") y cabecera de la tabla de operacionalización de
# variables. Se descuenta como una cita (excluded_quote_ranges), aunque el
# análisis no excluya citas.
SIMILARITY_EXCLUDE_TEMPLATES = env_bool("SIMILARITY_EXCLUDE_TEMPLATES", True)

# Repositorios con endpoint OAI-PMH confirmado manualmente (verb=Identify
# respondió con <Identify> o <error> válido, probado en este orden:
# <dominio>/oai/request, <dominio>/server/oai/request,
# <dominio>/dspace-oai/request). Dominios de referencia tomados de
# WebCandidateCollector.ACADEMIC_DOMAINS en apps/analysis/engines/web_search.py
# (esa lista no se modifica).
#
# Repos probados SIN OAI-PMH confirmado (revisar manualmente más adelante):
#   - Repositorio UNSA (repositorio.unsa.edu.pe): los 3 patrones (/oai/request,
#     /server/oai/request, /dspace-oai/request) cierran la conexión sin
#     respuesta ("empty reply from server") tanto con curl como con
#     `requests`, incluso en "/" sin verb — no es un 403 de aplicación como
#     PUCP, parece un bloqueo a nivel TLS/conexión (similar a UNASAM).
#   - ALICIA - CONCYTEC (alicia.concytec.gob.pe): los 3 patrones devuelven 404,
#     no es DSpace en esa ruta; probablemente requiere descubrir su endpoint
#     OAI real (agregador propio de CONCYTEC/RENATI).
#   - Repositorio CONCYTEC (repositorio.concytec.gob.pe): timeout / 500 en
#     los 3 patrones.
#   - Repositorio UPN (repositorio.upn.edu.pe): los 3 patrones devuelven 200
#     pero sirven el HTML de la SPA (sin <Identify>), no hay ruta OAI activa.
#   - Repositorio UNASAM (repositorio.unasam.edu.pe): bloqueado por
#     bot-detection (Anubis) en los 3 patrones.
#   - Repositorio MINEDU (repositorio.minedu.gob.pe): timeout / 404 en los
#     3 patrones.
# {
#     "name": "ALICIA - CONCYTEC",
#     "domain": "alicia.concytec.gob.pe",
#     "base_url": "https://alicia.concytec.gob.pe/oai/request",
# },
# {
#     "name": "Repositorio CONCYTEC",
#     "domain": "repositorio.concytec.gob.pe",
#     "base_url": "https://repositorio.concytec.gob.pe/oai/request",
# },
# {
#     "name": "Repositorio UPN",
#     "domain": "repositorio.upn.edu.pe",
#     "base_url": "https://repositorio.upn.edu.pe/oai/request",
# },
# {
#     "name": "Repositorio UNASAM",
#     "domain": "repositorio.unasam.edu.pe",
#     "base_url": "https://repositorio.unasam.edu.pe/oai/request",
# },
# {
#     "name": "Repositorio MINEDU",
#     "domain": "repositorio.minedu.gob.pe",
#     "base_url": "https://repositorio.minedu.gob.pe/oai/request",
# },
OAI_HARVEST_REPOSITORIES = [
    {
        "name": "Repositorio UCV",
        "domain": "repositorio.ucv.edu.pe",
        "base_url": "https://repositorio.ucv.edu.pe/oai/request",
    },
    {
        "name": "Repositorio USIL",
        "domain": "repositorio.usil.edu.pe",
        "base_url": "https://repositorio.usil.edu.pe/server/oai/request",
    },
    {
        "name": "Repositorio UNE",
        "domain": "repositorio.une.edu.pe",
        "base_url": "https://repositorio.une.edu.pe/oai/request",
    },
    {
        "name": "Repositorio de Tesis PUCP",
        "domain": "tesis.pucp.edu.pe",
        "base_url": "https://tesis.pucp.edu.pe/oai/request",
    },
    {
        "name": "Repositorio UNI",
        "domain": "repositorio.uni.edu.pe",
        "base_url": "https://repositorio.uni.edu.pe/oai/request",
    },
    {
        "name": "Repositorio UNAP",
        "domain": "repositorio.unap.edu.pe",
        "base_url": "https://repositorio.unap.edu.pe/server/oai/request",
    },
    {
        "name": "Repositorio UPeU",
        "domain": "repositorio.upeu.edu.pe",
        "base_url": "https://repositorio.upeu.edu.pe/server/oai/request",
    },
]


LOG_LEVEL = os.getenv(
    "LOG_LEVEL",
    "INFO",
).strip().upper()


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": (
                "{levelname} {asctime} "
                "{name} {module} {message}"
            ),
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": [
            "console",
        ],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "django": {
            "handlers": [
                "console",
            ],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django.request": {
            "handlers": [
                "console",
            ],
            "level": "ERROR",
            "propagate": False,
        },
    },
}


# Email: se usa para la recuperación de contraseña (flujo integrado de Django).
# Si `EMAIL_HOST` está configurado se envía por SMTP; si no, los correos se
# imprimen en la consola (útil en local sin servidor de correo).
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 15)

EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "").strip() or (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend"
)

DEFAULT_FROM_EMAIL = os.getenv(
    "DEFAULT_FROM_EMAIL",
    'IESPP "Alfonso Barrantes Lingán" <no-reply@iesppabl.edu.pe>',
).strip()

SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL).strip()

# Validez del enlace de recuperación de contraseña (segundos). 3 días.
PASSWORD_RESET_TIMEOUT = env_int("PASSWORD_RESET_TIMEOUT", 259200)


# Celery: ejecuta el análisis de documentos en background (worker aparte) en
# vez de bloquear la petición HTTP. Default a Redis local — en producción se
# sobreescribe vía variables de entorno.
CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL",
    "redis://127.0.0.1:6379/0",
).strip()

CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    "redis://127.0.0.1:6379/0",
).strip()

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE

# Límites de tiempo (segundos) de la tarea de análisis. La perplejidad sola
# tarda ~6 min en documentos largos, así que 20 min de soft limit deja margen.
# Al superar el soft limit, execute() marca el documento como FAILED con un
# mensaje claro; el hard limit mata el proceso (lo recoge sweep_stale_jobs).
ANALYSIS_TASK_SOFT_TIME_LIMIT = env_int("ANALYSIS_TASK_SOFT_TIME_LIMIT", 20 * 60)
ANALYSIS_TASK_TIME_LIMIT = env_int("ANALYSIS_TASK_TIME_LIMIT", 25 * 60)

if ANALYSIS_TASK_SOFT_TIME_LIMIT >= ANALYSIS_TASK_TIME_LIMIT:
    raise RuntimeError(
        "ANALYSIS_TASK_SOFT_TIME_LIMIT debe ser menor que ANALYSIS_TASK_TIME_LIMIT."
    )

# Con acks_late, Redis reentrega una tarea no confirmada tras visibility_timeout
# (segundos). DEBE ser mayor que ANALYSIS_TASK_TIME_LIMIT: si no, Redis
# reencolaría un análisis que todavía está corriendo y se ejecutaría dos veces.
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "visibility_timeout": 3600,
}

if CELERY_BROKER_TRANSPORT_OPTIONS["visibility_timeout"] <= ANALYSIS_TASK_TIME_LIMIT:
    raise RuntimeError(
        "CELERY_BROKER_TRANSPORT_OPTIONS['visibility_timeout'] debe ser mayor "
        "que ANALYSIS_TASK_TIME_LIMIT."
    )


# Antigüedad (minutos sin actualizarse) a partir de la cual sweep_stale_jobs
# da por muerto un AnalysisJob en PENDING/QUEUED/RUNNING. Debe ser mayor que
# ANALYSIS_TASK_TIME_LIMIT: antes de eso el análisis puede seguir corriendo.
ANALYSIS_STALE_JOB_MINUTES = env_int(
    "ANALYSIS_STALE_JOB_MINUTES",
    ANALYSIS_TASK_TIME_LIMIT // 60 + 10,
)

if ANALYSIS_STALE_JOB_MINUTES * 60 <= ANALYSIS_TASK_TIME_LIMIT:
    raise RuntimeError(
        "ANALYSIS_STALE_JOB_MINUTES debe ser mayor que ANALYSIS_TASK_TIME_LIMIT."
    )


# Valores con los que se siembra «Permisos por rol» (RolePermission) al
# migrar. Después la fuente de verdad es esa tabla, editable en /admin; cambiar
# estas variables no altera las filas ya creadas.
SUBMISSION_LIMIT_TEACHER = int(os.getenv("SUBMISSION_LIMIT_TEACHER", "5"))
SUBMISSION_LIMIT_ALUMNI = int(os.getenv("SUBMISSION_LIMIT_ALUMNI", "3"))


# Igual que el backend por defecto, más acceso por correo para cuentas staff o
# superusuario (login de /admin/ con usuario o correo institucional).
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.UsernameOrStaffEmailBackend"]


# Asistente de redacción (apps.redaccion). El interruptor y los topes por rol
# se editan en /admin; aquí solo el proveedor del modelo de lenguaje.
REDACCION_LLM_PROVIDER = os.getenv("REDACCION_LLM_PROVIDER", "gemini")
REDACCION_LLM_MODEL = os.getenv("REDACCION_LLM_MODEL", "")
REDACCION_LLM_TIMEOUT = float(os.getenv("REDACCION_LLM_TIMEOUT", "45"))
# Modelos de reserva separados por comas si el principal está saturado; vacío =
# la reserva por defecto del proveedor (apps/redaccion/llm.py).
REDACCION_LLM_FALLBACK_MODELS = os.getenv("REDACCION_LLM_FALLBACK_MODELS", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
