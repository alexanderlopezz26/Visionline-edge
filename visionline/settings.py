import importlib.util
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if (BASE_DIR / ".env").is_file():
    for line in (BASE_DIR / ".env").read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

DEBUG = False
SECRET_KEY = os.environ.get("VISIONLINE_SECRET", "")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS = []

VISIONLINE_REMOTE_HOST = os.environ.get("VISIONLINE_REMOTE_HOST", "").strip().lower()
if VISIONLINE_REMOTE_HOST and VISIONLINE_REMOTE_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(VISIONLINE_REMOTE_HOST)
    CSRF_TRUSTED_ORIGINS.append(f"https://{VISIONLINE_REMOTE_HOST}")

ROOT_URLCONF = "visionline.urls"
INSTALLED_APPS = ["django.contrib.staticfiles", "visionline"]
MIDDLEWARE = [
    "visionline.middleware.loopback_only",
    "django.middleware.security.SecurityMiddleware",
]
if importlib.util.find_spec("whitenoise") is not None:
    MIDDLEWARE.append("whitenoise.middleware.WhiteNoiseMiddleware")
MIDDLEWARE.extend([
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
])
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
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
_DB_OPTIONS = {"connect_timeout": 3}
if os.environ.get("VISIONLINE_DB_SSLMODE"):
    _DB_OPTIONS["sslmode"] = os.environ["VISIONLINE_DB_SSLMODE"].strip()
if os.environ.get("VISIONLINE_DB_SSLROOTCERT"):
    _DB_OPTIONS["sslrootcert"] = os.environ["VISIONLINE_DB_SSLROOTCERT"].strip()

_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
_DB_ENGINE = os.environ.get("VISIONLINE_DB_ENGINE", "").strip().lower()
_CONN_MAX_AGE = int(os.environ.get("VISIONLINE_DB_CONN_MAX_AGE", "60"))

if _DB_ENGINE == "sqlite" or _DATABASE_URL.startswith("sqlite:///"):
    _sqlite_path = (
        _DATABASE_URL.removeprefix("sqlite:///")
        if _DATABASE_URL.startswith("sqlite:///")
        else os.environ.get("VISIONLINE_SQLITE_PATH", str(BASE_DIR / "visionline.sqlite3"))
    )
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": _sqlite_path,
        "OPTIONS": {"timeout": 20},
    }}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("VISIONLINE_DB_NAME", "visionline"),
        "USER": os.environ.get("VISIONLINE_DB_USER", "visionline"),
        "PASSWORD": os.environ.get("VISIONLINE_DB_PASSWORD", ""),
        "HOST": os.environ.get("VISIONLINE_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("VISIONLINE_DB_PORT", "5432"),
        "CONN_MAX_AGE": _CONN_MAX_AGE,
        "CONN_HEALTH_CHECKS": True,
        "TEST": {"NAME": "test_visionline"},
        "OPTIONS": _DB_OPTIONS,
    }}
REPLAY_ROOT = Path(os.environ.get("VISIONLINE_REPLAY_DIR", BASE_DIR / "data/demo/replay")).resolve()
MODEL_PATH = Path(os.environ.get("VISIONLINE_MODEL", BASE_DIR / "artifacts/demo.json")).resolve()
