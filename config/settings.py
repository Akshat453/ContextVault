"""
Django settings for the Internal Engineering Knowledge Search Platform.

This file configures every aspect of the Django project. It reads sensitive
values from .env using python-decouple so secrets never touch source code.
"""
import os
import warnings
from pathlib import Path
from decouple import config, Csv
from datetime import timedelta
from celery.schedules import crontab

# =============================================================================
# PATH CONFIGURATION
# =============================================================================
# BASE_DIR points to the project root (where manage.py lives).
# All other paths are built relative to this.
BASE_DIR = Path(__file__).resolve().parent.parent


def env_or_file(name, default='', cast=str):
    """
    Read secrets from either NAME or NAME_FILE.

    *_FILE is useful for Docker secrets and similar secret mounts where the
    secret arrives as a file path instead of an environment variable value.
    """
    file_var = os.environ.get(f'{name}_FILE', '').strip()
    if file_var:
        try:
            value = Path(file_var).read_text(encoding='utf-8').strip()
        except OSError as exc:
            raise RuntimeError(f"Unable to read secret file for {name}: {file_var}") from exc
        return cast(value) if cast else value
    return config(name, default=default, cast=cast)


# =============================================================================
# SECURITY SETTINGS
# =============================================================================
# SECRET_KEY: Django uses this for cryptographic signing (sessions, tokens).
# NEVER hardcode in production — always read from .env.
SECRET_KEY = env_or_file('DJANGO_SECRET_KEY', default='insecure-dev-key-change-me')

# DEBUG: Shows detailed error pages. MUST be False in production.
DEBUG = config('DJANGO_DEBUG', default=False, cast=bool)
DJANGO_SECURE_SSL = config('DJANGO_SECURE_SSL', default=False, cast=bool)
ENABLE_PRODUCTION_SECURITY = DJANGO_SECURE_SSL or not DEBUG

# ALLOWED_HOSTS: Which hostnames Django will serve. Prevents HTTP Host attacks.
ALLOWED_HOSTS = config('DJANGO_ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())


# =============================================================================
# APPLICATION DEFINITION
# =============================================================================
# Apps are listed in loading order:
#   1. Django built-ins (admin, auth, sessions, etc.)
#   2. Third-party packages (REST framework, CORS)
#   3. Our custom apps (the 5 RAG pipeline apps + core)
INSTALLED_APPS = [
    # --- Django Built-in Apps ---
    'django.contrib.admin',          # Admin panel for managing data
    'django.contrib.auth',           # User authentication system
    'django.contrib.contenttypes',   # Content type framework (needed by auth)
    'django.contrib.sessions',       # Session management
    'django.contrib.messages',       # Flash messages framework
    'django.contrib.staticfiles',    # Serves static files (CSS, JS)

    # --- Third-Party Apps ---
    'rest_framework',                # Django REST Framework for API endpoints
    'rest_framework_simplejwt',      # JWT authentication for API clients
    'rest_framework_simplejwt.token_blacklist',  # Refresh token blacklist
    'corsheaders',                   # CORS headers for React frontend
    'django_filters',                # Filtering for DRF querysets

    # --- Project Apps ---
    'apps.accounts',                 # Custom user model and RBAC
    'apps.core',                     # Health checks, shared utilities
    'apps.documents',                # Document model, upload, metadata
    'apps.ingestion',                # Document parsing, chunking, embedding
    'apps.retrieval',                # Semantic search against Qdrant
    'apps.chat',                     # Chat sessions, LLM answer generation
    'apps.analytics',                # Usage tracking, query analytics
    'apps.org_config',               # Organization configuration overrides
]


# =============================================================================
# MIDDLEWARE
# =============================================================================
# Middleware processes every request/response in order (top to bottom for
# requests, bottom to top for responses).
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',         # HTTPS, HSTS headers
    'django.middleware.clickjacking.XFrameOptionsMiddleware',# Clickjack protection
    'apps.core.security.LegacyXssProtectionMiddleware',      # Legacy X-XSS-Protection header
    'corsheaders.middleware.CorsMiddleware',                 # CORS — must be high up
    'django.contrib.sessions.middleware.SessionMiddleware',  # Session handling
    'django.middleware.common.CommonMiddleware',             # URL normalization
    'django.middleware.csrf.CsrfViewMiddleware',             # CSRF protection
    'django.contrib.auth.middleware.AuthenticationMiddleware',# Attach user to request
    'django.contrib.messages.middleware.MessageMiddleware',  # Flash messages
]

# Security headers and cookie flags are strict in production but relaxed
# in local HTTP development so login, cookies, and PDF previews keep working.
SECURE_BROWSER_XSS_FILTER = ENABLE_PRODUCTION_SECURITY
SECURE_CONTENT_TYPE_NOSNIFF = ENABLE_PRODUCTION_SECURITY
X_FRAME_OPTIONS = 'DENY' if ENABLE_PRODUCTION_SECURITY else 'SAMEORIGIN'
SECURE_HSTS_SECONDS = 31536000 if ENABLE_PRODUCTION_SECURITY else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = ENABLE_PRODUCTION_SECURITY
SESSION_COOKIE_SECURE = ENABLE_PRODUCTION_SECURITY
CSRF_COOKIE_SECURE = ENABLE_PRODUCTION_SECURITY


# =============================================================================
# URL CONFIGURATION
# =============================================================================
ROOT_URLCONF = 'config.urls'


# =============================================================================
# TEMPLATES
# =============================================================================
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]


# =============================================================================
# WSGI / ASGI
# =============================================================================
WSGI_APPLICATION = 'config.wsgi.application'


# =============================================================================
# DATABASE — PostgreSQL via Docker
# =============================================================================
# We use PostgreSQL instead of SQLite because:
#   - It handles concurrent reads/writes (multiple users searching at once)
#   - It supports full-text search as a fallback to vector search
#   - It's production-grade and scales well
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='knowledge_db'),
        'USER': config('DB_USER', default='knowledge_user'),
        'PASSWORD': env_or_file('DB_PASSWORD', default='knowledge_pass'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
        'OPTIONS': {
            'connect_timeout': 5,  # Fail fast if DB is unreachable
        },
    }
}


# =============================================================================
# PASSWORD VALIDATION
# =============================================================================
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# =============================================================================
# INTERNATIONALIZATION
# =============================================================================
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'  # IST for Indian development team
USE_I18N = True
USE_TZ = True               # Store datetimes in UTC, display in TIME_ZONE


# =============================================================================
# STATIC & MEDIA FILES
# =============================================================================
# Static files: CSS, JavaScript, images shipped with the app
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Media files: User-uploaded documents (PDFs, DOCXs, etc.)
# These are the raw files engineers upload for the RAG pipeline to process.
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'


# =============================================================================
# DEFAULT PRIMARY KEY TYPE
# =============================================================================
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
AUTH_USER_MODEL = 'accounts.User'


# =============================================================================
# DJANGO REST FRAMEWORK
# =============================================================================
# Global DRF settings that apply to all API views.
REST_FRAMEWORK = {
    # Default pagination: every list endpoint returns 20 items per page.
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,

    # JSON renderer only — we're building an API, not serving HTML.
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],

    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'apps.accounts.authentication.ApiKeyAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],

    # Allow browsable API in development for easy testing.
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],

    # Datetime format for consistency across all API responses
    'DATETIME_FORMAT': '%Y-%m-%dT%H:%M:%SZ',
}

# In debug mode, add the browsable API renderer for easy testing
if DEBUG:
    REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'].append(
        'rest_framework.renderers.BrowsableAPIRenderer'
    )

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}


# =============================================================================
# CORS CONFIGURATION — For React Frontend
# =============================================================================
# CORS (Cross-Origin Resource Sharing) allows the React dev server
# (localhost:3000) to make API calls to Django (localhost:8000).
# Without this, browsers block cross-origin requests.
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:3000,http://127.0.0.1:3000',
    cast=Csv()
)
CORS_ALLOW_CREDENTIALS = True  # Allow cookies/auth headers in CORS requests


# =============================================================================
# QDRANT CONFIGURATION
# =============================================================================
QDRANT_HOST = config('QDRANT_HOST', default='localhost')
QDRANT_PORT = config('QDRANT_PORT', default=6333, cast=int)
QDRANT_COLLECTION_NAME = config('QDRANT_COLLECTION_NAME', default='engineering_docs')
QDRANT_API_KEY = env_or_file('QDRANT_API_KEY', default='')


# =============================================================================
# GROQ CONFIGURATION
# =============================================================================
GROQ_API_KEY = env_or_file('GROQ_API_KEY', default='')
GROQ_MODEL = config('GROQ_MODEL', default='llama-3.3-70b-versatile')
GROQ_MAX_TOKENS = config('GROQ_MAX_TOKENS', default=1024, cast=int)
GROQ_TEMPERATURE = config('GROQ_TEMPERATURE', default=0.1, cast=float)


# =============================================================================
# EMBEDDING MODEL CONFIGURATION
# =============================================================================
EMBEDDING_MODEL = config('EMBEDDING_MODEL', default='multi-qa-MiniLM-L6-cos-v1')
ORG_CONFIG_PATH = config('ORG_CONFIG_PATH', default=str(BASE_DIR / 'org_config.yaml'))
EMBEDDING_DIMENSION = config('EMBEDDING_DIMENSION', default=384, cast=int)
GITHUB_APP_ID = config('GITHUB_APP_ID', default='')
GITHUB_APP_PRIVATE_KEY_PATH = config('GITHUB_APP_PRIVATE_KEY_PATH', default='')
GITHUB_INSTALLATION_ID = config('GITHUB_INSTALLATION_ID', default='')
GITHUB_ORG_NAME = config('GITHUB_ORG_NAME', default='')
GITHUB_WEBHOOK_SECRET = config('GITHUB_WEBHOOK_SECRET', default='')
GITHUB_API_BASE_URL = config('GITHUB_API_BASE_URL', default='https://api.github.com')
GITHUB_SYNC_DEFAULT_BRANCH = config('GITHUB_SYNC_DEFAULT_BRANCH', default='main')


# =============================================================================
# DOCUMENT PROCESSING CONFIGURATION
# =============================================================================
CHUNK_SIZE = config('CHUNK_SIZE', default=800, cast=int)
CHUNK_OVERLAP = config('CHUNK_OVERLAP', default=150, cast=int)
MAX_UPLOAD_SIZE_MB = config('MAX_UPLOAD_SIZE_MB', default=50, cast=int)
SEARCH_RATE_LIMIT_PER_MINUTE = config('SEARCH_RATE_LIMIT_PER_MINUTE', default='20/m')
SEARCH_RATE_LIMIT_PER_HOUR = config('SEARCH_RATE_LIMIT_PER_HOUR', default='100/h')
SEARCH_RATE_LIMIT_PER_DAY = config('SEARCH_RATE_LIMIT_PER_DAY', default='500/d')
USER_DAILY_SEARCH_LIMIT = config('USER_DAILY_SEARCH_LIMIT', default=50, cast=int)
UPLOAD_RATE_LIMIT_PER_HOUR = config('UPLOAD_RATE_LIMIT_PER_HOUR', default='10/h')
MAX_CONCURRENT_UPLOADS = config('MAX_CONCURRENT_UPLOADS', default=5, cast=int)
MAX_DAILY_LLM_TOKENS = config('MAX_DAILY_LLM_TOKENS', default=500000, cast=int)
REDIS_URL = config('REDIS_URL', default='redis://localhost:6379/0')
REDIS_CACHE_URL = config('REDIS_CACHE_URL', default='redis://localhost:6379/1')

# Django's max upload size in bytes (MAX_UPLOAD_SIZE_MB converted)
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024


# =============================================================================
# CELERY CONFIGURATION — Async Task Queue
# =============================================================================
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE
CELERY_ENABLE_UTC = USE_TZ
CELERY_TASK_TRACK_STARTED = True
CELERY_RESULT_EXPIRES = 24 * 60 * 60
CELERY_BEAT_SCHEDULE = {
    'cleanup-old-searches-daily': {
        'task': 'apps.retrieval.tasks.cleanup_old_searches_task',
        'schedule': crontab(hour=2, minute=0),
    },
}


# =============================================================================
# CACHES CONFIGURATION — Redis-backed shared cache
# =============================================================================
try:
    import django_redis  # noqa: F401
except ImportError:
    warnings.warn(
        "django-redis is not installed. Falling back to local-memory cache. "
        "Search/embedding/analytics cache behavior will work for development, "
        "but Redis-backed invalidation and shared cache behavior require "
        "`pip install django-redis`.",
        RuntimeWarning,
    )
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'knowledge-search-dev-cache',
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': REDIS_CACHE_URL,
            'KEY_PREFIX': 'knowledge_search',
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            },
        }
    }


# =============================================================================
# LOGGING
# =============================================================================
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'apps': {'handlers': ['console'], 'level': 'DEBUG', 'propagate': False},
    },
}
