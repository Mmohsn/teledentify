import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, func

from ..models.user import User
from ..models.prediction import Prediction
from ..extensions import db, cache

audit_log = logging.getLogger("audit")


def get_doctor_patients(doctor_id):
    doctor = User.query.get(doctor_id)
    if not doctor:
        return []
    return doctor.patients.filter_by(role="patient").order_by(User.created_at.desc()).all()


def get_doctor_patients_page(doctor_id, page, per_page=20, search=None, date_filter=None, sort="desc"):
    if search:
        # Log length only — raw search term may contain patient names/emails (PII)
        audit_log.warning("DOCTOR_SEARCH doctor_id=%s query_len=%d date_filter=%r sort=%r",
                          doctor_id, len(search), date_filter, sort)

    query = (
        User.query
        .filter(User.role == "patient", User.doctor_id == doctor_id)
    )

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
def get_doctor_stats(doctor_id):
    patients = get_doctor_patients(doctor_id)
    patient_ids = [p.id for p in patients]
    total_predictions = (
        Prediction.query.filter(Prediction.user_id.in_(patient_ids)).count()
        if patient_ids else 0
    )
    anxiety_count = (
        Prediction.query
        .filter(Prediction.user_id.in_(patient_ids), Prediction.service_type == "anxiety")
        .count()
        if patient_ids else 0
    )
    behavior_count = (
        Prediction.query
        .filter(Prediction.user_id.in_(patient_ids), Prediction.service_type == "behavior")
        .count()
        if patient_ids else 0
    )
    return {
        "total_patients":      len(patients),
        "total_predictions":   total_predictions,
        "anxiety_predictions": anxiety_count,
        "behavior_predictions": behavior_count,
    }


def get_patient_with_predictions(patient_id, doctor_id):
    """Return a patient only if they belong to this doctor."""
    return User.query.filter_by(id=patient_id, doctor_id=doctor_id, role="patient").first()


def confirm_appointment(appointment_id, doctor_id):
    """Confirm a pending appointment. Returns 'ok', 'not_found', or 'wrong_status'."""
    from ..models.appointment import Appointment
    appt = Appointment.query.filter_by(id=appointment_id, doctor_id=doctor_id).first()
    if not appt:
        return "not_found"
    if appt.status != "pending":
        return "wrong_status"
    appt.status = "confirmed"
    appt.patient_notified = False   # patient needs to know
    appt.doctor_notified = True     # doctor just acted on it
    db.session.commit()
    cache.delete(f"pending_appt_count:{doctor_id}")
    return "ok"


def reject_appointment(appointment_id, doctor_id):
    """Reject (cancel) a pending appointment. Returns 'ok', 'not_found', or 'wrong_status'."""
    from ..models.appointment import Appointment
    appt = Appointment.query.filter_by(id=appointment_id, doctor_id=doctor_id).first()
    if not appt:
        return "not_found"
    if appt.status != "pending":
        return "wrong_status"
    appt.status = "cancelled"
    appt.patient_notified = False   # patient needs to know
    appt.doctor_notified = True
    db.session.commit()
    cache.delete(f"pending_appt_count:{doctor_id}")
    return "ok"


def mark_appointment_visited(appointment_id, doctor_id):
    """Mark a confirmed appointment as visited. Returns 'ok', 'not_found', or 'wrong_status'."""
    from ..models.appointment import Appointment
    appt = Appointment.query.filter_by(id=appointment_id, doctor_id=doctor_id).first()
    if not appt:
        return "not_found"
    if appt.status != "confirmed":
        return "wrong_status"
    appt.status = "visited"
    appt.patient_notified = False   # patient gets rating prompt
    appt.doctor_notified = True
    db.session.commit()
    return "ok"


def mark_appointment_not_visited(appointment_id, doctor_id):
    """Mark a confirmed appointment as not visited. Returns 'ok', 'not_found', or 'wrong_status'."""
    from ..models.appointment import Appointment
    appt = Appointment.query.filter_by(id=appointment_id, doctor_id=doctor_id).first()
    if not appt:
        return "not_found"
    if appt.status != "confirmed":
        return "wrong_status"
    appt.status = "not_visited"
    appt.patient_notified = False   # patient needs to know
    appt.doctor_notified = True
    db.session.commit()
    return "ok"


def mark_doctor_appt_notifications_read(doctor_id):
    """Mark all unread pending-booking notifications as seen by the doctor."""
    from ..models.appointment import Appointment
    (
        Appointment.query
        .filter(
            Appointment.doctor_id == doctor_id,
            Appointment.doctor_notified == False,  # noqa: E712
        )
        .update({"doctor_notified": True}, synchronize_session=False)
    )
    db.session.commit()
    cache.delete(f"pending_appt_count:{doctor_id}")


def get_doctor_appointments(doctor_id, view="upcoming"):
    """Return appointments for this doctor joined with the patient User row.

    view:
        'today'    — only today's booked appointments
        'upcoming' — today + future booked appointments (default)
        'past'     — completed/cancelled appointments, newest first
    """
    from datetime import date as _date
    from ..models.appointment import Appointment
    from ..services.patient_service import expire_past_appointments

    expire_past_appointments()
    today = _date.today()

    base = (
        Appointment.query
        .join(User, Appointment.patient_id == User.id)
        .filter(Appointment.doctor_id == doctor_id)
        .add_columns(User.username, User.email)
    )

    if view == "today":
        rows = (
            base.filter(
                Appointment.slot_date == today,
                Appointment.status.in_(["pending", "confirmed"]),
            )
            .order_by(Appointment.slot_time)
            .all()
        )
    elif view == "past":
        rows = (
            base.filter(
                Appointment.status.in_(["visited", "not_visited", "cancelled"])
            )
            .order_by(Appointment.slot_date.desc(), Appointment.slot_time.desc())
            .all()
        )
    else:  # upcoming (default)
        rows = (
            base.filter(
                Appointment.slot_date >= today,
                Appointment.status.in_(["pending", "confirmed"]),
            )
            .order_by(Appointment.slot_date, Appointment.slot_time)
            .all()
        )
    return rows


# ── Doctor Profile helpers ───────────────────────────────────────────────────

def get_or_create_doctor_profile(doctor_id):
    from ..models.doctor_profile import DoctorProfile
    dp = DoctorProfile.query.filter_by(doctor_id=doctor_id).first()
    if not dp:
        dp = DoctorProfile(doctor_id=doctor_id)
        db.session.add(dp)
        db.session.commit()
    return dp


def get_doctor_profile(doctor_id):
    return get_or_create_doctor_profile(doctor_id)


def save_doctor_profile(doctor_id, data, picture_filename=None):
    dp = get_or_create_doctor_profile(doctor_id)
    for key, value in data.items():
        setattr(dp, key, value)
    if picture_filename:
        dp.profile_picture = picture_filename
    dp.updated_at = datetime.now(timezone.utc)
    db.session.commit()


def add_or_update_rating(doctor_id, patient_id, rating, review=None):
    from ..models.doctor_profile import DoctorRating
    existing = DoctorRating.query.filter_by(doctor_id=doctor_id, patient_id=patient_id).first()
    if existing:
        existing.rating = rating
        existing.review = review
    else:
        db.session.add(DoctorRating(
            doctor_id=doctor_id,
            patient_id=patient_id,
            rating=rating,
            review=review,
            created_at=datetime.now(timezone.utc),
        ))
    db.session.commit()
    # recalculate average
    result = (
        db.session.query(func.avg(DoctorRating.rating), func.count())
        .filter(DoctorRating.doctor_id == doctor_id)
        .one()
    )
    dp = get_or_create_doctor_profile(doctor_id)
    dp.average_rating = round(float(result[0] or 0), 1)
    dp.review_count   = result[1]
    db.session.commit()
