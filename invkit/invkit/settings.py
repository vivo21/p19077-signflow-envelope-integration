"""invkit Django 配置（Django 5.1 + DRF 3.15 + PostgreSQL）。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("INVKIT_SECRET_KEY", "invkit-local-development-secret")
DEBUG = os.environ.get("INVKIT_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "rest_framework",
    "invoices",
]

MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "invkit.urls"
WSGI_APPLICATION = "invkit.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("INVKIT_DB_NAME", "invkit"),
        "USER": os.environ.get("INVKIT_DB_USER", "invkit"),
        "PASSWORD": os.environ.get("INVKIT_DB_PASSWORD", "invkit_dev"),
        "HOST": os.environ.get("INVKIT_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("INVKIT_DB_PORT", "5432"),
    }
}

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
}

INVKIT_PLATFORM_URL = os.environ.get("INVKIT_PLATFORM_URL", "http://127.0.0.1:8209").rstrip("/")
INVKIT_WEBHOOK_SECRET = os.environ.get("INVKIT_WEBHOOK_SECRET", "invkit-webhook-secret-local")
INVKIT_PLATFORM_TIMEOUT = float(os.environ.get("INVKIT_PLATFORM_TIMEOUT", "5"))
INVKIT_RETRY_BASE_SECONDS = float(os.environ.get("INVKIT_RETRY_BASE_SECONDS", "0.2"))
INVKIT_POLL_BASE_SECONDS = float(os.environ.get("INVKIT_POLL_BASE_SECONDS", "1.0"))
INVKIT_CIRCUIT_FAILURES = int(os.environ.get("INVKIT_CIRCUIT_FAILURES", "5"))
INVKIT_CIRCUIT_SECONDS = int(os.environ.get("INVKIT_CIRCUIT_SECONDS", "60"))
INVKIT_MAX_INVOICE_CENTS = int(os.environ.get("INVKIT_MAX_INVOICE_CENTS", "10000000"))
INVKIT_MAX_CALLBACK_AGE = int(os.environ.get("INVKIT_MAX_CALLBACK_AGE", "300"))
