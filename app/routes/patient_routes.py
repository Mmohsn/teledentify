import datetime as _dt
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import current_user
from flask_wtf import FlaskForm
from flask_babel import lazy_gettext as _l, gettext as _
from wtforms import StringField, IntegerField, SelectField, SubmitField
from wtforms.validators import Optional, NumberRange

from ..auth.decorators import patient_required
from ..services.patient_service import (
    get_or_create_profile, save_profile,
    get_active_doctors_page, get_patient_request, send_doctor_request,
    cancel_doctor_request,
    get_patient_notifications, mark_patient_notifications_read,
    get_patient_appt_notifications, mark_patient_appt_notifications_read,
    get_upcoming_available_dates, get_slots_for_date, book_appointment,
    get_patient_upcoming_appointments, cancel_appointment,
    get_doctor_public_profile, disconnect_patient,
)

patient_bp = Blueprint("patient", __name__, url_prefix="/patient")


class PatientProfileForm(FlaskForm):
    age = IntegerField(_l("Age"), validators=[Optional(), NumberRange(min=1, max=120)])
    sex = SelectField(_l("Sex"), choices=[
        ("", _l("-- Select --")),
        ("male",   _l("Male")),
        ("female", _l("Female")),
    ], validators=[Optional()])
    nationality = StringField(_l("Nationality"), validators=[Optional()])
    birth_order = IntegerField(_l("Birth Order"), validators=[Optional(), NumberRange(min=1, max=20)])
    number_of_siblings = IntegerField(_l("Number of Siblings"),
                                      validators=[Optional(), NumberRange(min=0, max=20)])
    parent_education = SelectField(_l("Parent Education Level"), choices=[
        ("",             _l("-- Select --")),
        ("none",         _l("None")),
        ("primary",      _l("Primary")),
        ("secondary",    _l("Secondary")),
        ("university",   _l("University")),
        ("postgraduate", _l("Postgraduate")),
    ], validators=[Optional()])
    household_income = SelectField(_l("Household Income"), choices=[
        ("",       _l("-- Select --")),
        ("low",    _l("Low")),
        ("middle", _l("Middle")),
        ("high",   _l("High")),
    ], validators=[Optional()])
    residence_type = SelectField(_l("Residence Type"), choices=[
        ("",         _l("-- Select --")),
        ("urban",    _l("Urban")),
        ("suburban", _l("Suburban")),
        ("rural",    _l("Rural")),
    ], validators=[Optional()])
    submit = SubmitField(_l("Save Profile"))


@patient_bp.route("/")
@patient_required
def dashboard():
    from ..models.doctor_profile import DoctorProfile
    doctor = current_user.doctor
    doctor_profile = DoctorProfile.query.filter_by(doctor_id=doctor.id).first() if doctor else None
    from ..models.prediction import Prediction
    predictions = (
        Prediction.query
        .filter_by(user_id=current_user.id)
        .order_by(Prediction.created_at.desc())
        .all()
    )
    notifications = get_patient_notifications(current_user.id)
    mark_patient_notifications_read(current_user.id)
    appt_notifications = get_patient_appt_notifications(current_user.id)
    mark_patient_appt_notifications_read(current_user.id)
    upcoming = get_patient_upcoming_appointments(current_user.id) if doctor else []
    return render_template("patient/patient_dashboard.html",
                           doctor=doctor, doctor_profile=doctor_profile,
                           predictions=predictions, notifications=notifications,
                           appt_notifications=appt_notifications,
                           upcoming_appointments=upcoming,
                           active_tab="dashboard")


@patient_bp.route("/doctors")
@patient_required
def doctors_list():
    page     = request.args.get("page", 1, type=int)
    search   = request.args.get("search", "").strip()
    specialty = request.args.get("specialty", "").strip()
    hospital  = request.args.get("hospital", "").strip()
    sort      = request.args.get("sort", "rating_desc")
    if sort not in ("rating_desc", "rating_asc", "newest", "oldest", "name_asc", "name_desc", "exp_desc"):
        sort = "rating_desc"
    req_filter = request.args.get("req_filter", "all")
    if req_filter not in ("all", "pending", "approved", "rejected"):
        req_filter = "all"

    doctor_ids = None
    if req_filter != "all":
        from ..models.patient_doctor_request import PatientDoctorRequest
        rows = PatientDoctorRequest.query.filter_by(
            patient_id=current_user.id, status=req_filter
        ).all()
        doctor_ids = [r.doctor_id for r in rows]

    pagination = get_active_doctors_page(
        page,
        search=search or None,
        specialty=specialty or None,
        hospital=hospital or None,
        sort=sort,
        doctor_ids=doctor_ids,
    )

    # Build a dict of doctor_id → request status for this patient
    request_map = {}
    for row in pagination.items:
        doctor = row[0]
        req = get_patient_request(current_user.id, doctor.id)
        request_map[doctor.id] = req.status if req else None

    return render_template(
        "patient/doctors_list.html",
        pagination=pagination,
        request_map=request_map,
        my_doctor_id=current_user.doctor_id,
        search=search, specialty=specialty, hospital=hospital, sort=sort,
        req_filter=req_filter,
        active_tab="doctors",
    )


def _list_back():
    """Redirect back to the doctors list, preserving page number and all active filters."""
    page       = request.form.get("back_page", 1, type=int)
    search     = request.form.get("back_search", "").strip()
    specialty  = request.form.get("back_specialty", "").strip()
    hospital   = request.form.get("back_hospital", "").strip()
    sort       = request.form.get("back_sort", "rating_desc")
    req_filter = request.form.get("back_req_filter", "all")
    if sort not in ("rating_desc", "rating_asc", "newest", "oldest", "name_asc", "name_desc", "exp_desc"):
        sort = "rating_desc"
    if req_filter not in ("all", "pending", "approved", "rejected"):
        req_filter = "all"
    return redirect(url_for("patient.doctors_list",
                            page=page,
                            search=search or None,
                            specialty=specialty or None,
                            hospital=hospital or None,
                            sort=sort,
                            req_filter=req_filter))


@patient_bp.route("/doctors/<int:doctor_id>/request", methods=["POST"])
@patient_required
def request_doctor(doctor_id):
    from ..models.user import User
    target = User.query.filter_by(id=doctor_id, is_active=True).filter(
        User.role.in_(["doctor_active", "admin_doctor"])
    ).first()
    if not target:
        abort(404)
    existing = get_patient_request(current_user.id, doctor_id)
    if existing and existing.status in ("pending", "approved"):
        flash(_l("You already have a %(status)s request for this doctor.", status=_(existing.status)), "info")
    else:
        result = send_doctor_request(current_user.id, doctor_id)
        if result is None:
            flash(_l("You have too many pending requests. Please cancel some before sending new ones."), "warning")
        elif existing and existing.status == "rejected":
            flash(_l("Your re-application has been sent. The doctor will review your request."), "success")
        else:
            flash(_l("Request sent! The doctor will review your request shortly."), "success")
    return _list_back()


@patient_bp.route("/doctors/<int:doctor_id>/cancel-request", methods=["POST"])
@patient_required
def cancel_doctor_request_route(doctor_id):
    result = cancel_doctor_request(current_user.id, doctor_id)
    if result == "ok":
        flash(_l("Request cancelled."), "info")
    elif result == "not_pending":
        flash(_l("This request can no longer be cancelled."), "warning")
    else:
        flash(_l("No pending request found."), "danger")
    return _list_back()


@patient_bp.route("/doctors/<int:doctor_id>/switch", methods=["POST"])
@patient_required
def switch_doctor(doctor_id):
    """Leave current doctor and send a join request to a new one."""
    if not current_user.doctor_id:
        # No current doctor — fall through to a normal request
        return redirect(url_for("patient.request_doctor", doctor_id=doctor_id))
    if current_user.doctor_id == doctor_id:
        flash(_("This is already your assigned doctor."), "info")
        return _list_back()
    old_doctor_id = current_user.doctor_id
    result = disconnect_patient(current_user.id, old_doctor_id)
    if result == "ok":
        send_doctor_request(current_user.id, doctor_id)
        flash(_("You have left your previous doctor. Your request to the new doctor has been sent."), "success")
    else:
        flash(_("Could not complete the switch. Please try again."), "danger")
    return _list_back()


@patient_bp.route("/doctors/<int:doctor_id>/profile")
@patient_required
def doctor_public_profile(doctor_id):
    doctor, dp = get_doctor_public_profile(doctor_id)
    if not doctor:
        abort(404)
    # Contact info visible only after at least one appointment is confirmed or visited.
    # Rating allowed only after a visited appointment.
    is_assigned = (current_user.doctor_id == doctor_id)
    show_contact = False
    existing_rating = None
    can_rate = False
    if is_assigned:
        from ..models.doctor_profile import DoctorRating
        from ..models.appointment import Appointment
        show_contact = Appointment.query.filter(
            Appointment.patient_id == current_user.id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(["confirmed", "visited"]),
        ).first() is not None
        existing_rating = DoctorRating.query.filter_by(
            doctor_id=doctor_id, patient_id=current_user.id
        ).first()
        can_rate = Appointment.query.filter_by(
            patient_id=current_user.id,
            doctor_id=doctor_id,
            status="visited",
        ).first() is not None
    return render_template(
        "patient/doctor_public_profile.html",
        doctor=doctor, dp=dp,
        is_assigned=is_assigned,
        show_contact=show_contact,
        existing_rating=existing_rating,
        can_rate=can_rate,
        active_tab="doctors",
    )


@patient_bp.route("/book")
@patient_required
def book_appointment_page():
    doctor = current_user.doctor
    if not doctor:
        flash(_l("You need an approved doctor before booking an appointment."), "warning")
        return redirect(url_for("patient.doctors_list"))
    if not doctor.is_active:
        flash(_l("Your assigned doctor is currently unavailable. Please find a new doctor."), "warning")
        return redirect(url_for("patient.doctors_list"))

    from ..models.doctor_profile import DoctorProfile
    dp = DoctorProfile.query.filter_by(doctor_id=doctor.id).first()

    # Date selection
    available_dates = get_upcoming_available_dates(doctor.id)
    raw_date = request.args.get("date")
    selected_date = None
    slots = []
    if raw_date:
        try:
            selected_date = _dt.date.fromisoformat(raw_date)
            if selected_date not in available_dates:
                selected_date = None
        except ValueError:
            pass
    if selected_date is None and available_dates:
        selected_date = available_dates[0]
    if selected_date:
        slots = get_slots_for_date(doctor.id, selected_date)

    # Determine why booking may be unavailable so the template can show a specific message
    booking_unavailable_reason = None
    if not available_dates:
        if not dp or not dp.available_days:
            booking_unavailable_reason = "no_days"
        elif not dp.time_slots or not dp.appointment_duration:
            booking_unavailable_reason = "no_slots"
        else:
            booking_unavailable_reason = "no_days"

    upcoming = get_patient_upcoming_appointments(current_user.id)

    # Pre-compute which appointments are still within the 24-hour cancellation window
    cutoff = _dt.datetime.now() + _dt.timedelta(hours=24)
    cancellable_ids = set()
    for appt in upcoming:
        try:
            h, m = map(int, appt.slot_time.split(":"))
        except (ValueError, AttributeError):
            h, m = 0, 0
        slot_dt = _dt.datetime.combine(appt.slot_date, _dt.time(h, m))
        if slot_dt > cutoff:
            cancellable_ids.add(appt.id)

    return render_template(
        "patient/book_appointment.html",
        doctor=doctor, dp=dp,
        available_dates=available_dates,
        selected_date=selected_date,
        slots=slots,
        upcoming_appointments=upcoming,
        cancellable_ids=cancellable_ids,
        booking_unavailable_reason=booking_unavailable_reason,
        active_tab="book",
    )


@patient_bp.route("/book", methods=["POST"])
@patient_required
def do_book_appointment():
    doctor = current_user.doctor
    if not doctor:
        abort(403)
    if not doctor.is_active:
        abort(403)
    raw_date = request.form.get("slot_date")
    slot_time = request.form.get("slot_time")
    notes = request.form.get("notes", "").strip() or None
    if not raw_date or not slot_time:
        flash(_("Please select a date and time slot."), "danger")
        return redirect(url_for("patient.book_appointment_page"))
    try:
        slot_date = _dt.date.fromisoformat(raw_date)
    except ValueError:
        flash(_("Invalid date."), "danger")
        return redirect(url_for("patient.book_appointment_page"))

    # Validate slot_time is actually an available slot for this doctor on this date
    valid_slots = {s["time"] for s in get_slots_for_date(doctor.id, slot_date) if s["available"]}
    if slot_time not in valid_slots:
        flash(_("Invalid or unavailable time slot."), "danger")
        return redirect(url_for("patient.book_appointment_page", date=slot_date.isoformat()))

    _appt, outcome = book_appointment(current_user.id, doctor.id, slot_date, slot_time, notes)
    if outcome == "ok":
        flash(_("Appointment booked for %(date)s at %(time)s!",
                date=slot_date.strftime("%d %b %Y"), time=slot_time), "success")
    elif outcome == "taken":
        flash(_("That slot was just taken. Please choose another."), "warning")
    else:
        flash(_("You already have a booking for that slot."), "info")
    return redirect(url_for("patient.book_appointment_page",
                            date=slot_date.isoformat()))


@patient_bp.route("/appointments/<int:appt_id>/cancel", methods=["POST"])
@patient_required
def cancel_appt(appt_id):
    outcome = cancel_appointment(appt_id, current_user.id)
    if outcome == "ok":
        flash(_("Appointment cancelled successfully."), "info")
    elif outcome == "too_late":
        flash(_("Appointments can only be cancelled at least 24 hours in advance."), "warning")
    else:
        flash(_("Appointment not found."), "danger")
    return redirect(url_for("patient.book_appointment_page"))


@patient_bp.route("/leave-doctor", methods=["POST"])
@patient_required
def leave_doctor():
    if not current_user.doctor_id:
        flash(_("You don't have an assigned doctor."), "warning")
        return redirect(url_for("patient.dashboard"))
    doctor_id = current_user.doctor_id
    result = disconnect_patient(current_user.id, doctor_id)
    if result == "ok":
        flash(_("You have left your doctor's practice. Any upcoming appointments have been cancelled. You can now find a new doctor."), "info")
    else:
        flash(_("Could not complete the request."), "danger")
    return redirect(url_for("patient.dashboard"))


@patient_bp.route("/profile", methods=["GET", "POST"])
@patient_required
def profile():
    prof = get_or_create_profile(current_user.id)
    form = PatientProfileForm(obj=prof)
    if form.validate_on_submit():
        save_profile(current_user.id, {
            "age":                form.age.data,
            "sex":                form.sex.data or None,
            "nationality":        form.nationality.data or None,
            "birth_order":        form.birth_order.data,
            "number_of_siblings": form.number_of_siblings.data,
            "parent_education":   form.parent_education.data or None,
            "household_income":   form.household_income.data or None,
            "residence_type":     form.residence_type.data or None,
        })
        flash(_l("Profile saved successfully."), "success")
        return redirect(url_for("patient.profile"))
    return render_template("patient/profile.html", form=form, profile=prof,
                           active_tab="profile")
