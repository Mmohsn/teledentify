import os
from dotenv import load_dotenv

load_dotenv()

_secret = os.environ.get("SECRET_KEY")
if not _secret:
    raise RuntimeError(
        "SECRET_KEY environment variable is not set. "
        "Generate one with: python -c \"import secrets; print(secrets.token_hex(64))\""
    )
if len(_secret) < 32:
    raise RuntimeError("SECRET_KEY is too short — minimum 32 characters.")


_DB_URL = os.environ.get("DATABASE_URL", "sqlite:///dental_ai.db")

# pool_size / max_overflow / pool_recycle are only valid for server-backed databases
# (PostgreSQL, MySQL).  SQLite uses a StaticPool and raises errors with those options.
_is_sqlite = _DB_URL.startswith("sqlite")

_ENGINE_OPTIONS: dict = {"pool_pre_ping": True}
if not _is_sqlite:
    _ENGINE_OPTIONS.update({
        "pool_size": 10,
        "max_overflow": 20,
        "pool_timeout": 30,
        "pool_recycle": 1800,
    })


class Config:
    SECRET_KEY = _secret
    SQLALCHEMY_DATABASE_URI = _DB_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _ENGINE_OPTIONS

    PREFERRED_URL_SCHEME = "https"

    # Reject request bodies larger than 10 MB (protects against DoS via large uploads)
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB

    # Session & remember-me cookie security
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = True
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    BABEL_DEFAULT_LOCALE = "en"
    BABEL_TRANSLATION_DIRECTORIES = "translations"
    JSON_AS_ASCII = False

    RECAPTCHA_SITE_KEY = os.environ.get("RECAPTCHA_SITE_KEY", "")
    RECAPTCHA_SECRET_KEY = os.environ.get("RECAPTCHA_SECRET_KEY", "")

    ROBOFLOW_API_KEY = os.environ.get("ROBOFLOW_API_KEY", "")

    SENTRY_DSN = os.environ.get("SENTRY_DSN", "")

    # ── Cache & Rate-limiter (set below via _redis_available probe) ──────────
    CACHE_DEFAULT_TIMEOUT    = 300   # 5 minutes
    RATELIMIT_SWALLOW_ERRORS = True  # fail open if storage is unavailable

    # Sessions expire after 30 minutes of inactivity
    from datetime import timedelta
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=30)

    # Remember-me cookie expires after 14 days (Flask-Login default is 365 days)
    REMEMBER_COOKIE_DURATION = timedelta(days=14)


# ── Redis probe (runs once at import time) ───────────────────────────────────
def _probe_redis(url: str) -> bool:
    try:
        import redis as _r
        _r.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping()
        return True
    except Exception:
        return False


_REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

if _probe_redis(_REDIS_URL):
    Config.CACHE_TYPE            = "app.utils.safe_cache.SafeRedisCache"
    Config.CACHE_REDIS_URL       = _REDIS_URL
    Config.CACHE_OPTIONS         = {"socket_connect_timeout": 1, "socket_timeout": 1}
    Config.RATELIMIT_STORAGE_URI = _REDIS_URL
else:
    import logging as _log
    _log.getLogger(__name__).warning(
        "Redis not reachable at %s — using SimpleCache (in-memory). "
        "Cache and brute-force counters will reset on restart.", _REDIS_URL
    )
    Config.CACHE_TYPE            = "SimpleCache"
    Config.RATELIMIT_STORAGE_URI = "memory://"
