"""SignFlow 签约台 Django 配置（Django 5.1 + PostgreSQL）。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("SIGNFLOW_SECRET_KEY", "dev-signflow-insecure-secret")
DEBUG = os.environ.get("SIGNFLOW_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "contracts",
]

MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("SIGNFLOW_DB_NAME", "signflow"),
        "USER": os.environ.get("SIGNFLOW_DB_USER", "signflow"),
        "PASSWORD": os.environ.get("SIGNFLOW_DB_PASSWORD", "signflow_dev"),
        "HOST": os.environ.get("SIGNFLOW_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("SIGNFLOW_DB_PORT", "5432"),
    }
}

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
