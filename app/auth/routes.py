from urllib.parse import urlparse, urljoin

import logging
import redis as redis_lib
import requests
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, session
from flask_login import login_user, logout_user, login_required, current_user
from flask_babel import gettext as _
from .forms import LoginForm, RegistrationForm, ChangePasswordForm, ElevateForm, SettingsPasswordForm
from ..services.auth_service import register_user, get_user_by_email, verify_password
from ..extensions import limiter, db, bcrypt

_MAX_LOGIN_ATTEMPTS = 5
_LOCKOUT_SECONDS = 15 * 60  # 15 minutes


def _r():
    return redis_lib.from_url(
        current_app.config.get("REDIS_URL", "redis://localhost:6379/0"),
        decode_responses=True,
    )


_auth_log = logging.getLogger(__name__)


def _is_locked(email: str) -> bool:
    try:
        return bool(_r().get(f"login_lock:{email.lower()}"))
    except redis_lib.RedisError:
        _auth_log.error("Redis unavailable — brute-force lock check skipped for %s", email)
        return False


def _record_failure(email: str):
    try:
        key = f"login_fail:{email.lower()}"
        r = _r()
        attempts = r.incr(key)
        if attempts == 1:
            r.expire(key, _LOCKOUT_SECONDS)
        if attempts >= _MAX_LOGIN_ATTEMPTS:
            r.setex(f"login_lock:{email.lower()}", _LOCKOUT_SECONDS, 1)
            r.delete(key)
    except redis_lib.RedisError:
        _auth_log.error("Redis unavailable — login failure not recorded for %s", email)


def _clear_failures(email: str):
    try:
        r = _r()
        r.delete(f"login_fail:{email.lower()}")
        r.delete(f"login_lock:{email.lower()}")
    except redis_lib.RedisError:
        _auth_log.error("Redis unavailable — failed to clear login failures for %s", email)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _verify_recaptcha(response_token: str) -> bool:
    """Verify a reCAPTCHA v2 token with Google. Returns True on success."""
    secret = current_app.config.get("RECAPTCHA_SECRET_KEY", "")
    if not secret:
        return True  # keys not configured — skip (dev/staging)
    try:
        resp = requests.post(
            "https://www.google.com/recaptcha/api/siteverify",
            data={"secret": secret, "response": response_token},
            timeout=5,
        )
        return resp.json().get("success", False)
    except Exception:
        _auth_log.error("reCAPTCHA verification request failed")
        return False  # fail open: don't block real users if Google is unreachable


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("pages.index"))

    form = RegistrationForm()
    recaptcha_site_key = current_app.config.get("RECAPTCHA_SITE_KEY", "")

    if form.validate_on_submit():
        if recaptcha_site_key and not _verify_recaptcha(request.form.get("g-recaptcha-response", "")):
            flash(_("Please complete the CAPTCHA."), "danger")
            return render_template("auth/register.html", form=form, recaptcha_site_key=recaptcha_site_key)
        doctor_id = None
        user = register_user(
            form.username.data,
            form.email.data,
            form.password.data,
            role=form.role.data,
            doctor_id=doctor_id,
        )
        if user.role == "doctor_pending":
            # Log the new doctor in so they can fill their profile immediately
            session.clear()
            login_user(user)
            from datetime import datetime, timezone as _tz
            session["login_at"] = datetime.now(_tz.utc).isoformat()
            return redirect(url_for("auth.complete_profile"))
        flash(_("Account created successfully. Please log in."), "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form, recaptcha_site_key=recaptcha_site_key)


def _dashboard_for(user):
    """Return the appropriate redirect URL based on user role."""
    if user.role == "admin_doctor":
        return url_for("admin.dashboard")
    if user.role == "doctor_active":
        return url_for("doctor.dashboard")
    if user.role == "patient":
        return url_for("patient.dashboard")
    return url_for("pages.index")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(_dashboard_for(current_user))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data
        if _is_locked(email):
            flash(_("Account temporarily locked due to too many failed attempts. Try again in 15 minutes."), "danger")
            return render_template("auth/login.html", form=form)
        user = get_user_by_email(email)
        if user and verify_password(user, form.password.data):
            if user.role == "doctor_pending":
                return redirect(url_for("auth.pending_approval"))
            if not user.is_active:
                flash(_("Your account has been suspended. Please contact your administrator."), "danger")
                return render_template("auth/login.html", form=form)
            _clear_failures(email)
            session.clear()
            login_user(user, remember=form.remember.data)
            from datetime import datetime, timezone as _tz
            session["login_at"] = datetime.now(_tz.utc).isoformat()
            if user.force_password_change:
                return redirect(url_for("auth.change_password"))
            next_page = request.args.get("next")
            if next_page:
                # Reject absolute URLs and off-origin redirects
                test = urlparse(urljoin(request.host_url, next_page))
                if test.netloc != urlparse(request.host_url).netloc:
                    next_page = None
            return redirect(next_page or _dashboard_for(user))
        _record_failure(email)
        flash(_("Invalid email or password."), "danger")
    return render_template("auth/login.html", form=form)


@auth_bp.route("/pending-approval")
def pending_approval():
    return render_template("auth/pending_approval.html")


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if not current_user.force_password_change:
        return redirect(_dashboard_for(current_user))
    form = ChangePasswordForm()
    if form.validate_on_submit():
        user = current_user._get_current_object()
        user.password_hash = bcrypt.generate_password_hash(
            form.new_password.data
        ).decode("utf-8")
        user.force_password_change = False
        user.password_version = (user.password_version or 0) + 1
        db.session.commit()
        # Rotate session to invalidate the old cookie and all remember-me tokens
        logout_user()
        session.clear()
        login_user(user)
        from datetime import datetime, timezone as _tz
        session["login_at"] = datetime.now(_tz.utc).isoformat()
        flash(_("Password updated successfully. Welcome!"), "success")
        return redirect(_dashboard_for(user))
    return render_template("auth/change_password.html", form=form)


@auth_bp.route("/settings/password", methods=["GET", "POST"])
@login_required
def settings_password():
    """Self-service password change: requires current password, available to all roles."""
    # Block users who are in forced-change mode — they must use the dedicated flow
    if current_user.force_password_change:
        return redirect(url_for("auth.change_password"))
    form = SettingsPasswordForm()
    if form.validate_on_submit():
        if not verify_password(current_user, form.current_password.data):
            form.current_password.errors.append(_("Current password is incorrect."))
            return render_template("auth/settings_password.html", form=form)
        user = current_user._get_current_object()
        user.password_hash = bcrypt.generate_password_hash(
            form.new_password.data
        ).decode("utf-8")
        user.password_version = (user.password_version or 0) + 1
        db.session.commit()
        # Rotate session so the old cookie and all remember-me tokens are invalid
        logout_user()
        session.clear()
        login_user(user)
        from datetime import datetime, timezone as _tz
        session["login_at"] = datetime.now(_tz.utc).isoformat()
        _auth_log.warning(
            "SELF_PASSWORD_CHANGE user_id=%s ip=%s", user.id, request.remote_addr
        )
        flash(_("Password updated successfully."), "success")
        return redirect(_dashboard_for(user))
    return render_template("auth/settings_password.html", form=form)


@auth_bp.route("/elevate", methods=["GET", "POST"])
@login_required
def elevate():
    """Sudo re-authentication: confirm current password to gain a 15-minute elevated window."""
    from datetime import datetime, timezone, timedelta
    form = ElevateForm()
    if form.validate_on_submit():
        if verify_password(current_user, form.password.data):
            session["sudo_until"] = (
                datetime.now(timezone.utc) + timedelta(minutes=15)
            ).isoformat()
            _auth_log.warning(
                "SUDO_ELEVATE user_id=%s ip=%s", current_user.id, request.remote_addr
            )
            next_url = session.pop("sudo_next", None) or _dashboard_for(current_user)
            action   = session.pop("sudo_action", "")
            _action_hints = {
                "reset_password": _("Identity confirmed. Now click 'Reset Password' again on the user — a temporary password will be generated for you to share."),
                "toggle_role":    _("Identity confirmed. Click the role action again to apply the change."),
                "toggle_status":  _("Identity confirmed. Click Suspend or Activate again to apply the change."),
            }
            flash(_action_hints.get(action, _("Identity confirmed. You have 15 minutes of elevated access — click the action again to proceed.")), "success")
            return redirect(next_url)
        _auth_log.warning(
            "SUDO_ELEVATE_FAIL user_id=%s ip=%s", current_user.id, request.remote_addr
        )
        flash(_("Incorrect password."), "danger")
    return render_template("auth/elevate.html", form=form)


@auth_bp.route("/complete-profile", methods=["GET", "POST"])
@login_required
def complete_profile():
    """Post-registration profile form for pending doctors. Can be skipped."""
    if current_user.role != "doctor_pending":
        return redirect(_dashboard_for(current_user))

    from ..forms.doctor_profile_form import DoctorProfileForm
    from ..services.doctor_service import save_doctor_profile

    form = DoctorProfileForm()
    if form.validate_on_submit():
        # Handle profile picture upload — validate magic bytes before saving
        picture_filename = None
        if form.profile_picture.data and form.profile_picture.data.filename:
            import os, uuid
            from flask import current_app
            from werkzeug.utils import secure_filename as _sf
            _PIC_SIGS = {
                ".jpg":  [b"\xff\xd8\xff"],
                ".jpeg": [b"\xff\xd8\xff"],
                ".png":  [b"\x89PNG"],
            }
            ext = os.path.splitext(_sf(form.profile_picture.data.filename))[1].lower()
            sigs = _PIC_SIGS.get(ext)
            header = form.profile_picture.data.read(8)
            form.profile_picture.data.seek(0)
            if sigs and any(header.startswith(sig) for sig in sigs):
                picture_filename = f"{uuid.uuid4().hex}{ext}"
                dest = os.path.join(current_app.root_path, "..", "uploads", "doctor_profiles")
                os.makedirs(dest, exist_ok=True)
                form.profile_picture.data.save(os.path.join(dest, picture_filename))
            else:
                flash(_("Profile picture must be a JPG or PNG image."), "warning")

        save_doctor_profile(current_user.id, {
            "full_name":            form.full_name.data,
            "medical_title":        form.medical_title.data,
            "specialty":            form.specialty.data,
            "gender":               form.gender.data,
            "languages":            form.languages.data,
            "years_of_experience":  form.years_of_experience.data,
            "hospital_name":        form.hospital_name.data,
            "license_number":       form.license_number.data,
            "degree":               form.degree.data,
            "university":           form.university.data,
            "graduation_year":      form.graduation_year.data,
            "additional_training":  form.additional_training.data,
            "available_days":       form.available_days.data,
            "time_slots":           form.time_slots.data,
            "appointment_duration": form.appointment_duration.data,
            "consultation_fees":    form.consultation_fees.data,
            "max_patients":         form.max_patients.data if form.max_patients.data else 50,
            "phone":                form.phone.data,
            "contact_email":        form.contact_email.data,
        }, picture_filename)

        flash(_("Profile saved. Your registration request has been sent to the admin for review."), "success")
        return redirect(url_for("auth.pending_approval"))

    return render_template("auth/complete_profile.html", form=form)


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("pages.index"))
