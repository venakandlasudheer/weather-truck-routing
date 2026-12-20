"""Django settings. Everything environment-specific comes from env vars (see ../.env.example)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
RUNNING_TESTS = "test" in sys.argv

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG or RUNNING_TESTS:
        SECRET_KEY = "insecure-development-key"
    else:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY (or DJANGO_DEBUG=1 for local development).")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])

INSTALLED_APPS = [
    "corsheaders",
    "rest_framework",
    "planner",
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",  # heatmap payloads compress ~5x
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves the built React app
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# The app is stateless: no database, no sessions, no auth.
DATABASES: dict = {}

USE_TZ = True
TIME_ZONE = "UTC"

# Upstream responses (geocoding, directions, forecasts) are cached in-process.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "TIMEOUT": 1800,
        "OPTIONS": {"MAX_ENTRIES": 6000},
    }
}

# Built React app is copied here by the Dockerfile; WhiteNoise serves it at "/".
WHITENOISE_ROOT = BASE_DIR / "frontend_dist"
WHITENOISE_INDEX_FILE = True

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173")

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "planner.exceptions.api_exception_handler",
    # Protects the Mapbox / Open-Meteo quotas of a publicly hosted demo.
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": os.environ.get("API_RATE_LIMIT", "120/min")},
    "NUM_PROXIES": int(os.environ.get("NUM_PROXIES", "1")),
}

# --- Trip planner settings -------------------------------------------------
MAPBOX_TOKEN = os.environ.get("MAPBOX_TOKEN", "")
GEOCODE_COUNTRY = os.environ.get("GEOCODE_COUNTRY", "us")

OPEN_METEO_URL = os.environ.get("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
OPEN_METEO_API_KEY = os.environ.get("OPEN_METEO_API_KEY", "")  # only for the paid "customer" endpoint

# Backup forecast source (MET Norway, free, no key) used when Open-Meteo's free quota is exhausted.
# MET Norway requires an identifying User-Agent with contact details: put your own repo URL or email here.
WEATHER_FALLBACK = os.environ.get("WEATHER_FALLBACK", "1") == "1"
METNO_URL = os.environ.get("METNO_URL", "https://api.met.no/weatherapi/locationforecast/2.0/compact")
METNO_USER_AGENT = os.environ.get(
    "METNO_USER_AGENT",
    "weather-aware-truck-routing/1.0 (https://github.com/venakandlasudheer/weather-truck-routing)",
)

# Mapbox's driving profile models cars. Trucks are governed and slower, so scale ETAs.
TRUCK_DURATION_FACTOR = float(os.environ.get("TRUCK_DURATION_FACTOR", "1.10"))

# Differences in exposure smaller than this are treated as ties when ranking routes,
# so float noise / one-checkpoint granularity can't decide a recommendation.
RANK_TOLERANCE_MILES = float(os.environ.get("RANK_TOLERANCE_MILES", "1"))
