import datetime as _dt
import logging
from datetime import datetime, timezone
from ..models.patient_profile import PatientProfile
from ..extensions import db

audit_log = logging.getLogger("audit")

# Day-abbreviation → weekday number (Monday=0)
_DAY_MAP = {
    "Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6,
}


def _parse_available_days(available_days_str):
    """Return a set of weekday ints (0=Mon) from a comma-separated day string."""
    if not available_days_str:
        return set(range(7))
    result = set()
    for part in available_days_str.split(","):
        wd = _DAY_MAP.get(part.strip())
        if wd is not None:
            result.add(wd)
    return result or set(range(7))


def _generate_time_slots(time_slots_str, duration_min):
    """Generate a list of 'HH:MM' strings from a ranges string like '09:00-13:00,15:00-18:00'."""
    if not time_slots_str:
        return []
    duration = max(15, duration_min or 30)
    slots = []
    for rng in time_slots_str.split(","):
        rng = rng.strip()
        if "-" not in rng:
            continue
        parts = rng.split("-", 1)
        try:
            sh, sm = map(int, parts[0].strip().split(":"))
            eh, em = map(int, parts[1].strip().split(":"))
        except ValueError:
            continue
        current = sh * 60 + sm
        end = eh * 60 + em
        while current + duration <= end:
            slots.append(f"{current // 60:02d}:{current % 60:02d}")
            current += duration
    return slots


def get_upcoming_available_dates(doctor_id, days_ahead=21):
    """Return a list of date objects within days_ahead that fall on the doctor's available days."""
    from ..models.doctor_profile import DoctorProfile
    dp = DoctorProfile.query.filter_by(doctor_id=doctor_id).first()
    available_wds = _parse_available_days(dp.available_days if dp else None)
    today = _dt.date.today()
    return [
        today + _dt.timedelta(days=i)
        for i in range(1, days_ahead + 1)
        if (today + _dt.timedelta(days=i)).weekday() in available_wds
    ]


def expire_past_appointments():
    """Auto-set past pending/confirmed appointments to 'not_visited'.

    Called lazily from booking-related functions so stale rows never block
    slot availability queries. Notifies the patient so they see the update.
    """
    from ..models.appointment import Appointment
    today = _dt.date.today()
    updated = (
        Appointment.query
        .filter(
            Appointment.status.in_(["pending", "confirmed"]),
            Appointment.slot_date < today,
        )
        .update(
            {"status": "not_visited", "patient_notified": False},
            synchronize_session=False,
        )
    )
    if updated:
        db.session.commit()


def get_slots_for_date(doctor_id, target_date):
    """Return a list of dicts: {time, available} for the given date."""
    from ..models.doctor_profile import DoctorProfile
    from ..models.appointment import Appointment
    expire_past_appointments()
    dp = DoctorProfile.query.filter_by(doctor_id=doctor_id).first()
    if not dp:
        return []
    all_slots = _generate_time_slots(dp.time_slots, dp.appointment_duration)
    booked = {
        a.slot_time
        for a in Appointment.query.filter(
            Appointment.doctor_id == doctor_id,
            Appointment.slot_date == target_date,
            Appointment.status.in_(["pending", "confirmed"]),
        ).all()
    }
    return [{"time": s, "available": s not in booked} for s in all_slots]


def book_appointment(patient_id, doctor_id, slot_date, slot_time, notes=None):
    """Create a pending appointment request. Returns (appt, 'ok') or (None, reason)."""
    from sqlalchemy.exc import IntegrityError
    from ..models.appointment import Appointment
    # Prevent double-booking the same slot
    existing = Appointment.query.filter(
        Appointment.doctor_id == doctor_id,
        Appointment.slot_date == slot_date,
        Appointment.slot_time == slot_time,
        Appointment.status.in_(["pending", "confirmed"]),
    ).first()
    if existing:
        return None, "taken"
    # Prevent same patient double-booking same day+time
    mine = Appointment.query.filter(
        Appointment.patient_id == patient_id,
        Appointment.slot_date == slot_date,
        Appointment.slot_time == slot_time,
        Appointment.status.in_(["pending", "confirmed"]),
    ).first()
    if mine:
        return None, "duplicate"
    appt = Appointment(
        patient_id=patient_id, doctor_id=doctor_id,
        slot_date=slot_date, slot_time=slot_time,
        notes=notes,
        status="pending",
        doctor_notified=False,   # doctor needs to review this new request
        patient_notified=True,   # patient just submitted it
    )
    db.session.add(appt)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return None, "taken"
    return appt, "ok"


def get_patient_upcoming_appointments(patient_id):
    """Return pending and confirmed appointments from today onwards, ordered by date/time."""
    from ..models.appointment import Appointment
    expire_past_appointments()
    today = _dt.date.today()
    return (
        Appointment.query
        .filter(
            Appointment.patient_id == patient_id,
            Appointment.status.in_(["pending", "confirmed"]),
            Appointment.slot_date >= today,
        )
        .order_by(Appointment.slot_date, Appointment.slot_time)
        .all()
    )


_CANCEL_NOTICE_HOURS = 24  # patients must cancel at least this many hours in advance


def cancel_appointment(appt_id, patient_id):
    """Cancel an appointment owned by patient_id.

    Returns:
        'ok'       — cancelled successfully
        'too_late' — within the 24-hour notice window; cancellation blocked
        'not_found'— appointment not found or already cancelled
    """
    from ..models.appointment import Appointment
    appt = Appointment.query.filter(
        Appointment.id == appt_id,
        Appointment.patient_id == patient_id,
        Appointment.status.in_(["pending", "confirmed"]),
    ).first()
    if not appt:
        return "not_found"

    # Combine slot_date + slot_time into a naive datetime for comparison
    try:
        slot_h, slot_m = map(int, appt.slot_time.split(":"))
    except (ValueError, AttributeError):
        slot_h, slot_m = 0, 0
    slot_dt = _dt.datetime.combine(appt.slot_date, _dt.time(slot_h, slot_m))
    cutoff = slot_dt - _dt.timedelta(hours=_CANCEL_NOTICE_HOURS)

    if _dt.datetime.now() > cutoff:
        return "too_late"

    appt.status = "cancelled"
    appt.patient_notified = True   # patient cancelled it themselves, no notification needed
    db.session.commit()
    return "ok"


def get_doctor_public_profile(doctor_id):
    """Return (User, DoctorProfile) for a public doctor page."""
    from ..models.user import User
    from ..models.doctor_profile import DoctorProfile
    doctor = User.query.filter(
        User.id == doctor_id,
        User.role.in_(["doctor_active", "admin_doctor"])
    ).first()
    dp = DoctorProfile.query.filter_by(doctor_id=doctor_id).first() if doctor else None
    return doctor, dp


def get_active_doctors_page(page, per_page=12, search=None, specialty=None,
                            hospital=None, sort="rating_desc", doctor_ids=None):
    """Return a paginated list of active doctors joined with their profiles."""
    from ..models.user import User
    from ..models.doctor_profile import DoctorProfile
    from sqlalchemy import or_

    query = (
        User.query
        .outerjoin(DoctorProfile, User.id == DoctorProfile.doctor_id)
        .filter(User.role.in_(["doctor_active", "admin_doctor"]), User.is_active == True)
        .add_columns(DoctorProfile.full_name, DoctorProfile.specialty,
                     DoctorProfile.average_rating, DoctorProfile.profile_picture,
                     DoctorProfile.review_count, DoctorProfile.years_of_experience,
                     DoctorProfile.hospital_name)
    )

    if search:
        term = f"%{search}%"
        query = query.filter(or_(
            DoctorProfile.full_name.ilike(term),
            User.username.ilike(term),
        ))

    if specialty:
        query = query.filter(DoctorProfile.specialty.ilike(f"%{specialty}%"))

    if hospital:
        query = query.filter(DoctorProfile.hospital_name.ilike(f"%{hospital}%"))

    if doctor_ids is not None:
        query = query.filter(User.id.in_(doctor_ids if doctor_ids else [-1]))

    sort_map = {
        "rating_desc": DoctorProfile.average_rating.desc(),
        "rating_asc":  DoctorProfile.average_rating.asc(),
        "newest":      User.created_at.desc(),
        "oldest":      User.created_at.asc(),
        "name_asc":    DoctorProfile.full_name.asc(),
        "name_desc":   DoctorProfile.full_name.desc(),
        "exp_desc":    DoctorProfile.years_of_experience.desc(),
    }
    order = sort_map.get(sort, DoctorProfile.average_rating.desc())
    return query.order_by(order, User.username).paginate(page=page, per_page=per_page, error_out=False)


def get_patient_request(patient_id, doctor_id):
    """Return an existing request record between this patient and doctor, or None."""
    from ..models.patient_doctor_request import PatientDoctorRequest
    return PatientDoctorRequest.query.filter_by(
        patient_id=patient_id, doctor_id=doctor_id
    ).first()


def cancel_doctor_request(patient_id, doctor_id):
    """Cancel a pending outgoing request. Returns 'ok', 'not_found', or 'not_pending'."""
    from ..models.patient_doctor_request import PatientDoctorRequest
    req = PatientDoctorRequest.query.filter_by(
        patient_id=patient_id, doctor_id=doctor_id
    ).first()
    if not req:
        return "not_found"
    if req.status != "pending":
        return "not_pending"
    # Mark as rejected by patient; patient_notified=True suppresses the dashboard notification
    req.status = "rejected"
    req.resolved_at = datetime.now(timezone.utc)
    req.patient_notified = True
    db.session.commit()
    return "ok"


_MAX_PENDING_REQUESTS = 10  # prevent patients from spamming all doctors


def send_doctor_request(patient_id, doctor_id):
    """Create a pending join request.
    - New pair → creates a fresh row (if under the pending cap).
    - Previously rejected → resets to pending so the patient can re-apply.
    - Pending/approved → returns the existing row unchanged.
    """
    from ..models.patient_doctor_request import PatientDoctorRequest
    existing = get_patient_request(patient_id, doctor_id)
    if existing:
        if existing.status == "rejected":
            existing.status = "pending"
            existing.requested_at = datetime.now(timezone.utc)
            existing.resolved_at = None
            existing.patient_notified = False
            db.session.commit()
        return existing
    # Enforce cap — count existing pending requests for this patient
    pending_count = PatientDoctorRequest.query.filter_by(
        patient_id=patient_id, status="pending"
    ).count()
    if pending_count >= _MAX_PENDING_REQUESTS:
        return None  # caller should treat None as "too many requests"
    req = PatientDoctorRequest(patient_id=patient_id, doctor_id=doctor_id, status="pending")
    db.session.add(req)
    db.session.commit()
    return req


def approve_doctor_request(request_id, doctor_id):
    """Approve a pending request. Returns (req, 'ok') or (None, reason)."""
    from ..models.patient_doctor_request import PatientDoctorRequest
    from ..models.user import User
    from ..models.doctor_profile import DoctorProfile

    req = PatientDoctorRequest.query.filter_by(
        id=request_id, doctor_id=doctor_id, status="pending"
    ).first()
    if not req:
        return None, "not_found"

    # Capacity check
    dp = DoctorProfile.query.filter_by(doctor_id=doctor_id).first()
    max_p = dp.max_patients if dp else 50
    current_count = User.query.filter_by(doctor_id=doctor_id, role="patient").count()
    if current_count >= max_p:
        return None, "capacity"

    req.status = "approved"
    req.resolved_at = datetime.now(timezone.utc)
    req.patient_notified = False

    patient = User.query.get(req.patient_id)
    patient.doctor_id = doctor_id

    db.session.commit()
    return req, "ok"


def reject_doctor_request(request_id, doctor_id):
    """Reject a pending request. Returns (req, 'ok') or (None, reason)."""
    from ..models.patient_doctor_request import PatientDoctorRequest

    req = PatientDoctorRequest.query.filter_by(
        id=request_id, doctor_id=doctor_id, status="pending"
    ).first()
    if not req:
        return None, "not_found"

    req.status = "rejected"
    req.resolved_at = datetime.now(timezone.utc)
    req.patient_notified = False

    db.session.commit()
    return req, "ok"


def get_patient_notifications(patient_id):
    """Unread resolved requests (approved or rejected) for the patient."""
    from ..models.patient_doctor_request import PatientDoctorRequest
    return (
        PatientDoctorRequest.query
        .filter_by(patient_id=patient_id, patient_notified=False)
        .filter(PatientDoctorRequest.status.in_(["approved", "rejected"]))
        .all()
    )


def mark_patient_notifications_read(patient_id):
    """Mark all resolved requests as seen by the patient."""
    from ..models.patient_doctor_request import PatientDoctorRequest
    (
        PatientDoctorRequest.query
        .filter_by(patient_id=patient_id, patient_notified=False)
        .filter(PatientDoctorRequest.status.in_(["approved", "rejected"]))
        .update({"patient_notified": True}, synchronize_session=False)
    )
    db.session.commit()


def disconnect_patient(patient_id, doctor_id):
    """Sever the doctor-patient connection.

    - Clears patient.doctor_id
    - Cancels all upcoming booked appointments between the pair
    - Deletes the PatientDoctorRequest row so the patient can re-request freely later

    Returns 'ok', or 'not_found' if no connection exists.
    """
    from ..models.patient_doctor_request import PatientDoctorRequest
    from ..models.appointment import Appointment
    from ..models.user import User

    patient = User.query.filter_by(id=patient_id, doctor_id=doctor_id, role="patient").first()
    if not patient:
        return "not_found"

    # Cancel upcoming pending/confirmed appointments, notify the patient
    today = datetime.now(timezone.utc).date()
    cancelled_count = (
        Appointment.query
        .filter(
            Appointment.patient_id == patient_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(["pending", "confirmed"]),
            Appointment.slot_date >= today,
        )
        .update(
            {"status": "cancelled", "patient_notified": False},
            synchronize_session=False,
        )
    )

    # Remove the link
    patient.doctor_id = None

    # Delete the request row so the constraint doesn't block a future re-request
    PatientDoctorRequest.query.filter_by(
        patient_id=patient_id, doctor_id=doctor_id
    ).delete(synchronize_session=False)

    db.session.commit()

    if cancelled_count:
        audit_log.warning(
            "DISCONNECT_CASCADE_CANCEL patient_id=%s doctor_id=%s appointments_cancelled=%s",
            patient_id, doctor_id, cancelled_count,
        )

    return "ok"


def get_or_create_profile(patient_id):
    profile = PatientProfile.query.filter_by(patient_id=patient_id).first()
    if not profile:
        profile = PatientProfile(patient_id=patient_id)
    return profile


def get_patient_appt_notifications(patient_id):
    """Return unread appointment status-change notifications for the patient.

    Covers: confirmed, cancelled (by doctor), visited, not_visited.
    Ordered newest slot first so the dashboard shows most recent changes at top.
    """
    from ..models.appointment import Appointment
    return (
        Appointment.query
        .filter(
            Appointment.patient_id == patient_id,
            Appointment.patient_notified == False,  # noqa: E712
            Appointment.status.in_(["confirmed", "cancelled", "visited", "not_visited"]),
        )
        .order_by(Appointment.slot_date.desc(), Appointment.slot_time.desc())
        .all()
    )


def mark_patient_appt_notifications_read(patient_id):
    """Mark all unread appointment notifications as seen by the patient."""
    from ..models.appointment import Appointment
    (
        Appointment.query
        .filter(
            Appointment.patient_id == patient_id,
            Appointment.patient_notified == False,  # noqa: E712
        )
        .update({"patient_notified": True}, synchronize_session=False)
    )
    db.session.commit()


def save_profile(patient_id, data):
    profile = get_or_create_profile(patient_id)
    for key, value in data.items():
        setattr(profile, key, value if value != "" else None)
    profile.updated_at = datetime.now(timezone.utc)
    if not profile.id:
        db.session.add(profile)
    db.session.commit()
    return profile
