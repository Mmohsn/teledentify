import json
import logging
import urllib.parse
import urllib.request

import os
from flask import Blueprint, render_template, request, abort, send_from_directory

_log = logging.getLogger(__name__)
from flask_login import login_required, current_user
from ..services.prediction_service import predict_anxiety, predict_behavior, predict_caries, save_prediction, save_caries_images
from ..services.doctor_service import get_patient_with_predictions
from ..models.prediction import Prediction
from ..models.user import User
from ..auth.decorators import patient_required, doctor_required
from ..extensions import limiter, cache
from ..services.doctor_service import get_doctor_stats
from ..config import Config

ai_bp = Blueprint("ai", __name__, url_prefix="/ai")


def _verify_recaptcha(token: str) -> bool:
    """Return True only if Google confirms the reCAPTCHA token is valid."""
    if not Config.RECAPTCHA_SECRET_KEY:
        _log.warning("RECAPTCHA_SECRET_KEY is not configured — verification skipped")
        return False
    if not token:
        return False
    data = urllib.parse.urlencode({
        "secret": Config.RECAPTCHA_SECRET_KEY,
        "response": token,
    }).encode()
    try:
        req = urllib.request.urlopen(
            "https://www.google.com/recaptcha/api/siteverify", data, timeout=5
        )
        result = json.loads(req.read().decode())
        if not result.get("success", False):
            _log.warning("reCAPTCHA rejected token — error-codes: %s",
                         result.get("error-codes", []))
            return False
        return True
    except Exception as exc:
        _log.error("reCAPTCHA verification request failed: %s", exc)
        return False


@ai_bp.route("/anxiety", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour")
def anxiety_form():
    if request.method == "POST":
        token = request.form.get("g-recaptcha-response", "")
        if not _verify_recaptcha(token):
            return (
                "<div class='result-error'>"
                "<p>Please complete the reCAPTCHA verification before submitting.</p>"
                "</div>",
                400,
            )
        try:
            result = predict_anxiety(request.form)
        except RuntimeError as e:
            return (f"<div class='result-error'><p>{e}</p></div>", 503)
        if current_user.role == "patient":
            doctor_id = getattr(current_user, "doctor_id", None)
            save_prediction(
                patient_id=current_user.id,
                doctor_id=doctor_id,
                service_type=result["service_type"],
                result_label=result["result_label"],
                confidence=result.get("confidence"),
            )
            if doctor_id:
                cache.delete_memoized(get_doctor_stats, doctor_id)
        return render_template(
            "ai-services/DentalAnxietyPrediction/DentalAnxietyPrediction_results.html",
            **result,
        )
    return render_template(
        "ai-services/DentalAnxietyPrediction/DentalAnxietyPrediction_form.html",
        SITE_KEY=Config.RECAPTCHA_SITE_KEY,
    )


@ai_bp.route("/behavior", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour")
def behavior_form():
    if request.method == "POST":
        token = request.form.get("g-recaptcha-response", "")
        if not _verify_recaptcha(token):
            return (
                "<div class='result-error'>"
                "<p>Please complete the reCAPTCHA verification before submitting.</p>"
                "</div>",
                400,
            )
        try:
            result = predict_behavior(request.form)
        except RuntimeError as e:
            return (f"<div class='result-error'><p>{e}</p></div>", 503)
        if current_user.role == "patient":
            doctor_id = getattr(current_user, "doctor_id", None)
            save_prediction(
                patient_id=current_user.id,
                doctor_id=doctor_id,
                service_type=result["service_type"],
                result_label=result["result_label"],
                confidence=result.get("confidence"),
            )
            if doctor_id:
                cache.delete_memoized(get_doctor_stats, doctor_id)
        return render_template(
            "ai-services/UncooperativeBehaviorPrediction/UncooperativeBehaviorPrediction_results.html",
            **result,
        )
    return render_template(
        "ai-services/UncooperativeBehaviorPrediction/UncooperativeBehaviorPrediction_form.html",
        SITE_KEY=Config.RECAPTCHA_SITE_KEY,
    )


@ai_bp.route("/caries", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour")
def caries_form():
    if request.method == "POST":
        token = request.form.get("g-recaptcha-response", "")
        if not _verify_recaptcha(token):
            return (
                "<div class='result-error'>"
                "<p>Please complete the reCAPTCHA verification before submitting.</p>"
                "</div>",
                400,
            )
        file = request.files.get("image")
        if not file or not file.filename:
            return (
                "<div class='result-error'>"
                "<p>Please upload a dental image.</p>"
                "</div>",
                400,
            )
        allowed_ext = {"jpg", "jpeg", "png"}
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if ext not in allowed_ext:
            return (
                "<div class='result-error'>"
                "<p>Only JPG and PNG images are allowed.</p>"
                "</div>",
                400,
            )
        try:
            result = predict_caries(file)
        except Exception as exc:
            _log.error("Caries prediction failed: %s", exc)
            return (
                "<div class='result-error'>"
                "<p>An error occurred while processing the image. Please try again.</p>"
                "</div>",
                500,
            )
        prediction_id = None
        if current_user.role == "patient":
            doctor_id = getattr(current_user, "doctor_id", None)
            record = save_prediction(
                patient_id=current_user.id,
                doctor_id=doctor_id,
                service_type=result["service_type"],
                result_label=result["result_label"],
                confidence=result.get("confidence"),
            )
            save_caries_images(
                record.id,
                result["original_bytes"],
                result["img1_cv2"],
                result["img2_cv2"],
                result["img3_cv2"],
            )
            prediction_id = record.id
            if doctor_id:
                cache.delete_memoized(get_doctor_stats, doctor_id)
        return render_template(
            "ai-services/CariesDetection/CariesDetection_results.html",
            prediction_id=prediction_id,
            **result,
        )
    return render_template(
        "ai-services/CariesDetection/CariesDetection_form.html",
        SITE_KEY=Config.RECAPTCHA_SITE_KEY,
    )


_CARIES_ALLOWED_FILES = {"original.jpg", "result_model1.jpg", "result_model2.jpg", "result_model3.jpg"}


@ai_bp.route("/caries/image/<int:prediction_id>/<filename>")
@login_required
def download_caries_image(prediction_id, filename):
    if filename not in _CARIES_ALLOWED_FILES:
        abort(404)

    pred = Prediction.query.get_or_404(prediction_id)

    # Access control
    role = current_user.role
    if role == "patient":
        if pred.user_id != current_user.id:
            abort(403)
    elif role == "doctor_active":
        # Check the patient's current assigned doctor (more reliable than stored doctor_id)
        patient = User.query.get(pred.user_id)
        if not patient or patient.doctor_id != current_user.id:
            abort(403)
    elif role not in ("admin", "admin_doctor"):
        abort(403)

    # Confirm the requested file is actually stored
    stored = {
        "original.jpg": pred.original_image,
        "result_model1.jpg": pred.result_image_1,
        "result_model2.jpg": pred.result_image_2,
        "result_model3.jpg": pred.result_image_3,
    }
    if not stored.get(filename):
        abort(404)

    image_dir = os.path.join(
        os.path.dirname(__file__), "..", "..", "uploads", "caries", str(prediction_id)
    )
    return send_from_directory(os.path.abspath(image_dir), filename, as_attachment=True)


@ai_bp.route("/history")
@patient_required
def history():
    predictions = (
        Prediction.query
        .filter_by(user_id=current_user.id)
        .order_by(Prediction.created_at.desc())
        .all()
    )
    return render_template(
        "ai-services/predictions_history.html",
        predictions=predictions,
        active_tab="ai",
    )


@ai_bp.route("/doctor/patient/<int:patient_id>")
@doctor_required
def doctor_patient_predictions(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    predictions = (
        Prediction.query
        .filter_by(user_id=patient_id)
        .order_by(Prediction.created_at.desc())
        .all()
    )
    return render_template(
        "ai-services/doctor_patient_predictions.html",
        patient=patient,
        predictions=predictions,
        active_tab="ai",
    )
