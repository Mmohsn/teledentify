import csv
import io
import logging
import secrets
import string
from datetime import datetime, timedelta, timezone

from flask_bcrypt import generate_password_hash
from sqlalchemy import or_

from ..models.user import User
from ..models.prediction import Prediction
from ..extensions import db, cache

audit_log = logging.getLogger("audit")


def _csv_safe(value):
    """Prefix formula-triggering characters to prevent CSV injection in spreadsheets."""
    s = str(value) if value is not None else ""
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def get_pending_doctors():
    return User.query.filter_by(role="doctor_pending").order_by(User.created_at.desc()).all()


@cache.memoize(timeout=120)
def get_pending_count():
    return User.query.filter_by(role="doctor_pending").count()


@cache.memoize(timeout=300)
def get_all_doctors():
    return (
        User.query
        .filter(User.role.in_(["doctor_active", "admin_doctor"]))
        .order_by(User.username)
        .all()
    )


def get_all_doctors_page(page, per_page=25, search=None, role_filter=None, sort="name"):
    if search:
        audit_log.warning("ADMIN_SEARCH_DOCTORS query_len=%d role_filter=%r sort=%r", len(search), role_filter, sort)

    valid_roles = {"doctor_active", "admin_doctor"}
    roles = [role_filter] if role_filter in valid_roles else list(valid_roles)

    query = User.query.filter(User.role.in_(roles))

    if search:
        term = f"%{search}%"
        query = query.filter(or_(User.username.ilike(term), User.email.ilike(term)))

    order = User.created_at.desc() if sort == "joined" else User.username.asc()
    return query.order_by(order).paginate(page=page, per_page=per_page, error_out=False)


@cache.memoize(timeout=300)
def get_all_patients():
    return (
        User.query
        .filter_by(role="patient")
        .order_by(User.created_at.desc())
        .all()
    )


def get_all_patients_page(page, per_page=25, search=None, date_filter=None, sort="desc", doctor_id=None, unassigned=False):
    if search:
        audit_log.warning("ADMIN_SEARCH_PATIENTS query_len=%d date_filter=%r sort=%r doctor_id=%r unassigned=%r",
                          len(search), date_filter, sort, doctor_id, unassigned)

    query = User.query.filter(User.role == "patient")

    if doctor_id:
        query = query.filter(User.doctor_id == doctor_id)

    if unassigned:
        query = query.filter(User.doctor_id == None)  # noqa: E711

    if search:
        term = f"%{search}%"
        query = query.filter(or_(User.username.ilike(term), User.email.ilike(term)))

    if date_filter == "7d":
        query = query.filter(User.created_at >= datetime.utcnow() - timedelta(days=7))
    elif date_filter == "30d":
        query = query.filter(User.created_at >= datetime.utcnow() - timedelta(days=30))

    order = User.created_at.asc() if sort == "asc" else User.created_at.desc()
    return query.order_by(order).paginate(page=page, per_page=per_page, error_out=False)


@cache.memoize(timeout=300)
def get_stats():
    from ..models.appointment import Appointment
    from ..models.patient_profile import PatientProfile
    from ..models.medical_history import MedicalHistory
    from ..models.dental_history import DentalHistory
    from ..models.oral_habits import OralHabits
    from ..models.doctor_profile import DoctorRating
    from sqlalchemy import func

    # ── Query 1: user role counts (replaces 3 separate COUNT queries) ──────────
    role_rows = (
        db.session.query(User.role, func.count(User.id))
        .filter(User.role.in_(["patient", "doctor_active", "doctor_pending"]))
        .group_by(User.role)
        .all()
    )
    role_counts = {role: cnt for role, cnt in role_rows}

    # ── Query 2: prediction counts by service type (replaces 4 queries) ────────
    pred_rows = (
        db.session.query(Prediction.service_type, func.count(Prediction.id))
        .group_by(Prediction.service_type)
        .all()
    )
    pred_counts = {stype: cnt for stype, cnt in pred_rows}

    # ── Query 3: appointment counts by status (replaces 4 queries) ─────────────
    appt_rows = (
        db.session.query(Appointment.status, func.count(Appointment.id))
        .group_by(Appointment.status)
        .all()
    )
    appt_counts = {status: cnt for status, cnt in appt_rows}

    # ── Query 4: profile completion — 4 subqueries in a single round-trip ──────
    profile_row = db.session.query(
        db.session.query(func.count(PatientProfile.id)).scalar_subquery(),
        db.session.query(func.count(MedicalHistory.id)).scalar_subquery(),
        db.session.query(func.count(DentalHistory.id)).scalar_subquery(),
        db.session.query(func.count(OralHabits.id)).scalar_subquery(),
    ).first()
    has_profile, has_medical, has_dental, has_oral = (profile_row or (0, 0, 0, 0))

    # ── Query 5: doctor ratings — count, avg, and distinct doctors at once ──────
    rating_row = db.session.query(
        func.count(DoctorRating.id),
        func.avg(DoctorRating.rating),
        func.count(func.distinct(DoctorRating.doctor_id)),
    ).first()
    total_ratings = rating_row[0] or 0
    avg_rating    = round(float(rating_row[1]), 2) if rating_row[1] else 0.0
    doctors_rated = rating_row[2] or 0

    total_patients = role_counts.get("patient", 0)
    appt_total     = sum(appt_counts.values())

    return {
        "total_patients":            total_patients,
        "total_doctors_active":      role_counts.get("doctor_active", 0),
        "total_doctors_pending":     role_counts.get("doctor_pending", 0),
        "total_predictions":         sum(pred_counts.values()),
        "anxiety_predictions":       pred_counts.get("anxiety", 0),
        "behavior_predictions":      pred_counts.get("behavior", 0),
        "caries_predictions":        pred_counts.get("caries", 0),
        # Appointments
        "appt_total":                appt_total,
        "appt_booked":               appt_counts.get("booked", 0),
        "appt_completed":            appt_counts.get("completed", 0),
        "appt_cancelled":            appt_counts.get("cancelled", 0),
        # Profile completion
        "patients_with_profile":     has_profile,
        "patients_with_medical":     has_medical,
        "patients_with_dental":      has_dental,
        "patients_with_oral":        has_oral,
        "total_patients_for_pct":    total_patients if total_patients > 0 else 1,
        # Doctor ratings
        "total_ratings":             total_ratings,
        "avg_rating":                avg_rating,
        "doctors_rated":             doctors_rated,
    }


def _invalidate_admin_caches():
    cache.delete_memoized(get_stats)
    cache.delete_memoized(get_pending_count)
    cache.delete_memoized(get_all_doctors)


def approve_doctor(user_id, admin_id):
    user = User.query.get(user_id)
    if user and user.role == "doctor_pending":
        user.role = "doctor_active"
        user.approved_by = admin_id
        user.approved_at = datetime.now(timezone.utc)
        db.session.commit()
        _invalidate_admin_caches()
    return user


def reject_doctor(user_id):
    user = User.query.get(user_id)
    if user and user.role == "doctor_pending":
        from ..models.doctor_profile import DoctorProfile, DoctorRating
        DoctorRating.query.filter_by(doctor_id=user_id).delete()
        DoctorProfile.query.filter_by(doctor_id=user_id).delete()
        db.session.delete(user)
        db.session.commit()
        _invalidate_admin_caches()
    return user


def toggle_doctor_role(user_id):
    """Swap role between doctor_active ↔ admin_doctor.
    Returns the updated user, or None if user not found / wrong role."""
    user = User.query.get(user_id)
    if not user or user.role not in ("doctor_active", "admin_doctor"):
        return None
    user.role = "admin_doctor" if user.role == "doctor_active" else "doctor_active"
    db.session.commit()
    _invalidate_admin_caches()
    return user


def toggle_user_status(user_id):
    """Flip is_active on any user. Returns the updated user or None.

    When suspending a doctor, all their future booked appointments are
    cancelled so patients are not left waiting on an unavailable doctor.
    """
    import datetime as _dt
    from ..models.appointment import Appointment

    user = User.query.get(user_id)
    if not user:
        return None

    user.is_active = not user.is_active

    if not user.is_active:
        today = _dt.date.today()
        if user.role in ("doctor_active", "admin_doctor"):
            Appointment.query.filter_by(doctor_id=user_id, status="booked") \
                .filter(Appointment.slot_date >= today) \
                .update({"status": "cancelled"}, synchronize_session=False)
        elif user.role == "patient":
            Appointment.query.filter_by(patient_id=user_id, status="booked") \
                .filter(Appointment.slot_date >= today) \
                .update({"status": "cancelled"}, synchronize_session=False)

    db.session.commit()
    return user


def delete_user_account(user_id):
    """Hard-delete a user and all associated data.
    For doctors: cancels/deletes appointments, unassigns patients, removes records.
    For patients: deletes appointments, predictions, records, and all profile tables.
    Returns the deleted username on success, or None if user not found."""
    from ..models.patient_profile import PatientProfile
    from ..models.medical_history import MedicalHistory
    from ..models.oral_habits import OralHabits
    from ..models.dental_history import DentalHistory
    from ..models.medical_record import MedicalRecord
    from ..models.appointment import Appointment

    user = User.query.get(user_id)
    if not user:
        return None

    username = user.username

    if user.role in ("doctor_active", "admin_doctor"):
        # Remove all appointments involving this doctor (both FKs reference users.id)
        Appointment.query.filter_by(doctor_id=user_id).delete(synchronize_session=False)
        # Unassign all patients so the self-referential FK doesn't block the delete
        User.query.filter_by(doctor_id=user_id).update(
            {"doctor_id": None}, synchronize_session=False
        )
        # Remove medical records this doctor authored
        MedicalRecord.query.filter_by(doctor_id=user_id).delete(synchronize_session=False)
        # Remove any records that directly reference this user row (edge cases)
        Prediction.query.filter_by(user_id=user_id).delete(synchronize_session=False)
        PatientProfile.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        MedicalHistory.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        OralHabits.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        DentalHistory.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
    else:
        # Patient: remove all owned data before deleting the user row
        Appointment.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        Prediction.query.filter_by(user_id=user_id).delete(synchronize_session=False)
        MedicalRecord.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        PatientProfile.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        MedicalHistory.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        OralHabits.query.filter_by(patient_id=user_id).delete(synchronize_session=False)
        DentalHistory.query.filter_by(patient_id=user_id).delete(synchronize_session=False)

    db.session.delete(user)
    db.session.commit()
    _invalidate_admin_caches()
    return username


def reset_user_password(user_id):
    """Generate a secure temporary password, hash it, and flag the user for forced change.
    Returns (user, temp_password) on success, or (None, None) if user not found."""
    user = User.query.get(user_id)
    if not user:
        return None, None
    alphabet = string.ascii_letters + string.digits + "!@#$"
    temp_password = "".join(secrets.choice(alphabet) for _ in range(12))
    user.password_hash = generate_password_hash(temp_password).decode("utf-8")
    user.force_password_change = True
    db.session.commit()
    return user, temp_password


def reassign_doctor(patient_id, new_doctor_id):
    """Reassign a patient to a different doctor (or unassign if new_doctor_id is None).
    Returns (patient, new_doctor) on success, (None, None) if patient not found."""
    patient = User.query.filter_by(id=patient_id, role="patient").first()
    if not patient:
        return None, None
    if new_doctor_id:
        new_doctor = User.query.filter(
            User.id == new_doctor_id,
            User.role.in_(["doctor_active", "admin_doctor"]),
            User.is_active == True,  # noqa: E712
        ).first()
        if not new_doctor:
            return patient, None
        patient.doctor_id = new_doctor_id
    else:
        patient.doctor_id = None
        new_doctor = None
    db.session.commit()
    _invalidate_admin_caches()
    return patient, new_doctor


def _csv_row(*fields):
    """Serialize one CSV row to UTF-8 bytes (no BOM — BOM is yielded once at start)."""
    buf = io.StringIO()
    csv.writer(buf).writerow(fields)
    return buf.getvalue().encode("utf-8")


def export_users_csv():
    """Generator: yields UTF-8 BOM + header, then one encoded CSV line per user."""
    yield b"\xef\xbb\xbf"
    yield _csv_row("id", "username", "email", "role", "is_active",
                   "created_at", "approved_by", "approved_at")
    for u in User.query.order_by(User.created_at.desc()).yield_per(500):
        yield _csv_row(
            u.id, _csv_safe(u.username), _csv_safe(u.email), u.role, u.is_active,
            u.created_at, u.approved_by, u.approved_at,
        )


def export_predictions_csv():
    """Generator: streams predictions with a JOIN on users to avoid N+1."""
    from sqlalchemy.orm import aliased
    PatientUser = aliased(User, name="pu")
    yield b"\xef\xbb\xbf"
    yield _csv_row("id", "user_id", "username", "service_type",
                   "result_label", "created_at", "has_image")
    q = (
        db.session.query(Prediction, PatientUser.username)
        .outerjoin(PatientUser, Prediction.user_id == PatientUser.id)
        .order_by(Prediction.created_at.desc())
        .yield_per(500)
    )
    for p, username in q:
        yield _csv_row(
            p.id, p.user_id, _csv_safe(username or ""),
            p.service_type, p.result_label, p.created_at,
            "Yes" if p.original_image else "No",
        )


def export_caries_csv():
    """Generator: streams caries and crown/missing predictions with a JOIN on users to avoid N+1."""
    from sqlalchemy.orm import aliased
    PatientUser = aliased(User, name="pu")
    yield b"\xef\xbb\xbf"
    yield _csv_row("id", "user_id", "username", "service_type", "result_label", "created_at", "has_image")
    q = (
        db.session.query(Prediction, PatientUser.username)
        .filter(Prediction.service_type.in_(("caries", "crown_missing")))
        .outerjoin(PatientUser, Prediction.user_id == PatientUser.id)
        .order_by(Prediction.created_at.desc())
        .yield_per(500)
    )
    for p, username in q:
        yield _csv_row(
            p.id, p.user_id, _csv_safe(username or ""),
            p.service_type, _csv_safe(p.result_label), p.created_at,
            "Yes" if p.original_image else "No",
        )


def export_medical_records_csv():
    """Generator: streams medical records with JOINs on patient and doctor users."""
    from ..models.medical_record import MedicalRecord
    from sqlalchemy.orm import aliased
    PatientUser = aliased(User, name="pu")
    DoctorUser  = aliased(User, name="du")
    yield b"\xef\xbb\xbf"
    yield _csv_row(
        "record_id", "patient_id", "patient_username",
        "doctor_id", "doctor_username",
        "visit_date", "diagnosis", "treatment", "notes", "has_attachment", "created_at",
    )
    q = (
        db.session.query(MedicalRecord, PatientUser.username, DoctorUser.username)
        .outerjoin(PatientUser, MedicalRecord.patient_id == PatientUser.id)
        .outerjoin(DoctorUser,  MedicalRecord.doctor_id  == DoctorUser.id)
        .order_by(MedicalRecord.visit_date.desc())
        .yield_per(500)
    )
    for r, patient_name, doctor_name in q:
        yield _csv_row(
            r.id, r.patient_id, _csv_safe(patient_name or ""),
            r.doctor_id, _csv_safe(doctor_name or ""),
            r.visit_date,
            _csv_safe(r.diagnosis or ""), _csv_safe(r.treatment or ""),
            _csv_safe(r.notes or ""),
            "Yes" if r.attachment else "No",
            r.created_at,
        )


def export_appointments_csv():
    """Generator: streams appointments with JOINs on patient and doctor users."""
    from ..models.appointment import Appointment
    from sqlalchemy.orm import aliased
    PatientUser = aliased(User, name="pu")
    DoctorUser  = aliased(User, name="du")
    yield b"\xef\xbb\xbf"
    yield _csv_row(
        "appointment_id", "patient_id", "patient_username",
        "doctor_id", "doctor_username",
        "slot_date", "slot_time", "status", "notes", "created_at",
    )
    q = (
        db.session.query(Appointment, PatientUser.username, DoctorUser.username)
        .outerjoin(PatientUser, Appointment.patient_id == PatientUser.id)
        .outerjoin(DoctorUser,  Appointment.doctor_id  == DoctorUser.id)
        .order_by(Appointment.slot_date.desc(), Appointment.slot_time.desc())
        .yield_per(500)
    )
    for a, patient_name, doctor_name in q:
        yield _csv_row(
            a.id, a.patient_id, _csv_safe(patient_name or ""),
            a.doctor_id, _csv_safe(doctor_name or ""),
            a.slot_date, a.slot_time, a.status,
            _csv_safe(a.notes or ""),
            a.created_at,
        )


def export_doctor_profiles_csv():
    """Generator: streams doctor profiles with a JOIN on users."""
    from ..models.doctor_profile import DoctorProfile
    yield b"\xef\xbb\xbf"
    yield _csv_row(
        "doctor_id", "username", "role", "is_active",
        "full_name", "medical_title", "specialty", "gender", "languages",
        "years_of_experience", "hospital_name", "license_number",
        "degree", "university", "graduation_year",
        "available_days", "time_slots", "appointment_duration", "consultation_fees",
        "max_patients", "average_rating", "review_count",
    )
    q = (
        db.session.query(DoctorProfile, User.username, User.role, User.is_active)
        .join(User, DoctorProfile.doctor_id == User.id)
        .order_by(User.username)
        .yield_per(200)
    )
    for dp, username, role, is_active in q:
        yield _csv_row(
            dp.doctor_id, _csv_safe(username), role, is_active,
            _csv_safe(dp.full_name or ""), _csv_safe(dp.medical_title or ""),
            _csv_safe(dp.specialty or ""), _csv_safe(dp.gender or ""),
            _csv_safe(dp.languages or ""),
            dp.years_of_experience or "",
            _csv_safe(dp.hospital_name or ""), _csv_safe(dp.license_number or ""),
            _csv_safe(dp.degree or ""), _csv_safe(dp.university or ""),
            dp.graduation_year or "",
            _csv_safe(dp.available_days or ""), _csv_safe(dp.time_slots or ""),
            dp.appointment_duration or "", dp.consultation_fees or "",
            dp.max_patients, dp.average_rating or "", dp.review_count or "",
        )
