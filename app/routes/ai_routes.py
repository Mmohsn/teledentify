import json
import logging
import urllib.parse
import urllib.request

import os
from flask import Blueprint, render_template, request, abort, send_from_directory

_log = logging.getLogger(__name__)
from flask_login import login_required, current_user
from ..services.prediction_service import (
    predict_anxiety, predict_behavior,
    predict_caries, predict_crown_missing_batch,
    run_crown_missing_batch,
    save_prediction, save_caries_images,
    compute_majority_vote, compute_crown_missing_vote,
)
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


_ANGLE_NAMES = ["Front", "Right Side", "Left Side", "Upper Occlusal", "Lower Occlusal"]
_ALLOWED_EXT = {"jpg", "jpeg", "png"}
_MIN_ANGLES = 3
_MAX_IMAGE_BYTES = 10 * 1024 * 1024   # 10 MB per image


def _valid_image_file(file) -> bool:
    if not file or not file.filename:
        return False
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    return ext in _ALLOWED_EXT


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

        import io
        import numpy as np
        import cv2 as _cv2
        from werkzeug.datastructures import FileStorage

        # Which analysis mode did the user choose?
        analysis_mode = request.form.get("analysis_mode", "caries")
        if analysis_mode not in ("caries", "crown_missing"):
            analysis_mode = "caries"

        # Collect uploaded angle files (angle_1 … angle_5)
        uploaded = {}
        for i in range(1, 6):
            f = request.files.get(f"angle_{i}")
            if _valid_image_file(f):
                uploaded[i] = f

        if len(uploaded) < _MIN_ANGLES:
            return (
                "<div class='result-error'>"
                f"<p>Please upload at least {_MIN_ANGLES} dental angle images.</p>"
                "</div>",
                400,
            )

        ordered_indices = [i for i in range(1, 6) if i in uploaded]

        # Read all bytes once — FileStorage streams cannot be re-read
        raw_bytes_map = {}
        for i in ordered_indices:
            raw = uploaded[i].read()
            if len(raw) > _MAX_IMAGE_BYTES:
                return (
                    "<div class='result-error'>"
                    f"<p>Image for angle {i} exceeds the 10 MB size limit. "
                    "Please upload a smaller file.</p>"
                    "</div>",
                    400,
                )
            raw_bytes_map[i] = raw

        # ── Branch: Crown & Missing mode ──────────────────────────────────────
        if analysis_mode == "crown_missing":
            raw_list = [raw_bytes_map[i] for i in ordered_indices]
            batch_results = predict_crown_missing_batch(raw_list)

            angle_results = []
            for i, result in zip(ordered_indices, batch_results):
                if result is None:
                    _log.error("Crown/missing prediction failed for angle %d", i)
                    continue
                result["angle_index"] = i
                result["angle_name"]  = _ANGLE_NAMES[i - 1]
                result["positive"]    = result.get("c_missing", 0) > 0 or result.get("c_crowns", 0) > 0
                angle_results.append(result)

            if not angle_results:
                return (
                    "<div class='result-error'>"
                    "<p>An error occurred while processing the images. Please try again.</p>"
                    "</div>",
                    500,
                )

            vote = compute_crown_missing_vote(angle_results)

            prediction_id = None
            if current_user.role == "patient":
                doctor_id = getattr(current_user, "doctor_id", None)
                record = save_prediction(
                    patient_id=current_user.id,
                    doctor_id=doctor_id,
                    service_type="crown_missing",
                    result_label=vote["result_label"],
                    confidence=None,
                )
                angle_data = [
                    (r["original_bytes"], r["img_composite_cv2"])
                    for r in angle_results
                ]
                save_caries_images(record.id, angle_data)
                prediction_id = record.id
                if doctor_id:
                    cache.delete_memoized(get_doctor_stats, doctor_id)

            return render_template(
                "ai-services/CariesDetection/CariesDetection_results.html",
                prediction_id=prediction_id,
                angle_results=angle_results,
                analysis_mode="crown_missing",
                **vote,
            )

        # ── Branch: Caries & Fillings mode (default) ──────────────────────────
        angle_results = []
        failed_angles = []
        for i in ordered_indices:
            try:
                fake_file = FileStorage(
                    stream=io.BytesIO(raw_bytes_map[i]),
                    filename=uploaded[i].filename,
                    content_type=uploaded[i].content_type,
                )
                result = predict_caries(fake_file)
                result["angle_index"] = i
                result["angle_name"]  = _ANGLE_NAMES[i - 1]
                result["positive"]    = result.get("c_caries", 0) > 0
                angle_results.append(result)
            except Exception as exc:
                _log.error("Caries prediction failed for angle %d: %s", i, exc)
                failed_angles.append(i)

        if not angle_results:
            return (
                "<div class='result-error'>"
                "<p>An error occurred while processing the images. Please try again.</p>"
                "</div>",
                500,
            )

        vote = compute_majority_vote(angle_results)

        prediction_id = None
        if current_user.role == "patient":
            doctor_id = getattr(current_user, "doctor_id", None)
            record = save_prediction(
                patient_id=current_user.id,
                doctor_id=doctor_id,
                service_type="caries",
                result_label=vote["result_label"],
                confidence=None,
            )
            angle_data = [
                (r["original_bytes"], r["img_composite_cv2"])
                for r in angle_results
            ]
            save_caries_images(record.id, angle_data)
            prediction_id = record.id
            if doctor_id:
                cache.delete_memoized(get_doctor_stats, doctor_id)

        return render_template(
            "ai-services/CariesDetection/CariesDetection_results.html",
            prediction_id=prediction_id,
            angle_results=angle_results,
            analysis_mode="caries",
            **vote,
        )
    return render_template(
        "ai-services/CariesDetection/CariesDetection_form.html",
        SITE_KEY=Config.RECAPTCHA_SITE_KEY,
    )


_CARIES_ALLOWED_FILES = {
    # Legacy single-image format
    "original.jpg", "result_composite.jpg",
    # Multi-angle format (angles 1–5)
    "original_1.jpg", "original_2.jpg", "original_3.jpg", "original_4.jpg", "original_5.jpg",
    "result_1.jpg", "result_2.jpg", "result_3.jpg", "result_4.jpg", "result_5.jpg",
}

# Map filename → Prediction column name (covers both legacy and multi-angle)
_CARIES_FILE_COL = {
    "original.jpg":       "original_image",
    "result_composite.jpg": "result_image_1",
    "original_1.jpg":    "original_image",
    "original_2.jpg":    "original_image_2",
    "original_3.jpg":    "original_image_3",
    "original_4.jpg":    "original_image_4",
    "original_5.jpg":    "original_image_5",
    "result_1.jpg":      "result_image_1",
    "result_2.jpg":      "result_image_2",
    "result_3.jpg":      "result_image_3",
    "result_4.jpg":      "result_image_4",
    "result_5.jpg":      "result_image_5",
}


@ai_bp.route("/image/<int:prediction_id>/<filename>")
@login_required
def download_caries_image(prediction_id, filename):
    """Serve stored angle images for caries and crown_missing predictions.

    Access control:
      patient      — own predictions only
      doctor_active — predictions belonging to their assigned patients only
      admin / admin_doctor — all predictions
    """
    if filename not in _CARIES_ALLOWED_FILES:
        abort(404)

    pred = Prediction.query.get_or_404(prediction_id)

    # Only serve image-based service types
    if pred.service_type not in ("caries", "crown_missing"):
        abort(404)

    # Access control
    role = current_user.role
    if role == "patient":
        if pred.user_id != current_user.id:
            abort(403)
    elif role == "doctor_active":
        patient = User.query.get(pred.user_id)
        if not patient or patient.doctor_id != current_user.id:
            abort(403)
    elif role not in ("admin", "admin_doctor"):
        abort(403)

    # Confirm the requested file is actually stored in the DB record
    col = _CARIES_FILE_COL.get(filename)
    if not col or not getattr(pred, col, None):
        abort(404)

    # Both caries and crown_missing images are stored under uploads/caries/{id}/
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
