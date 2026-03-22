from datetime import datetime, timezone
from functools import wraps
from flask import redirect, url_for, flash, abort, session, request
from flask_login import current_user
from flask_babel import lazy_gettext as _l


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash(_l("Please log in to access this page."), "warning")
            return redirect(url_for("auth.login"))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash(_l("Please log in to access this page."), "warning")
            return redirect(url_for("auth.login"))
        if current_user.role != "admin_doctor":
            abort(403)
        if not current_user.is_active:
            abort(403)
        return f(*args, **kwargs)
    return decorated


def doctor_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash(_l("Please log in to access this page."), "warning")
            return redirect(url_for("auth.login"))
        if current_user.role not in ("doctor_active", "admin_doctor"):
            abort(403)
        if not current_user.is_active:
            abort(403)
        return f(*args, **kwargs)
    return decorated


def patient_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash(_l("Please log in to access this page."), "warning")
            return redirect(url_for("auth.login"))
        if current_user.role != "patient":
            abort(403)
        if not current_user.is_active:
            abort(403)
        return f(*args, **kwargs)
    return decorated


def sudo_required(f):
    """Require a fresh password re-confirmation within the last 15 minutes.
    If the session's sudo window has expired (or was never set), the user is
    sent to /auth/elevate first; after confirming their password they are
    automatically redirected back to the original URL.
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        sudo_until = session.get("sudo_until")
        elevated = False
        if sudo_until:
            try:
                expiry = datetime.fromisoformat(sudo_until)
                elevated = expiry > datetime.now(timezone.utc)
            except (ValueError, TypeError):
                pass
        if not elevated:
            # For POST routes, redirect back to the page the admin came from
            # (the referrer/list page), not the POST endpoint itself — a GET
            # to a POST-only URL would return 405.
            session["sudo_next"] = request.referrer or url_for("admin.dashboard")
            session["sudo_action"] = f.__name__
            flash(_l("Please confirm your password to continue."), "warning")
            return redirect(url_for("auth.elevate"))
        return f(*args, **kwargs)
    return decorated
