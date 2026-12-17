import os
from decimal import Decimal
from math import isfinite
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


DEBUG = os.getenv('DEBUG', 'true').lower() in ('true', '1', 'yes')
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'django-insecure-local-only' if DEBUG else '')
ALLOWED_HOSTS = [
    host.strip() for host in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')
    if host.strip()
]

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    CSRF_TRUSTED_ORIGINS = [f'https://{host}' for host in ALLOWED_HOSTS]
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.gis',
    'rest_framework',
    'apps.routing',
    'apps.stations',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# Station geography requires PostGIS in every environment, including tests.
DATABASES = {
    'default': {
        'ENGINE': 'django.contrib.gis.db.backends.postgis',
        'HOST': os.getenv('POSTGRES_HOST', 'localhost'),
        'PORT': os.getenv('POSTGRES_PORT', '5432'),
        'NAME': os.getenv('POSTGRES_DB', 'spotter'),
        'USER': os.getenv('POSTGRES_USER', 'spotter'),
        'PASSWORD': os.getenv('POSTGRES_PASSWORD', ''),
    }
}

AWS_LOCATION_REGION = os.getenv('AWS_LOCATION_REGION', 'us-east-1')
AWS_LOCATION_SERVER_KEY = os.getenv('AWS_LOCATION_SERVER_KEY', '')
AWS_LOCATION_BROWSER_KEY = os.getenv('AWS_LOCATION_BROWSER_KEY', '')
AWS_LOCATION_TIMEOUT_SECONDS = float(os.getenv('AWS_LOCATION_TIMEOUT_SECONDS', '10'))
AWS_LOCATION_MAX_REQUESTS = int(os.getenv('AWS_LOCATION_MAX_REQUESTS', '2500'))
STATION_SEARCH_RADIUS_METERS = float(os.getenv('STATION_SEARCH_RADIUS_METERS', '1609.344'))
ROUTING_SAFETY_BUFFER_MILES = Decimal(os.getenv('ROUTING_SAFETY_BUFFER_MILES', '10'))
if not isfinite(STATION_SEARCH_RADIUS_METERS) or STATION_SEARCH_RADIUS_METERS < 0:
    raise ImproperlyConfigured("STATION_SEARCH_RADIUS_METERS must be finite and nonnegative.")
if not ROUTING_SAFETY_BUFFER_MILES.is_finite() or ROUTING_SAFETY_BUFFER_MILES < 0:
    raise ImproperlyConfigured("ROUTING_SAFETY_BUFFER_MILES must be finite and nonnegative.")
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'TIMEOUT': int(os.getenv('CACHE_TTL_SECONDS', '300')),
    }
}


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
if not DEBUG:
    STORAGES = {
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    }

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
