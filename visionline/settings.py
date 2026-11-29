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
ROOT_URLCONF = "visionline.urls"
INSTALLED_APPS = ["django.contrib.staticfiles", "visionline"]
MIDDLEWARE = [
    "visionline.views.loopback_only",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 4096
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": "visionline",
    "USER": "visionline",
    "PASSWORD": os.environ.get("VISIONLINE_DB_PASSWORD", ""),
    "HOST": "127.0.0.1",
    "PORT": os.environ.get("VISIONLINE_DB_PORT", "5432"),
    "TEST": {"NAME": "test_visionline"},
    "OPTIONS": {"connect_timeout": 3},
}}
REPLAY_ROOT = Path(os.environ.get("VISIONLINE_REPLAY_DIR", BASE_DIR / "data/demo/replay")).resolve()
MODEL_PATH = Path(os.environ.get("VISIONLINE_MODEL", BASE_DIR / "artifacts/demo.json")).resolve()
