from flask import Blueprint, render_template, request
from ..extensions import cache

pages_bp = Blueprint("pages", __name__)


def _locale_key():
    """Separate cache entry per language and role."""
    from flask_login import current_user
    lang = request.cookies.get("lang", "en")
    if lang not in ("en", "ar"):
        lang = "en"
    role = current_user.role if current_user.is_authenticated else "anon"
    return f"view::{request.path}::{lang}::{role}"


@pages_bp.route("/")
@cache.cached(timeout=3600, key_prefix=_locale_key)
def index():
    return render_template("index.html")


@pages_bp.route("/services")
@cache.cached(timeout=3600, key_prefix=_locale_key)
def services():
    return render_template("pages/services.html")
