"""
SafeRedisCache
--------------
Subclasses Flask-Caching's RedisCache (which itself wraps cachelib's
RedisCache).  Every cache operation is wrapped in a try/except so that
a Redis outage silently degrades to cache-miss / no-op behaviour instead
of propagating a ConnectionError and returning a 500 to the user.

Flask-Caching discovers this class via the dotted CACHE_TYPE path and
calls its inherited `factory` classmethod — so connection setup (URL,
password, key-prefix, etc.) is handled identically to the built-in backend.
"""
import logging

import redis
from flask_caching.backends.rediscache import RedisCache as FlaskRedisCache

_log = logging.getLogger(__name__)

_SAFE_DEFAULTS = {
    "get": None,
    "get_many": lambda keys: [None] * len(keys),
    "get_dict": lambda keys: {k: None for k in keys},
}


def _safe(method_name, fallback=False):
    """Decorator factory: catch RedisError and return a safe fallback."""
    def decorator(fn):
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except redis.RedisError as exc:
                _log.warning("Cache %s failed (Redis unavailable): %s", method_name, exc)
                fb = _SAFE_DEFAULTS.get(method_name, fallback)
                return fb(args) if callable(fb) else fb
        wrapper.__name__ = fn.__name__
        return wrapper
    return decorator


class SafeRedisCache(FlaskRedisCache):
    """Redis cache that degrades silently when Redis is unavailable."""

    @_safe("get", fallback=None)
    def get(self, key):
        return super().get(key)

    @_safe("set", fallback=False)
    def set(self, key, value, timeout=None):
        return super().set(key, value, timeout=timeout)

    @_safe("add", fallback=False)
    def add(self, key, value, timeout=None):
        return super().add(key, value, timeout=timeout)

    @_safe("delete", fallback=False)
    def delete(self, key):
        return super().delete(key)

    @_safe("delete_many", fallback=False)
    def delete_many(self, *keys):
        return super().delete_many(*keys)

    @_safe("has", fallback=False)
    def has(self, key):
        return super().has(key)

    @_safe("clear", fallback=False)
    def clear(self):
        return super().clear()

    @_safe("get_many")
    def get_many(self, *keys):
        return super().get_many(*keys)

    @_safe("get_dict")
    def get_dict(self, *keys):
        return super().get_dict(*keys)

    @_safe("set_many", fallback=False)
    def set_many(self, mapping, timeout=None):
        return super().set_many(mapping, timeout=timeout)

    @_safe("inc", fallback=None)
    def inc(self, key, delta=1):
        return super().inc(key, delta=delta)

    @_safe("dec", fallback=None)
    def dec(self, key, delta=1):
        return super().dec(key, delta=delta)
