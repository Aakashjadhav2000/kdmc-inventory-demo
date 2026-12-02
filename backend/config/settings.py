"""Local development and explicitly isolated synthetic Vercel demo settings."""
import os
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

DJANGO_ENV = os.environ.get('DJANGO_ENV', 'development')
VERCEL_DEMO = DJANGO_ENV == 'vercel-demo'
if DJANGO_ENV != 'development' and not (VERCEL_DEMO and os.environ.get('VERCEL') == '1'):
    raise ImproperlyConfigured('Only local development and Vercel synthetic-demo settings are supported.')

SECRET_KEY = os.environ['DJANGO_SECRET_KEY']
if len(SECRET_KEY) < 64:
    raise ImproperlyConfigured('DJANGO_SECRET_KEY must contain at least 64 characters.')
DEBUG = False
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'backend']
if VERCEL_DEMO:
    ALLOWED_HOSTS += ['.vercel.app']
ROOT_URLCONF = 'config.urls'
INSTALLED_APPS = ['django.contrib.auth','django.contrib.contenttypes','django.contrib.sessions','apps.identity','apps.organization','apps.operations']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware','django.contrib.sessions.middleware.SessionMiddleware','django.middleware.common.CommonMiddleware','django.middleware.csrf.CsrfViewMiddleware','django.contrib.auth.middleware.AuthenticationMiddleware','django.middleware.clickjacking.XFrameOptionsMiddleware']
if VERCEL_DEMO:
    if os.environ.get('KDMC_DEMO') != '1':
        raise ImproperlyConfigured('KDMC_DEMO=1 is required for the synthetic Vercel demo.')
    if not os.environ.get('KDMC_DEMO_PASSWORD'):
        raise ImproperlyConfigured('KDMC_DEMO_PASSWORD is required to seed the synthetic demo accounts.')
    database_url = os.environ.get('DATABASE_URL')
    if not database_url:
        raise ImproperlyConfigured('DATABASE_URL is required for the Vercel demo.')
    database = urlparse(database_url)
    if database.scheme not in ('postgres', 'postgresql') or not database.hostname or not database.path:
        raise ImproperlyConfigured('DATABASE_URL must be a PostgreSQL connection URL.')
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': unquote(database.path.lstrip('/')),
        'USER': unquote(database.username or ''),
        'PASSWORD': unquote(database.password or ''),
        'HOST': database.hostname,
        'PORT': database.port or 5432,
        'CONN_MAX_AGE': 0,
        'OPTIONS': {'sslmode': 'require'},
    }}
else:
    DATABASES = {'default': {'ENGINE':'django.db.backends.postgresql','NAME':os.environ['POSTGRES_DB'],'USER':os.environ['POSTGRES_USER'],'PASSWORD':os.environ['POSTGRES_PASSWORD'],'HOST':os.environ['POSTGRES_HOST'],'PORT':os.environ.get('POSTGRES_PORT', '5432')}}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
AUTH_USER_MODEL = 'identity.Employee'
TIME_ZONE = 'Asia/Kolkata'
USE_TZ = True
PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher','django.contrib.auth.hashers.PBKDF2PasswordHasher']
AUTH_PASSWORD_VALIDATORS = [{'NAME': 'django.contrib.auth.password_validation.' + name} for name in ['UserAttributeSimilarityValidator','MinimumLengthValidator','CommonPasswordValidator','NumericPasswordValidator']]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_SAMESITE = 'Strict'
if VERCEL_DEMO:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    CSRF_TRUSTED_ORIGINS = ['https://*.vercel.app']
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True

# Shared-password accounts are permitted only in a synthetic demo environment.
KDMC_DEMO = os.environ.get("KDMC_DEMO") == "1"
