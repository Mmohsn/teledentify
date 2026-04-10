import io
import logging
import os
import zipfile
from datetime import datetime
from werkzeug.utils import secure_filename

from flask import Blueprint, render_template, redirect, url_for, flash, request, Response, abort, send_from_directory, current_app, stream_with_context
from flask_login import current_user
from flask_babel import gettext as _
from markupsafe import Markup, escape

from ..auth.decorators import admin_required, sudo_required
from ..extensions import limiter
from ..services.auth_service import verify_password
from ..services.medical_service import get_or_create_medical_history, save_medical_history
from ..services.dental_history_service import get_or_create_dental_history, save_dental_history
from ..services.medical_record_service import get_patient_records, get_record, save_record
from ..models.medical_record import MedicalRecord

audit_log = logging.getLogger("audit")
from ..models.user import User
from ..services.admin_service import (
    get_pending_doctors,
    get_pending_count,
    get_all_doctors,
    get_all_doctors_page,
    get_all_patients,
    get_all_patients_page,
    get_stats,
    approve_doctor,
    reject_doctor,
    reset_user_password,
    toggle_user_status,
    toggle_doctor_role,
    delete_user_account,
    reassign_doctor,
    export_users_csv,
    export_predictions_csv,
    export_caries_csv,
    export_medical_records_csv,
    export_appointments_csv,
    export_doctor_profiles_csv,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.context_processor
def inject_admin_globals():
    """Make pending_count available in every admin-blueprint template automatically."""
    return dict(pending_count=get_pending_count())


@admin_bp.route("/")
@admin_required
def dashboard():
    stats = get_stats()
    pending_count = stats["total_doctors_pending"]
    return render_template("admin/admin_dashboard.html", stats=stats,
                           pending_count=pending_count, active_tab="overview")


@admin_bp.route("/pending-doctors")
@admin_required
def pending_doctors():
    doctors = get_pending_doctors()
    pending_count = len(doctors)
    return render_template("admin/pending_doctors.html", doctors=doctors,
                           pending_count=pending_count, active_tab="pending")


@admin_bp.route("/doctors")
@admin_required
def doctors_list():
    page = request.args.get("page", 1, type=int)
    search = request.args.get("search", "").strip()
    role_filter = request.args.get("role_filter", "")
    if role_filter not in ("doctor_active", "admin_doctor"):
        role_filter = ""
    sort = request.args.get("sort", "name")
    if sort not in ("name", "joined"):
        sort = "name"
    pagination = get_all_doctors_page(page, search=search or None,
                                      role_filter=role_filter or None, sort=sort)
    pending_count = get_pending_count()
    return render_template("admin/doctors_list.html", pagination=pagination,
                           pending_count=pending_count, active_tab="doctors",
                           search=search, role_filter=role_filter, sort=sort)


@admin_bp.route("/patients")
@admin_required
def patients_list():
    page = request.args.get("page", 1, type=int)
    search = request.args.get("search", "").strip()
    date_filter = request.args.get("date_filter", "")
    if date_filter not in ("7d", "30d"):
        date_filter = ""
    sort = request.args.get("sort", "desc")
    if sort not in ("asc", "desc"):
        sort = "desc"
    doctor_id = request.args.get("doctor_id", type=int)
    doctor = User.query.get(doctor_id) if doctor_id else None
    if doctor and doctor.role not in ("doctor_active", "admin_doctor"):
        doctor = None
        doctor_id = None
    unassigned = request.args.get("unassigned") == "1"
    pagination = get_all_patients_page(page, search=search or None,
                                       date_filter=date_filter or None, sort=sort,
                                       doctor_id=doctor_id, unassigned=unassigned)
    pending_count = get_pending_count()
    all_doctors = get_all_doctors()
    return render_template("admin/patients_list.html", pagination=pagination,
                           pending_count=pending_count, active_tab="patients",
                           search=search, date_filter=date_filter, sort=sort,
                           doctor_id=doctor_id, doctor=doctor,
                           unassigned=unassigned, all_doctors=all_doctors)


@admin_bp.route("/statistics")
@admin_required
def statistics():
    stats = get_stats()
    pending_count = stats["total_doctors_pending"]
    return render_template("admin/statistics.html", stats=stats,
                           pending_count=pending_count, active_tab="statistics")


@admin_bp.route("/approve/<int:user_id>", methods=["POST"])
@admin_required
@limiter.limit("30 per hour")
def approve(user_id):
    user = approve_doctor(user_id, current_user.id)
    if user:
        audit_log.warning("ADMIN_APPROVE doctor_id=%s approved_by=%s ip=%s",
                          user_id, current_user.id, request.remote_addr)
        flash(_("Dr. %(name)s has been approved successfully.", name=user.username), "success")
    else:
        flash(_("Doctor not found or already processed."), "danger")
    return redirect(url_for("admin.pending_doctors"))


@admin_bp.route("/reject/<int:user_id>", methods=["POST"])
@admin_required
@limiter.limit("30 per hour")
def reject(user_id):
    user = reject_doctor(user_id)
    if user:
        audit_log.warning("ADMIN_REJECT doctor_id=%s rejected_by=%s ip=%s",
                          user_id, current_user.id, request.remote_addr)
        flash(_("Doctor account has been rejected and removed."), "warning")
    else:
        flash(_("Doctor not found or already processed."), "danger")
    return redirect(url_for("admin.pending_doctors"))


@admin_bp.route("/reset-password/<int:user_id>", methods=["POST"])
@admin_required
@sudo_required
@limiter.limit("20 per hour")
def reset_password(user_id):
    if user_id == current_user.id:
        flash(_("You cannot reset your own password from here. Use 'Change Password' in the top menu."), "danger")
        return redirect(request.referrer or url_for("admin.doctors_list"))
    user, temp_password = reset_user_password(user_id)
    if not user:
        flash(_("User not found."), "danger")
    else:
        audit_log.warning("ADMIN_RESET_PASSWORD target_user_id=%s reset_by=%s ip=%s",
                          user_id, current_user.id, request.remote_addr)
        flash(Markup(
            f'<div class="flash-pwd__header">'
            f'  <svg viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg"'
            f'       width="16" height="16" aria-hidden="true">'
            f'    <circle cx="10" cy="7" r="3.5" stroke="currentColor" stroke-width="1.7"/>'
            f'    <rect x="5" y="11" width="10" height="7" rx="2" stroke="currentColor" stroke-width="1.7"/>'
            f'    <path d="M10 14v1.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
            f'  </svg>'
            f'  {escape(_("Temporary Password Reset"))}'
            f'</div>'
            f'<div class="flash-pwd__body">'
            f'  <p class="flash-pwd__for">'
            f'    {escape(_("Password reset for doctor"))}'
            f'    <strong>{escape(user.username)}</strong>'
            f'  </p>'
            f'  <div class="flash-pwd__box">'
            f'    <span class="flash-pwd__box-label">{escape(_("Temporary Password"))}</span>'
            f'    <code class="flash-pwd__code">{escape(temp_password)}</code>'
            f'  </div>'
            f'  <p class="flash-pwd__note">'
            f'    <svg viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"'
            f'         width="13" height="13" style="vertical-align:-2px" aria-hidden="true">'
            f'      <path d="M8 2a6 6 0 100 12A6 6 0 008 2z" stroke="currentColor" stroke-width="1.5"/>'
            f'      <path d="M8 7v4M8 5.5v.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'
            f'    </svg>'
            f'    {escape(_("Share this with the user now. It will not be shown again."))}'
            f'  </p>'
            f'</div>'
        ), "password")
    return redirect(request.referrer or url_for("admin.patients_list"))


@admin_bp.route("/toggle-role/<int:user_id>", methods=["POST"])
@admin_required
@sudo_required
@limiter.limit("30 per hour")
def toggle_role(user_id):
    if user_id == current_user.id:
        flash(_("You cannot change your own role."), "danger")
        return redirect(request.referrer or url_for("admin.doctors_list"))
    user = toggle_doctor_role(user_id)
    if not user:
        flash(_("User not found or invalid role."), "danger")
    else:
        if user.role == "admin_doctor":
            audit_log.warning("ADMIN_PROMOTE doctor_id=%s promoted_by=%s ip=%s",
                              user_id, current_user.id, request.remote_addr)
            flash(f"{user.username} " + _("has been promoted to Admin Doctor."), "success")
        else:
            audit_log.warning("ADMIN_DEMOTE doctor_id=%s demoted_by=%s ip=%s",
                              user_id, current_user.id, request.remote_addr)
            flash(f"{user.username} " + _("has been demoted to Doctor."), "info")
    return redirect(request.referrer or url_for("admin.doctors_list"))


@admin_bp.route("/toggle-status/<int:user_id>", methods=["POST"])
@admin_required
@sudo_required
@limiter.limit("60 per hour")
def toggle_status(user_id):
    user = toggle_user_status(user_id)
    if not user:
        flash(_("User not found."), "danger")
    else:
        if user.is_active:
            audit_log.warning("ADMIN_ACTIVATE user_id=%s by=%s ip=%s",
                              user_id, current_user.id, request.remote_addr)
            flash(f"{user.username} " + _("has been activated."), "success")
        else:
            audit_log.warning("ADMIN_SUSPEND user_id=%s by=%s ip=%s",
                              user_id, current_user.id, request.remote_addr)
            flash(f"{user.username} " + _("has been suspended."), "warning")
    return redirect(request.referrer or url_for("admin.doctors_list"))


@admin_bp.route("/delete-user/<int:user_id>", methods=["POST"])
@admin_required
@sudo_required
@limiter.limit("10 per hour")
def delete_user(user_id):
    if user_id == current_user.id:
        flash(_("You cannot delete your own account."), "danger")
        return redirect(request.referrer or url_for("admin.doctors_list"))
    confirmed_name = request.form.get("confirm_username", "").strip()
    target = User.query.get(user_id)
    if not target:
        flash(_("User not found."), "danger")
        return redirect(request.referrer or url_for("admin.doctors_list"))
    if confirmed_name != target.username:
        flash(_("Username did not match. Deletion cancelled."), "danger")
        return redirect(request.referrer or url_for("admin.doctors_list"))
    was_doctor = target.role in ("doctor_active", "admin_doctor")
    username = delete_user_account(user_id)
    audit_log.warning("ADMIN_DELETE_USER username=%r role=%s deleted_by=%s ip=%s",
                      username, target.role, current_user.id, request.remote_addr)
    flash(f"'{username}' " + _("has been permanently deleted."), "danger")
    return redirect(url_for("admin.doctors_list") if was_doctor else url_for("admin.patients_list"))


@admin_bp.route("/reassign-patient/<int:patient_id>", methods=["POST"])
@admin_required
@limiter.limit("60 per hour")
def reassign_patient(patient_id):
    new_doctor_id = request.form.get("doctor_id", type=int) or None
    patient, new_doctor = reassign_doctor(patient_id, new_doctor_id)
    if not patient:
        flash(_("Patient not found."), "danger")
    else:
        audit_log.warning("ADMIN_REASSIGN_PATIENT patient_id=%s new_doctor_id=%s by=%s ip=%s",
                          patient_id, new_doctor_id, current_user.id, request.remote_addr)
        if new_doctor:
            flash(f"{patient.username} " + _("reassigned to") + f" Dr. {new_doctor.username}.", "success")
        else:
            flash(f"{patient.username} " + _("unassigned from doctor."), "info")
    return redirect(request.referrer or url_for("admin.patients_list"))


@admin_bp.route("/patient/<int:patient_id>/profile")
@admin_required
def patient_profile(patient_id):
    from ..services.patient_service import get_or_create_profile
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
    profile = get_or_create_profile(patient_id)
    audit_log.warning("ADMIN_VIEW_PATIENT_PROFILE patient_id=%s by=%s ip=%s",
                      patient_id, current_user.id, request.remote_addr)
    return render_template("doctor/patient_profile.html", patient=patient, profile=profile,
                           active_tab="profile")

@admin_bp.route("/patient/<int:patient_id>/medical-history", methods=["GET", "POST"])
@admin_required
def patient_medical(patient_id):
    from ..routes.medical_routes import _load_form, MedicalHistoryForm, _extract_data
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
    mh = get_or_create_medical_history(patient_id)
    if request.method == "GET":
        form = _load_form(mh)
    else:
        form = MedicalHistoryForm()
    if form.validate_on_submit():
        save_medical_history(patient_id, _extract_data(form))
        audit_log.warning("ADMIN_EDIT_PATIENT_MEDICAL patient_id=%s by=%s ip=%s",
                          patient_id, current_user.id, request.remote_addr)
        flash(_("Medical history updated successfully."), "success")
        return redirect(url_for("admin.patient_medical", patient_id=patient_id))
    if request.method == "GET":
        audit_log.warning("ADMIN_VIEW_PATIENT_MEDICAL patient_id=%s by=%s ip=%s",
                          patient_id, current_user.id, request.remote_addr)
    return render_template("medical/doctor_view.html", form=form, mh=mh,
                           patient=patient, active_tab="medical")


@admin_bp.route("/patient/<int:patient_id>/dental-history", methods=["GET", "POST"])
@admin_required
def patient_dental(patient_id):
    from ..routes.medical_routes import _load_dental_form, DentalHistoryForm, _extract_dental_data
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
    dh = get_or_create_dental_history(patient_id)
    if request.method == "GET":
        form = _load_dental_form(dh)
    else:
        form = DentalHistoryForm()
    if form.validate_on_submit():
        save_dental_history(patient_id, _extract_dental_data(form))
        audit_log.warning("ADMIN_EDIT_PATIENT_DENTAL patient_id=%s by=%s ip=%s",
                          patient_id, current_user.id, request.remote_addr)
        flash(_("Dental history updated successfully."), "success")
        return redirect(url_for("admin.patient_dental", patient_id=patient_id))
    if request.method == "GET":
        audit_log.warning("ADMIN_VIEW_PATIENT_DENTAL patient_id=%s by=%s ip=%s",
                          patient_id, current_user.id, request.remote_addr)
    return render_template("medical/doctor_dental_history.html", form=form, dh=dh,
                           patient=patient, active_tab="dental")


@admin_bp.route("/patient/<int:patient_id>/predictions")
@admin_required
def patient_predictions(patient_id):
    from ..models.prediction import Prediction
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
    predictions = (
        Prediction.query
        .filter_by(user_id=patient_id)
        .order_by(Prediction.created_at.desc())
        .all()
    )
    audit_log.warning("ADMIN_VIEW_PATIENT_PREDICTIONS patient_id=%s by=%s ip=%s",
                      patient_id, current_user.id, request.remote_addr)
    return render_template("ai-services/doctor_patient_predictions.html",
                           patient=patient, predictions=predictions, active_tab="ai")


@admin_bp.route("/patient/<int:patient_id>/records")
@admin_required
def patient_records(patient_id):
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
    records = get_patient_records(patient_id)
    audit_log.warning("ADMIN_VIEW_PATIENT_RECORDS patient_id=%s by=%s ip=%s",
                      patient_id, current_user.id, request.remote_addr)
    return render_template("doctor/medical_records.html", patient=patient,
                           records=records, active_tab="records")


@admin_bp.route("/patient/<int:patient_id>/records/new", methods=["GET", "POST"])
@admin_required
def patient_new_record(patient_id):
    from ..routes.doctor_routes import MedicalRecordForm, _handle_upload
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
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
        audit_log.warning("ADMIN_ADD_RECORD patient_id=%s by=%s ip=%s",
                          patient_id, current_user.id, request.remote_addr)
        flash(_("Medical record saved successfully."), "success")
        return redirect(url_for("admin.patient_records", patient_id=patient_id))
    return render_template("doctor/medical_record_form.html", patient=patient,
                           form=form, record=None, active_tab="records")


@admin_bp.route("/patient/<int:patient_id>/records/<int:rid>/edit", methods=["GET", "POST"])
@admin_required
def patient_edit_record(patient_id, rid):
    from ..routes.doctor_routes import MedicalRecordForm, _handle_upload
    patient = User.query.filter_by(id=patient_id, role="patient").first_or_404()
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
        audit_log.warning("ADMIN_EDIT_RECORD record_id=%s patient_id=%s by=%s ip=%s",
                          rid, patient_id, current_user.id, request.remote_addr)
        flash(_("Medical record updated successfully."), "success")
        return redirect(url_for("admin.patient_records", patient_id=patient_id))
    return render_template("doctor/medical_record_form.html", patient=patient,
                           form=form, record=record, active_tab="records")


@admin_bp.route("/records/download/<string:filename>")
@admin_required
def download_attachment(filename):
    safe = secure_filename(filename)
    if not safe or safe != filename:
        abort(400)
    record = MedicalRecord.query.filter_by(attachment=safe).first()
    if not record:
        abort(404)
    # Verify the record belongs to an existing patient
    patient = User.query.filter_by(id=record.patient_id, role="patient").first()
    if not patient:
        abort(404)
    audit_log.warning("ADMIN_DOWNLOAD_ATTACHMENT record_id=%s patient_id=%s by=%s ip=%s",
                      record.id, record.patient_id, current_user.id, request.remote_addr)
    upload_dir = os.path.join(current_app.root_path, "..", "uploads", "records")
    return send_from_directory(upload_dir, safe, as_attachment=True)

@admin_bp.route("/doctor/<int:user_id>/profile")
@admin_required
def doctor_profile_view(user_id):
    from ..models.doctor_profile import DoctorProfile
    doctor = User.query.filter(
        User.id == user_id,
        User.role.in_(["doctor_pending", "doctor_active", "admin_doctor"]),
    ).first_or_404()
    dp = DoctorProfile.query.filter_by(doctor_id=user_id).first()
    audit_log.warning("ADMIN_VIEW_DOCTOR_PROFILE admin=%s doctor=%s ip=%s",
                      current_user.id, user_id, request.remote_addr)
    return render_template("admin/doctor_profile_view.html", doctor=doctor, dp=dp,
                           pending_count=get_pending_count())


@admin_bp.route("/export/users")
@admin_required
@limiter.limit("5 per hour")
def export_users():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_USERS exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_users_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=users_{ts}.csv"},
    )


@admin_bp.route("/export/predictions")
@admin_required
@limiter.limit("5 per hour")
def export_predictions():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_PREDICTIONS exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_predictions_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=predictions_{ts}.csv"},
    )


@admin_bp.route("/export/caries-images")
@admin_required
@limiter.limit("2 per hour")
def export_caries_images():
    from ..models.prediction import Prediction
    predictions = (
        Prediction.query
        .filter(
            Prediction.service_type.in_(("caries", "crown_missing")),
            Prediction.original_image.isnot(None),
        )
        .order_by(Prediction.user_id, Prediction.id)
        .all()
    )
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
    audit_log.warning("ADMIN_EXPORT_CARIES_IMAGES exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        buf.read(),
        mimetype="application/zip",
        headers={"Content-Disposition": f"attachment; filename=caries_images_{ts}.zip"},
    )


@admin_bp.route("/export/caries-csv")
@admin_required
@limiter.limit("5 per hour")
def export_caries():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_CARIES_CSV exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_caries_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=caries_{ts}.csv"},
    )


@admin_bp.route("/export/medical-records")
@admin_required
@limiter.limit("5 per hour")
def export_medical_records():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_MEDICAL_RECORDS exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_medical_records_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=medical_records_{ts}.csv"},
    )


@admin_bp.route("/export/appointments")
@admin_required
@limiter.limit("5 per hour")
def export_appointments():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_APPOINTMENTS exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_appointments_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=appointments_{ts}.csv"},
    )


@admin_bp.route("/export/doctor-profiles")
@admin_required
@limiter.limit("5 per hour")
def export_doctor_profiles():
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    audit_log.warning("ADMIN_EXPORT_DOCTOR_PROFILES exported_by=%s ip=%s", current_user.id, request.remote_addr)
    return Response(
        stream_with_context(export_doctor_profiles_csv()),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=doctor_profiles_{ts}.csv"},
    )
