import logging
import os
from logging.handlers import RotatingFileHandler

from flask import Flask, request, make_response, redirect, url_for, render_template, flash, session
from werkzeug.middleware.proxy_fix import ProxyFix
from .config import Config
from .extensions import db, bcrypt, login_manager, migrate, babel, csrf, limiter, cache
from .utils.model_loader import ModelRegistry


def _configure_logging(app):
    """Set up rotating file + console logging."""
    log_level = logging.DEBUG

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Rotating file: 5 MB per file, keep last 5 files
    # Use /tmp in production containers where the working directory may be read-only
    log_path = os.environ.get("LOG_PATH", "app.log")
    file_handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)

    app.logger.setLevel(log_level)
    app.logger.addHandler(file_handler)
    app.logger.addHandler(console_handler)

    # Audit logger — always WARNING+, writes to same rotating file
    audit_logger = logging.getLogger("audit")
    audit_logger.setLevel(logging.WARNING)
    audit_logger.addHandler(file_handler)
    audit_logger.addHandler(console_handler)
    audit_logger.propagate = False

    # Silence noisy libraries
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def _configure_sentry(dsn: str):
    """Initialize Sentry only when a real DSN is provided."""
    if not dsn:
        return
    import sentry_sdk
    from sentry_sdk.integrations.flask import FlaskIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

    sentry_sdk.init(
        dsn=dsn,
        integrations=[FlaskIntegration(), SqlalchemyIntegration()],
        traces_sample_rate=0.2,   # capture 20 % of requests for performance tracing
        send_default_pii=False,   # never send passwords / session cookies to Sentry
    )


def create_app():
    app = Flask(
        __name__,
        static_folder="static",
        template_folder="templates"
    )

    app.config.from_object(Config)

    _configure_logging(app)
    _configure_sentry(app.config["SENTRY_DSN"])

    # Trust one proxy (nginx) so rate limiter sees real client IP
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # Initialize extensions
    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    babel.init_app(app, locale_selector=_get_locale)
    csrf.init_app(app)
    limiter.init_app(app)
    cache.init_app(app)

    # Inject locale helper into all templates
    @app.context_processor
    def inject_get_locale():
        return dict(get_locale=_get_locale)

    # Inject pending patient-request count for doctor navbar bell (join requests)
    # Cached per-doctor with a 30-second TTL to avoid a live COUNT query on every page render.
    @app.context_processor
    def inject_pending_requests_count():
        from flask_login import current_user
        if (current_user.is_authenticated
                and current_user.role in ("doctor_active", "admin_doctor")):
            from .models.patient_doctor_request import PatientDoctorRequest
            from .extensions import cache
            cache_key = f"pending_count:{current_user.id}"
            count = cache.get(cache_key)
            if count is None:
                count = PatientDoctorRequest.query.filter_by(
                    doctor_id=current_user.id, status="pending"
                ).count()
                cache.set(cache_key, count, timeout=30)
            return dict(pending_requests_count=count)
        return dict(pending_requests_count=0)

    # Inject unread appointment-booking count for the Appointments tab badge.
    # Cached per-doctor with a 30-second TTL.
    @app.context_processor
    def inject_pending_appt_count():
        from flask_login import current_user
        if (current_user.is_authenticated
                and current_user.role in ("doctor_active", "admin_doctor")):
            from .models.appointment import Appointment
            from .extensions import cache
            cache_key = f"pending_appt_count:{current_user.id}"
            count = cache.get(cache_key)
            if count is None:
                count = Appointment.query.filter_by(
                    doctor_id=current_user.id,
                    status="pending",
                    doctor_notified=False,
                ).count()
                cache.set(cache_key, count, timeout=30)
            return dict(pending_appt_count=count)
        return dict(pending_appt_count=0)

    # Navbar notification bell items — fetched fresh per request (small, indexed queries).
    # Covers ALL unread events for both doctors and patients.
    @app.context_processor
    def inject_nav_notif_items():
        from flask_login import current_user
        if not current_user.is_authenticated:
            return dict(nav_notif_items=[], nav_notif_total=0)

        from flask_babel import gettext as _t
        from flask import url_for as _url

        items = []

        if current_user.role in ("doctor_active", "admin_doctor"):
            from .models.patient_doctor_request import PatientDoctorRequest
            from .models.appointment import Appointment
            from .models.user import User as _User

            # Pending patient join requests
            for req, pat_uname in (
                db.session.query(PatientDoctorRequest, _User.username)
                .join(_User, PatientDoctorRequest.patient_id == _User.id)
                .filter(
                    PatientDoctorRequest.doctor_id == current_user.id,
                    PatientDoctorRequest.status == "pending",
                )
                .order_by(PatientDoctorRequest.requested_at.desc())
                .limit(5).all()
            ):
                items.append({
                    "icon": "👤",
                    "title": pat_uname,
                    "sub": _t("wants to join your practice"),
                    "link": _url("doctor.patient_requests"),
                    "kind": "join",
                })

            # Unread new appointment booking requests
            for appt, pat_uname in (
                db.session.query(Appointment, _User.username)
                .join(_User, Appointment.patient_id == _User.id)
                .filter(
                    Appointment.doctor_id == current_user.id,
                    Appointment.status == "pending",
                    Appointment.doctor_notified == False,  # noqa: E712
                )
                .order_by(Appointment.created_at.desc())
                .limit(5).all()
            ):
                items.append({
                    "icon": "📅",
                    "title": pat_uname,
                    "sub": f"{appt.slot_date.strftime('%d %b %Y')} · {appt.slot_time}",
                    "link": _url("doctor.appointments"),
                    "kind": "appointment",
                })

        elif current_user.role == "patient":
            from .models.patient_doctor_request import PatientDoctorRequest
            from .models.appointment import Appointment
            from .models.user import User as _User

            # Unread join-request status updates (approved / rejected)
            for req, doc_uname in (
                db.session.query(PatientDoctorRequest, _User.username)
                .join(_User, PatientDoctorRequest.doctor_id == _User.id)
                .filter(
                    PatientDoctorRequest.patient_id == current_user.id,
                    PatientDoctorRequest.patient_notified == False,  # noqa: E712
                    PatientDoctorRequest.status.in_(["approved", "rejected"]),
                )
                .order_by(PatientDoctorRequest.requested_at.desc())
                .limit(5).all()
            ):
                if req.status == "approved":
                    items.append({
                        "icon": "🎉",
                        "title": f"Dr. {doc_uname}",
                        "sub": _t("approved your join request"),
                        "link": _url("patient.dashboard"),
                        "kind": "join_approved",
                    })
                else:
                    items.append({
                        "icon": "ℹ️",
                        "title": f"Dr. {doc_uname}",
                        "sub": _t("could not accept your request"),
                        "link": _url("patient.doctors_list"),
                        "kind": "join_rejected",
                    })

            # Unread appointment status changes
            for appt in (
                Appointment.query
                .filter(
                    Appointment.patient_id == current_user.id,
                    Appointment.patient_notified == False,  # noqa: E712
                    Appointment.status.in_(["confirmed", "cancelled", "visited", "not_visited"]),
                )
                .order_by(Appointment.slot_date.desc())
                .limit(5).all()
            ):
                date_str = appt.slot_date.strftime('%d %b %Y')
                time_str = appt.slot_time
                if appt.status == "confirmed":
                    items.append({
                        "icon": "✅",
                        "title": _t("Appointment Confirmed"),
                        "sub": f"{date_str} · {time_str}",
                        "link": _url("patient.book_appointment_page"),
                        "kind": "appt_confirmed",
                    })
                elif appt.status == "cancelled":
                    items.append({
                        "icon": "❌",
                        "title": _t("Appointment Declined"),
                        "sub": f"{date_str} · {time_str}",
                        "link": _url("patient.book_appointment_page"),
                        "kind": "appt_cancelled",
                    })
                elif appt.status == "visited":
                    items.append({
                        "icon": "⭐",
                        "title": _t("Appointment Visited"),
                        "sub": f"{date_str} · {_t('Rate your doctor')}",
                        "link": _url("patient.doctor_public_profile",
                                     doctor_id=appt.doctor_id),
                        "kind": "appt_visited",
                    })
                elif appt.status == "not_visited":
                    items.append({
                        "icon": "⚪",
                        "title": _t("Appointment Not Attended"),
                        "sub": date_str,
                        "link": _url("patient.dashboard"),
                        "kind": "appt_not_visited",
                    })

        return dict(nav_notif_items=items, nav_notif_total=len(items))

    # Health check — used by Docker, load balancers, and uptime monitors
    @app.route("/health")
    def health():
        try:
            db.session.execute(db.text("SELECT 1"))
            return {"status": "ok"}, 200
        except Exception:
            return {"status": "error"}, 503

    # Language switcher route
    @app.route("/set-language/<lang>")
    def set_language(lang):
        if lang not in ["en", "ar"]:
            lang = "en"
        response = make_response(redirect(request.referrer or url_for("pages.index")))
        response.set_cookie("lang", lang, max_age=60 * 60 * 24 * 365,
                            secure=True, httponly=True, samesite="Lax")
        return response

    # Import models so Flask-Migrate can detect them
    from .models import User, Prediction, PatientProfile, MedicalHistory, OralHabits, DentalHistory, MedicalRecord  # noqa: F401

    # Register blueprints
    from .routes.pages import pages_bp
    from .routes.ai_routes import ai_bp
    from .auth.routes import auth_bp
    from .routes.admin_routes import admin_bp
    from .routes.doctor_routes import doctor_bp
    from .routes.patient_routes import patient_bp
    from .routes.medical_routes import medical_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(doctor_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(medical_bp)

    # Load ML models once at startup
    ModelRegistry.load_models()
    from .services.prediction_service import _get_caries_models, _get_teeth_detector, _get_clip_filter
    _get_caries_models()    # pre-load YOLO caries models so first request is fast
    _get_teeth_detector()   # pre-load crown/missing ONNX model; surfaces any issues immediately
    _get_clip_filter()      # pre-load CLIP caries filter; logs warning if not yet configured

    # Force password-change wall — intercept every request for flagged accounts
    _CHANGE_PWD_EXEMPT = {"auth.change_password", "auth.elevate", "auth.logout", "static", "set_language"}
    _SESSION_MAX_AGE_HOURS = 12

    @app.before_request
    def enforce_session_limits():
        from datetime import datetime, timezone, timedelta
        from flask_login import current_user, logout_user
        from flask_babel import gettext as _
        if not current_user.is_authenticated:
            return

        # --- Absolute session timeout (12 h regardless of activity) ---
        login_at = session.get("login_at")
        if login_at:
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(login_at)
                if age > timedelta(hours=_SESSION_MAX_AGE_HOURS):
                    logout_user()
                    session.clear()
                    flash(_("Your session has expired. Please log in again."), "warning")
                    return redirect(url_for("auth.login"))
            except (ValueError, TypeError):
                pass

        # --- Force password-change wall ---
        if (
            getattr(current_user, "force_password_change", False)
            and request.endpoint not in _CHANGE_PWD_EXEMPT
        ):
            flash(_("Please set a new password before continuing."), "warning")
            return redirect(url_for("auth.change_password"))

    # Security headers on every response
    @app.after_request
    def set_security_headers(response):
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        # CSP: allow Google (reCAPTCHA + Fonts), self for everything else
        # 'unsafe-inline' is required by reCAPTCHA v2 which injects inline scripts.
        # Post-launch: migrate to reCAPTCHA v3 or per-request nonces to remove it.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://www.google.com https://www.gstatic.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
            "img-src 'self' data: blob:; "
            "frame-src https://www.google.com; "
            "connect-src 'self';"
        )
        return response

    # Error handlers — prevent stack traces leaking to users
    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(e):
        return render_template("errors/500.html"), 500

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    return app


def _get_locale():
    lang = request.cookies.get("lang")
    if lang in ["en", "ar"]:
        return lang
    return request.accept_languages.best_match(["en", "ar"])
