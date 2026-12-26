import importlib.util
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

BASE_DIR = Path(__file__).resolve().parents[1]
if (BASE_DIR / ".env").is_file():
    for line in (BASE_DIR / ".env").read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

DEBUG = False
SECRET_KEY = os.environ.get("VISIONLINE_SECRET", "")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS: list[str] = []


def _register_host(raw_host: str) -> None:
    host = raw_host.strip().lower()
    if not host or host in {"*", "localhost", "127.0.0.1", "[::1]"}:
        return
    if host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(host)
    origin = f"https://{host}"
    if origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(origin)


VISIONLINE_DEPLOYMENT_MODE = os.environ.get("VISIONLINE_DEPLOYMENT_MODE", "local").strip().lower()
if VISIONLINE_DEPLOYMENT_MODE not in {"local", "web"}:
    VISIONLINE_DEPLOYMENT_MODE = "local"

VISIONLINE_REMOTE_HOST = os.environ.get("VISIONLINE_REMOTE_HOST", "").strip().lower()
if VISIONLINE_REMOTE_HOST:
    _register_host(VISIONLINE_REMOTE_HOST)

for _extra_host in (os.environ.get("VISIONLINE_ALLOWED_HOSTS") or "").split(","):
    _register_host(_extra_host)

_render_host = (os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "").strip().lower()
if _render_host:
    _register_host(_render_host)

ROOT_URLCONF = "visionline.urls"
INSTALLED_APPS = ["django.contrib.staticfiles", "visionline"]
MIDDLEWARE = [
    "visionline.middleware.loopback_only",
    "django.middleware.security.SecurityMiddleware",
]
if importlib.util.find_spec("whitenoise") is not None:
    MIDDLEWARE.append("whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }
MIDDLEWARE.extend([
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
])
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
CSRF_COOKIE_HTTPONLY = True
VISIONLINE_HTTPS_ONLY = os.environ.get("VISIONLINE_HTTPS_ONLY") == "1"
if VISIONLINE_HTTPS_ONLY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 65536
DATA_UPLOAD_MAX_NUMBER_FIELDS = 50
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "visionline.ui_prefs.ui_preferences_context",
    ]},
}]


def build_database_config(env: dict[str, str] | None = None) -> dict[str, object]:
    source = os.environ if env is None else env
    db_options: dict[str, object] = {"connect_timeout": 3}
    if source.get("VISIONLINE_DB_SSLMODE"):
        db_options["sslmode"] = source["VISIONLINE_DB_SSLMODE"].strip()
    if source.get("VISIONLINE_DB_SSLROOTCERT"):
        db_options["sslrootcert"] = source["VISIONLINE_DB_SSLROOTCERT"].strip()

    database_url = source.get("DATABASE_URL", "").strip()
    db_engine = source.get("VISIONLINE_DB_ENGINE", "").strip().lower()
    conn_max_age = int(source.get("VISIONLINE_DB_CONN_MAX_AGE", "60"))

    if db_engine == "sqlite" or database_url.startswith("sqlite:///"):
        sqlite_path = (
            database_url.removeprefix("sqlite:///")
            if database_url.startswith("sqlite:///")
            else source.get("VISIONLINE_SQLITE_PATH", str(BASE_DIR / "visionline.sqlite3"))
        )
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": sqlite_path,
            "OPTIONS": {"timeout": 20},
        }

    if database_url.startswith(("postgres://", "postgresql://")):
        parsed = urlsplit(database_url)
        query = parse_qs(parsed.query)
        url_options = dict(db_options)
        if "sslmode" in query and query["sslmode"]:
            url_options["sslmode"] = query["sslmode"][0]
        elif (parsed.hostname or "") not in {"", "127.0.0.1", "localhost", "::1"}:
            url_options.setdefault("sslmode", "require")
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")) or "visionline",
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "127.0.0.1",
            "PORT": str(parsed.port or 5432),
            "CONN_MAX_AGE": conn_max_age,
            "CONN_HEALTH_CHECKS": True,
            "TEST": {"NAME": "test_visionline"},
            "OPTIONS": url_options,
        }

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": source.get("VISIONLINE_DB_NAME", "visionline"),
        "USER": source.get("VISIONLINE_DB_USER", "visionline"),
        "PASSWORD": source.get("VISIONLINE_DB_PASSWORD", ""),
        "HOST": source.get("VISIONLINE_DB_HOST", "127.0.0.1"),
        "PORT": source.get("VISIONLINE_DB_PORT", "5432"),
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": True,
        "TEST": {"NAME": "test_visionline"},
        "OPTIONS": db_options,
    }


DATABASES = {"default": build_database_config()}
REPLAY_ROOT = Path(os.environ.get("VISIONLINE_REPLAY_DIR", BASE_DIR / "data/demo/replay")).resolve()
MODEL_PATH = Path(os.environ.get("VISIONLINE_MODEL", BASE_DIR / "artifacts/demo.json")).resolve()
