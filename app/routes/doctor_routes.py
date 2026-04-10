import logging
import os
import uuid
from datetime import datetime

from flask import Blueprint, render_template, abort, flash, redirect, url_for, request, current_app, Response, send_from_directory
from flask_login import current_user, login_required

audit_log = logging.getLogger("audit")
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from flask_babel import lazy_gettext as _l, gettext as _
from werkzeug.utils import secure_filename
from wtforms import TextAreaField, DateField, SubmitField
from wtforms.validators import DataRequired, Optional, Length

from ..auth.decorators import doctor_required, patient_required
from ..extensions import limiter
from ..services.doctor_service import (
    get_doctor_patients, get_doctor_patients_page, get_doctor_stats,
    get_patient_with_predictions, get_or_create_doctor_profile,
    save_doctor_profile, add_or_update_rating, get_doctor_appointments,
    confirm_appointment, reject_appointment,
    mark_appointment_visited, mark_appointment_not_visited,
    mark_doctor_appt_notifications_read,
)
from ..services.patient_service import get_or_create_profile
from ..services.medical_record_service import get_patient_records, get_record, save_record
from ..models.medical_record import MedicalRecord
from ..services.export_service import (
    export_doctor_patients_csv,
    export_doctor_predictions_csv,
    export_doctor_records_csv,
    export_doctor_research_csv,
    export_doctor_caries_csv,
)

doctor_bp = Blueprint("doctor", __name__, url_prefix="/doctor")


# ── Medical Record Form ────────────────────────────────────────

class MedicalRecordForm(FlaskForm):
    visit_date = DateField(_l("Visit Date"), validators=[DataRequired()])
    diagnosis  = TextAreaField(_l("Diagnosis"),  validators=[Optional(), Length(max=3000)])
    treatment  = TextAreaField(_l("Treatment"),  validators=[Optional(), Length(max=3000)])
    notes      = TextAreaField(_l("Notes"),      validators=[Optional(), Length(max=5000)])
    attachment = FileField(_l("Attachment"), validators=[
        FileAllowed(["pdf", "jpg", "jpeg", "png", "docx"], _l("Allowed: pdf, jpg, png, docx")),
        Optional(),
    ])
    submit = SubmitField(_l("Save Record"))


_MIME_SIGNATURES = {
    ".pdf":  [b"%PDF"],
    ".jpg":  [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".png":  [b"\x89PNG"],
    ".docx": [b"PK\x03\x04"],  # DOCX/ZIP
}

def _mime_ok(file) -> bool:
    """Check that the file's magic bytes match its declared extension."""
    ext = os.path.splitext(file.filename)[1].lower()
    sigs = _MIME_SIGNATURES.get(ext)
    if sigs is None:
        return False
    header = file.read(8)
    file.seek(0)
    return any(header.startswith(sig) for sig in sigs)


def _handle_upload(file, patient_id):
    """Save uploaded file; return stored filename or None."""
    if not (file and file.filename):
        return None
    if not _mime_ok(file):
        return None  # silently reject mismatched MIME — form validator already shown
    fname = f"{uuid.uuid4().hex}_{secure_filename(file.filename)}"
    upload_dir = os.path.join(current_app.root_path, "..", "uploads", "records")
    os.makedirs(upload_dir, exist_ok=True)
    file.save(os.path.join(upload_dir, fname))
    return fname


# ── Dashboard ──────────────────────────────────────────────────

@doctor_bp.route("/")
@doctor_required
def dashboard():
    stats = get_doctor_stats(current_user.id)
    page = request.args.get("page", 1, type=int)

    search = request.args.get("search", "").strip()
    date_filter = request.args.get("date_filter", "")
    if date_filter not in ("7d", "30d"):
        date_filter = ""
    sort = request.args.get("sort", "desc")
    if sort not in ("asc", "desc"):
        sort = "desc"

    pagination = get_doctor_patients_page(
        current_user.id, page,
        search=search or None,
        date_filter=date_filter or None,
        sort=sort,
    )
    return render_template("doctor/doctor_dashboard.html",
                           stats=stats, pagination=pagination,
                           search=search, date_filter=date_filter, sort=sort,
                           active_tab="dashboard")


# ── Patient Requests ───────────────────────────────────────────

@doctor_bp.route("/requests")
@doctor_required
def patient_requests():
    from ..models.patient_doctor_request import PatientDoctorRequest
    from ..models.user import User
    from ..models.doctor_profile import DoctorProfile

    HISTORY_PER_PAGE = 10

    base = PatientDoctorRequest.query.filter_by(doctor_id=current_user.id)

    # Pending — always load all (action items; normally a small set)
    pending_list = (
        base.filter_by(status="pending")
        .order_by(PatientDoctorRequest.requested_at.desc())
        .all()
    )

    # Approved history — paginated
    approved_page = request.args.get("ap", 1, type=int)
    approved_pg = (
        base.filter_by(status="approved")
        .order_by(PatientDoctorRequest.resolved_at.desc())
        .paginate(page=approved_page, per_page=HISTORY_PER_PAGE, error_out=False)
    )

    # Rejected history — paginated
    rejected_page = request.args.get("rp", 1, type=int)
    rejected_pg = (
        base.filter_by(status="rejected")
        .order_by(PatientDoctorRequest.resolved_at.desc())
        .paginate(page=rejected_page, per_page=HISTORY_PER_PAGE, error_out=False)
    )

    # Summary counts via DB — do not iterate all rows in Python
    pending_count  = base.filter_by(status="pending").count()
    approved_count = base.filter_by(status="approved").count()
    rejected_count = base.filter_by(status="rejected").count()

    dp = DoctorProfile.query.filter_by(doctor_id=current_user.id).first()
    max_patients = dp.max_patients if dp else 50
    current_count = User.query.filter_by(doctor_id=current_user.id, role="patient").count()
    at_capacity = current_count >= max_patients

    return render_template(
        "doctor/requests.html",
        pending_list=pending_list,
        approved_pg=approved_pg,
        rejected_pg=rejected_pg,
        pending_count=pending_count,
        approved_count=approved_count,
        rejected_count=rejected_count,
        max_patients=max_patients,
        current_count=current_count,
        at_capacity=at_capacity,
        active_tab="requests",
    )


@doctor_bp.route("/requests/<int:req_id>/approve", methods=["POST"])
@doctor_required
def approve_request(req_id):
    from ..services.patient_service import approve_doctor_request
    _req, outcome = approve_doctor_request(req_id, current_user.id)
    if outcome == "ok":
        flash(_("Patient approved and added to your list."), "success")
    elif outcome == "capacity":
        flash(_("You have reached your maximum patient capacity. Increase it in your profile settings."), "warning")
    else:
        flash(_("Request not found or already resolved."), "danger")
    return redirect(url_for("doctor.patient_requests"))


@doctor_bp.route("/requests/<int:req_id>/reject", methods=["POST"])
@doctor_required
def reject_request(req_id):
    from ..services.patient_service import reject_doctor_request
    _req, outcome = reject_doctor_request(req_id, current_user.id)
    if outcome == "ok":
        flash(_("Request rejected."), "info")
    else:
        flash(_("Request not found or already resolved."), "danger")
    return redirect(url_for("doctor.patient_requests"))


# ── Appointments ───────────────────────────────────────────────

@doctor_bp.route("/appointments")
@doctor_required
def appointments():
    # Clear the "new booking" notification badge as the doctor is viewing the page
    mark_doctor_appt_notifications_read(current_user.id)

    view = request.args.get("view", "upcoming")
    if view not in ("today", "upcoming", "past"):
        view = "upcoming"
    rows = get_doctor_appointments(current_user.id, view=view)

    # Group by date for the template
    from collections import OrderedDict
    grouped = OrderedDict()
    for row in rows:
        appt = row[0]
        date_key = appt.slot_date
        grouped.setdefault(date_key, []).append(row)

    from ..models.doctor_profile import DoctorProfile
    import datetime as _dt
    dp = DoctorProfile.query.filter_by(doctor_id=current_user.id).first()
    return render_template(
        "doctor/appointments.html",
        grouped=grouped,
        view=view,
        total=len(rows),
        dp=dp,
        now_date=_dt.date.today().strftime("%Y-%m-%d"),
        active_tab="appointments",
    )


# ── Appointment action routes ───────────────────────────────────

@doctor_bp.route("/appointments/<int:appt_id>/confirm", methods=["POST"])
@doctor_required
def confirm_appointment_route(appt_id):
    outcome = confirm_appointment(appt_id, current_user.id)
    if outcome == "ok":
        flash(_("Appointment confirmed. The patient has been notified."), "success")
    elif outcome == "wrong_status":
        flash(_("This appointment cannot be confirmed (it may have already been resolved)."), "warning")
    else:
        flash(_("Appointment not found."), "danger")
    view = request.args.get("view", "upcoming")
    return redirect(url_for("doctor.appointments", view=view))


@doctor_bp.route("/appointments/<int:appt_id>/reject", methods=["POST"])
@doctor_required
def reject_appointment_route(appt_id):
    outcome = reject_appointment(appt_id, current_user.id)
    if outcome == "ok":
        flash(_("Appointment request declined. The patient has been notified."), "info")
    elif outcome == "wrong_status":
        flash(_("This appointment cannot be declined (it may have already been resolved)."), "warning")
    else:
        flash(_("Appointment not found."), "danger")
    view = request.args.get("view", "upcoming")
    return redirect(url_for("doctor.appointments", view=view))


@doctor_bp.route("/appointments/<int:appt_id>/visited", methods=["POST"])
@doctor_required
def mark_visited_route(appt_id):
    outcome = mark_appointment_visited(appt_id, current_user.id)
    if outcome == "ok":
        flash(_("Appointment marked as visited. The patient can now submit a rating."), "success")
    elif outcome == "wrong_status":
        flash(_("This appointment cannot be marked as visited (it may not be confirmed yet)."), "warning")
    else:
        flash(_("Appointment not found."), "danger")
    view = request.args.get("view", "upcoming")
    return redirect(url_for("doctor.appointments", view=view))


@doctor_bp.route("/appointments/<int:appt_id>/not-visited", methods=["POST"])
@doctor_required
def mark_not_visited_route(appt_id):
    outcome = mark_appointment_not_visited(appt_id, current_user.id)
    if outcome == "ok":
        flash(_("Appointment marked as not attended. The patient has been notified."), "info")
    elif outcome == "wrong_status":
        flash(_("This appointment cannot be updated (it may not be confirmed yet)."), "warning")
    else:
        flash(_("Appointment not found."), "danger")
    view = request.args.get("view", "upcoming")
    return redirect(url_for("doctor.appointments", view=view))


# ── Disconnect patient ─────────────────────────────────────────

@doctor_bp.route("/patient/<int:patient_id>/disconnect", methods=["POST"])
@doctor_required
def disconnect_patient(patient_id):
    from ..services.patient_service import disconnect_patient as svc_disconnect
    result = svc_disconnect(patient_id, current_user.id)
    if result == "ok":
        audit_log.warning("DOCTOR_DISCONNECT_PATIENT doctor_id=%s patient_id=%s ip=%s",
                          current_user.id, patient_id, request.remote_addr)
        flash(_("Patient removed from your list. Any upcoming appointments have been cancelled."), "success")
    else:
        flash(_("Patient not found in your list."), "danger")
    return redirect(url_for("doctor.dashboard"))


# ── Patient Profile ────────────────────────────────────────────

@doctor_bp.route("/patient/<int:patient_id>/profile")
@doctor_required
def patient_profile(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    audit_log.warning("DOCTOR_VIEW_PROFILE doctor_id=%s patient_id=%s ip=%s",
                      current_user.id, patient_id, request.remote_addr)
    profile = get_or_create_profile(patient_id)
    return render_template("doctor/patient_profile.html", patient=patient, profile=profile,
                           active_tab="profile")


# ── Medical Records ────────────────────────────────────────────

@doctor_bp.route("/patient/<int:patient_id>/records")
@doctor_required
def medical_records(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    audit_log.warning("DOCTOR_VIEW_RECORDS doctor_id=%s patient_id=%s ip=%s",
                      current_user.id, patient_id, request.remote_addr)
    records = get_patient_records(patient_id)
    return render_template("doctor/medical_records.html", patient=patient, records=records,
                           active_tab="records")


@doctor_bp.route("/patient/<int:patient_id>/records/new", methods=["GET", "POST"])
@doctor_required
def new_medical_record(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    form = MedicalRecordForm()
    if form.validate_on_submit():
        attachment = _handle_upload(form.attachment.data, patient_id)
        save_record({
            "patient_id": patient_id,
            "doctor_id":  current_user.id,
            "visit_date": form.visit_date.data,
            "diagnosis":  form.diagnosis.data or None,
            "treatment":  form.treatment.data or None,
            "notes":      form.notes.data or None,
            "attachment": attachment,
        })
        flash(_l("Medical record saved successfully."), "success")
        return redirect(url_for("doctor.medical_records", patient_id=patient_id))
    return render_template("doctor/medical_record_form.html", patient=patient, form=form,
                           record=None, active_tab="records")


@doctor_bp.route("/patient/<int:patient_id>/records/<int:rid>/edit", methods=["GET", "POST"])
@doctor_required
def edit_medical_record(patient_id, rid):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    record = get_record(rid, patient_id)
    if not record:
        abort(404)
    form = MedicalRecordForm()
    if request.method == "GET":
        form.visit_date.data = record.visit_date
        form.diagnosis.data  = record.diagnosis or ""
        form.treatment.data  = record.treatment or ""
        form.notes.data      = record.notes or ""
    if form.validate_on_submit():
        new_file = _handle_upload(form.attachment.data, patient_id)
        save_record({
            "visit_date": form.visit_date.data,
            "diagnosis":  form.diagnosis.data or None,
            "treatment":  form.treatment.data or None,
            "notes":      form.notes.data or None,
            "attachment": new_file if new_file else record.attachment,
        }, record=record)
        flash(_l("Medical record updated successfully."), "success")
        return redirect(url_for("doctor.medical_records", patient_id=patient_id))
    return render_template("doctor/medical_record_form.html", patient=patient, form=form,
                           record=record, active_tab="records")


# ── Attachment download (protected — verifies doctor ownership) ─

@doctor_bp.route("/records/download/<string:filename>")
@doctor_required
def download_attachment(filename):
    safe = secure_filename(filename)
    if not safe or safe != filename:
        abort(400)
    record = MedicalRecord.query.filter_by(
        attachment=safe,
        doctor_id=current_user.id
    ).first()
    if not record:
        abort(403)
    audit_log.warning("DOCTOR_DOWNLOAD_ATTACHMENT doctor_id=%s record_id=%s ip=%s",
                      current_user.id, record.id, request.remote_addr)
    upload_dir = os.path.join(current_app.root_path, "..", "uploads", "records")
    return send_from_directory(upload_dir, safe, as_attachment=True)


# ── Export ─────────────────────────────────────────────────────

@doctor_bp.route("/export")
@doctor_required
def export_page():
    return render_template("doctor/export.html")


@doctor_bp.route("/export/patients")
@doctor_required
@limiter.limit("5 per hour")
def export_patients():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_data = export_doctor_patients_csv(current_user.id)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=patients_{ts}.csv"},
    )


@doctor_bp.route("/export/predictions")
@doctor_required
@limiter.limit("5 per hour")
def export_predictions():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_data = export_doctor_predictions_csv(current_user.id)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=predictions_{ts}.csv"},
    )


@doctor_bp.route("/export/records")
@doctor_required
@limiter.limit("5 per hour")
def export_records():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_data = export_doctor_records_csv(current_user.id)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=medical_records_{ts}.csv"},
    )


@doctor_bp.route("/export/research")
@doctor_required
@limiter.limit("5 per hour")
def export_research():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_data = export_doctor_research_csv(current_user.id)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=research_dataset_{ts}.csv"},
    )


@doctor_bp.route("/export/caries-csv")
@doctor_required
@limiter.limit("5 per hour")
def export_caries_csv():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_data = export_doctor_caries_csv(current_user.id)
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=caries_results_{ts}.csv"},
    )


@doctor_bp.route("/export/caries-images")
@doctor_required
@limiter.limit("2 per hour")
def export_caries_images():
    import io
    import zipfile
    from ..models.prediction import Prediction
    from ..services.doctor_service import get_doctor_patients

    patient_ids = [p.id for p in get_doctor_patients(current_user.id)]
    if patient_ids:
        predictions = (
            Prediction.query
            .filter(
                Prediction.user_id.in_(patient_ids),
                Prediction.service_type.in_(("caries", "crown_missing")),
                Prediction.original_image.isnot(None),
            )
            .order_by(Prediction.user_id, Prediction.id)
            .all()
        )
    else:
        predictions = []

    buf = io.BytesIO()
    _angle_cols = [
        ("original_image",   "original_1.jpg"),
        ("original_image_2", "original_2.jpg"),
        ("original_image_3", "original_3.jpg"),
        ("original_image_4", "original_4.jpg"),
        ("original_image_5", "original_5.jpg"),
        ("result_image_1",   "result_1.jpg"),
        ("result_image_2",   "result_2.jpg"),
        ("result_image_3",   "result_3.jpg"),
        ("result_image_4",   "result_4.jpg"),
        ("result_image_5",   "result_5.jpg"),
    ]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for pred in predictions:
            base_dir = os.path.join(
                current_app.root_path, "..", "uploads", "caries", str(pred.id)
            )
            svc = pred.service_type  # "caries" or "crown_missing"
            for col_name, filename in _angle_cols:
                if not getattr(pred, col_name, None):
                    continue
                file_path = os.path.join(base_dir, filename)
                if os.path.isfile(file_path):
                    arc_name = f"patient_{pred.user_id}/{svc}_{pred.id}/{filename}"
                    zf.write(file_path, arc_name)

    buf.seek(0)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return Response(
        buf.read(),
        mimetype="application/zip",
        headers={"Content-Disposition": f"attachment; filename=caries_images_{ts}.zip"},
    )


# ── Doctor Profile ──────────────────────────────────────────────

_PROFILE_PIC_SIGS = {
    ".jpg":  [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".png":  [b"\x89PNG"],
}


def _handle_profile_picture(file_storage):
    """Validate and save a profile picture; return stored filename or None."""
    if not file_storage or not file_storage.filename:
        return None
    ext = os.path.splitext(file_storage.filename)[1].lower()
    sigs = _PROFILE_PIC_SIGS.get(ext)
    if sigs is None:
        return None
    header = file_storage.read(8)
    file_storage.seek(0)
    if not any(header.startswith(sig) for sig in sigs):
        return None
    filename = f"{uuid.uuid4().hex}{ext}"
    dest = os.path.join(current_app.root_path, "..", "uploads", "doctor_profiles")
    os.makedirs(dest, exist_ok=True)
    file_storage.save(os.path.join(dest, filename))
    return filename


@doctor_bp.route("/profile-picture/<string:filename>")
@login_required
def serve_profile_picture(filename):
    """Serve a doctor profile picture — requires any authenticated user."""
    safe = secure_filename(filename)
    if not safe or safe != filename:
        abort(400)
    upload_dir = os.path.join(current_app.root_path, "..", "uploads", "doctor_profiles")
    return send_from_directory(upload_dir, safe)


def _extract_profile_data(form):
    return {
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
    }


@doctor_bp.route("/profile", methods=["GET", "POST"])
@doctor_required
@limiter.limit("20 per hour", methods=["POST"])
def profile():
    from ..forms.doctor_profile_form import DoctorProfileForm
    dp = get_or_create_doctor_profile(current_user.id)
    if request.method == "GET":
        form = DoctorProfileForm(obj=dp)
    else:
        form = DoctorProfileForm()
    if form.validate_on_submit():
        picture_filename = _handle_profile_picture(form.profile_picture.data)
        save_doctor_profile(current_user.id, _extract_profile_data(form), picture_filename)
        audit_log.warning("DOCTOR_UPDATE_PROFILE doctor_id=%s ip=%s",
                          current_user.id, request.remote_addr)
        flash(_l("Profile updated successfully."), "success")
        return redirect(url_for("doctor.profile"))
    from ..models.doctor_profile import DoctorRating
    from ..models.user import User
    ratings = (DoctorRating.query
               .filter_by(doctor_id=current_user.id)
               .order_by(DoctorRating.created_at.desc())
               .all())
    current_count = User.query.filter_by(doctor_id=current_user.id, role="patient").count()
    return render_template("doctor/profile.html", form=form, dp=dp, ratings=ratings,
                           current_count=current_count, active_tab="profile")


@doctor_bp.route("/<int:doctor_id>/rate", methods=["POST"])
@patient_required
def rate_doctor(doctor_id):
    """Patient submits a rating for their doctor."""
    if current_user.doctor_id != doctor_id:
        abort(403)
    # Verify the target is an existing, active doctor
    from ..models.user import User as _User
    doctor = _User.query.filter(
        _User.id == doctor_id,
        _User.role.in_(["doctor_active", "admin_doctor"]),
        _User.is_active == True,
    ).first()
    if not doctor:
        abort(404)
    # Require at least one visited appointment before allowing a rating
    from ..models.appointment import Appointment
    has_visited = Appointment.query.filter_by(
        patient_id=current_user.id,
        doctor_id=doctor_id,
        status="visited",
    ).first() is not None
    if not has_visited:
        flash(_l("You can only rate a doctor after at least one appointment is marked as visited."), "warning")
        return redirect(request.referrer or url_for("patient.dashboard"))
    try:
        rating = int(request.form.get("rating", 0))
    except (ValueError, TypeError):
        rating = 0
    if not 1 <= rating <= 5:
        flash(_l("Invalid rating value."), "danger")
        return redirect(request.referrer or url_for("patient.dashboard"))
    review = request.form.get("review", "").strip() or None
    add_or_update_rating(doctor_id, current_user.id, rating, review)
    audit_log.warning("PATIENT_RATE_DOCTOR patient_id=%s doctor_id=%s rating=%s ip=%s",
                      current_user.id, doctor_id, rating, request.remote_addr)
    flash(_l("Thank you for your rating!"), "success")
    return redirect(request.referrer or url_for("patient.dashboard"))
