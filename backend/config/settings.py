import os
from pathlib import Path

from config.environment import load_project_environment

BASE_DIR = Path(__file__).resolve().parent.parent
load_project_environment(BASE_DIR.parent)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-local-development-key-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
SUPA_PUBLIC_BASE_URL = os.getenv("SUPA_PUBLIC_BASE_URL", "").strip().rstrip("/")
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "platform_core",
    "webapp",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "platform_core.middleware.TenantContextMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR.parent / "web" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "webapp.context_processors.application_context",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

ENGINE = os.getenv("DJANGO_DB_ENGINE", "django.db.backends.sqlite3")
if ENGINE.endswith("sqlite3"):
    DATABASES = {
        "default": {
            "ENGINE": ENGINE,
            "NAME": os.getenv("DJANGO_DB_NAME", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": ENGINE,
            "NAME": os.getenv("POSTGRES_DB", "supa"),
            "USER": os.getenv("POSTGRES_APP_USER", os.getenv("POSTGRES_USER", "supa")),
            "PASSWORD": os.getenv("POSTGRES_APP_PASSWORD", os.getenv("POSTGRES_PASSWORD", "")),
            "HOST": os.getenv("POSTGRES_HOST", "localhost"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        }
    }

AUTH_USER_MODEL = "platform_core.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]
LOGIN_URL = "webapp:login"
LOGIN_REDIRECT_URL = "webapp:dashboard"
LOGOUT_REDIRECT_URL = "webapp:login"
LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR.parent / "web" / "static"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Email delivery: console backend locally, SMTP in deployed environments.
EMAIL_BACKEND = os.getenv(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("DJANGO_EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("DJANGO_EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_USE_SSL = os.getenv("DJANGO_EMAIL_USE_SSL", "false").lower() == "true"
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "SUPA <no-reply@example.invalid>")
EMAIL_TIMEOUT = int(os.getenv("DJANGO_EMAIL_TIMEOUT", "10"))
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ValueError("Configure either DJANGO_EMAIL_USE_TLS or DJANGO_EMAIL_USE_SSL, not both.")

# Use Redis for a shared throttle across workers when configured.
SUPA_REDIS_URL = os.getenv("SUPA_REDIS_URL", "").strip()
if SUPA_REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": SUPA_REDIS_URL,
            "TIMEOUT": 3600,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "supa-registration-throttle",
            "TIMEOUT": 3600,
        }
    }

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "platform_core.authentication.OIDCBearerAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "platform_core.pagination.DefaultPageNumberPagination",
    "EXCEPTION_HANDLER": "platform_core.api_errors.api_exception_handler",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "SUPA API",
    "DESCRIPTION": "Versioned API for the SUPA multi-tenant platform.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}


# OIDC resource-server settings. Values must match the Authentik provider's
# discovery document exactly; leave unset to keep bearer authentication disabled.
SUPA_OIDC_ISSUER = os.getenv("SUPA_OIDC_ISSUER", "").strip()
SUPA_OIDC_AUDIENCE = os.getenv("SUPA_OIDC_AUDIENCE", "").strip()
SUPA_OIDC_JWKS_URL = os.getenv("SUPA_OIDC_JWKS_URL", "").strip()
SUPA_OIDC_CLOCK_SKEW_SECONDS = int(os.getenv("SUPA_OIDC_CLOCK_SKEW_SECONDS", "30"))
