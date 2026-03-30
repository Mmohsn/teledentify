import base64
import logging
import os
import threading

import cv2
import numpy as np
from datetime import datetime, timezone
from flask_babel import lazy_gettext as _l
from ..utils.model_loader import ModelRegistry
from ..extensions import db
from ..models.prediction import Prediction

_log = logging.getLogger(__name__)


def save_prediction(patient_id, doctor_id, service_type, result_label, confidence):
    record = Prediction(
        user_id=patient_id,
        doctor_id=doctor_id,
        service_type=service_type,
        result_label=str(result_label),
        confidence=confidence,
        created_at=datetime.now(timezone.utc),
    )
    db.session.add(record)
    db.session.commit()
    return record


def _compute_confidence(model, x_scaled, pred):
    """Return max class probability, or None if predict_proba is unsupported."""
    if hasattr(model, "predict_proba"):
        try:
            proba = model.predict_proba(x_scaled)[0]
            return round(float(proba[pred]) * 100, 1)
        except Exception:
            pass
    return None

# All checkbox field names for the anxiety form
ANXIETY_CHECKBOX_FIELDS = [
    "smell_in_clinic_Scared", "strange_taste_Scared", "pinch_feeling_Scared",
    "numbness_Scared", "extraction_Scared", "wating_area_Ok", "wating_area_Scared",
    "smell_in_clinic_OK", "examination_Scared", "examination_OK",
    "dentist_cleaning_teeth_Scared", "dentist_cleaning_teeth_Happy",
    "BirthOrder_Middle", "shy_at_dentist", "doctor_mask_OK", "Pinch_Hand_Ok",
    "strange_taste_OK", "Hospital_National Guard", "laying_down_Scared",
]

# All checkbox field names for the behavior form
BEHAVIOR_CHECKBOX_FIELDS = [
    "expect_behaviour_Scared", "expect_behaviour_OK", "Expect_behav_2_group",
    "pinch_feeling_Scared", "Pinch_Hand_Ok", "sound_of_instrument_OK",
    "sound_of_instrument_Scared", "extraction_OK", "CC_Extraction",
    "F_La_Very anxious", "M_S_P_Slightly anxious", "M_Wr_Fairly anxious",
    "total_M_anxity_8", "F_tomorrow_Slightly anxious", "M_tomorrow_Fairly anxious",
    "MS_Married", "Hospital_National Guard",
]

ANXIETY_LABELS = {
    0: (
        _l("Low Anxiety"),
        _l("Your responses indicate low dental anxiety. You appear comfortable with most dental procedures."),
        [
            _l("Maintain regular dental check-ups every 6 months."),
            _l("Continue practicing good oral hygiene at home."),
            _l("Communicate openly with your dentist about any concerns."),
        ],
    ),
    1: (
        _l("High Anxiety"),
        _l("Your responses indicate elevated dental anxiety. This is common and manageable with the right support."),
        [
            _l("Talk to your dentist about your fears before treatment begins."),
            _l("Ask about sedation or comfort options available at the clinic."),
            _l("Practice deep breathing or relaxation exercises before appointments."),
            _l("Consider gradual exposure techniques with a dental professional."),
        ],
    ),
}

BEHAVIOR_LABELS = {
    0: (
        _l("Cooperative"),
        _l("The child is predicted to be cooperative during the dental visit."),
        [
            _l("Maintain a calm and positive environment throughout the visit."),
            _l("Praise the child for their cooperative behavior."),
            _l("Schedule short appointments to sustain comfort levels."),
        ],
    ),
    1: (
        _l("Uncooperative"),
        _l("The child may show uncooperative behavior during the dental visit."),
        [
            _l("Consider tell-show-do technique to familiarize the child with procedures."),
            _l("Use positive reinforcement and praise during the visit."),
            _l("Discuss behavior management or sedation options with the dentist."),
            _l("Involve the child in the process to reduce fear and build trust."),
        ],
    ),
}


def predict_anxiety(form_data):
    """
    Run dental anxiety prediction.
    Models are retrieved from ModelRegistry (loaded once at startup) — no I/O here.
    """
    model = ModelRegistry.get("anxiety_model")
    scaler = ModelRegistry.get("anxiety_scaler")
    features = ModelRegistry.get("anxiety_features")

    if model is None or scaler is None or features is None:
        raise RuntimeError("Anxiety model is not available. Please contact support.")

    # Build a row dict: checkboxes → 1 if submitted, 0 otherwise
    row = {field: 1 if form_data.get(field) else 0 for field in ANXIETY_CHECKBOX_FIELDS}
    row["losing_contorl"] = max(0.0, min(10.0, float(form_data.get("losing_contorl") or 0)))

    # Order columns exactly as the model expects via the saved feature list
    x = np.array([[row.get(f, 0) for f in features]])
    x_scaled = scaler.transform(x)
    pred = int(model.predict(x_scaled)[0])
    confidence = _compute_confidence(model, x_scaled, pred)

    label, explanation, tips = ANXIETY_LABELS.get(pred, ANXIETY_LABELS[0])
    return {"result_label": label, "explanation": explanation, "tips": tips,
            "confidence": confidence, "service_type": "anxiety"}


def predict_behavior(form_data):
    """
    Run uncooperative behavior prediction.
    Models are retrieved from ModelRegistry (loaded once at startup) — no I/O here.
    """
    model = ModelRegistry.get("behavior_model")
    scaler = ModelRegistry.get("behavior_scaler")
    features = ModelRegistry.get("behavior_features")

    if model is None or scaler is None or features is None:
        raise RuntimeError("Behavior model is not available. Please contact support.")

    row = {field: 1 if form_data.get(field) else 0 for field in BEHAVIOR_CHECKBOX_FIELDS}
    row["ChildNumber"] = max(0, min(20, int(float(form_data.get("ChildNumber") or 0))))
    row["Length"] = max(50.0, min(250.0, float(form_data.get("Length") or 50)))
    row["losing_contorl"] = max(0.0, min(10.0, float(form_data.get("losing_contorl") or 0)))

    x = np.array([[row.get(f, 0) for f in features]])
    x_scaled = scaler.transform(x)
    pred = int(model.predict(x_scaled)[0])
    confidence = _compute_confidence(model, x_scaled, pred)

    label, explanation, tips = BEHAVIOR_LABELS.get(pred, BEHAVIOR_LABELS[0])
    return {"result_label": label, "explanation": explanation, "tips": tips,
            "confidence": confidence, "service_type": "behavior"}


# ── Caries Detection (YOLO) ──────────────────────────────────

_caries_models = {}
_caries_lock = threading.Lock()


def _get_caries_models():
    """Load the 2 local YOLO caries detection models with thread-safe double-checked locking.
    Model 3 (caries confirmation) is handled by the Roboflow API — not loaded locally.
    """
    if not _caries_models:
        with _caries_lock:
            if not _caries_models:
                from ultralytics import YOLO
                base = os.path.join(
                    os.path.dirname(__file__), "..", "ai_models", "CairesDetection", "weights",
                )
                _caries_models["model1"] = YOLO(os.path.join(base, "model1.pt"))
                _caries_models["model2"] = YOLO(os.path.join(base, "model2.pt"))
                _log.info("Caries YOLO models loaded.")
    return _caries_models


# ── Model 3: Roboflow caries confirmation API ─────────────────

_ROBOFLOW_MODEL_ID = "tooth-caries-test-21/1"
_ROBOFLOW_CONF    = 0.50   # matches former model3 conf=0.50
_ROBOFLOW_OVERLAP = 0.60   # matches former model3 iou=0.6


def _run_roboflow_caries(img_bgr):
    """Call Roboflow HTTP API directly (no SDK) and return (annotated_bgr_image, detection_count)."""
    import base64
    import requests as _requests
    from ..config import Config

    api_key = Config.ROBOFLOW_API_KEY
    if not api_key:
        _log.warning("ROBOFLOW_API_KEY not set — skipping model3 inference")
        return img_bgr.copy(), 0

    try:
        _, buf = cv2.imencode(".jpg", img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
        img_b64 = base64.b64encode(buf).decode("utf-8")

        resp = _requests.post(
            "https://detect.roboflow.com/tooth-caries-test-21/1",
            params={"api_key": api_key, "confidence": 50, "overlap": 60},
            data=img_b64,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        resp.raise_for_status()
        result = resp.json()
    except Exception as exc:
        _log.error("Roboflow inference failed: %s", exc)
        return img_bgr.copy(), 0

    predictions = result.get("predictions", [])
    annotated = img_bgr.copy()
    H, W = annotated.shape[:2]
    thickness  = max(2, int(min(W, H) / 400))
    font_scale = max(0.5, min(W, H) / 1200)
    font_thick = max(1, thickness - 1)
    color = (0, 200, 255)

    for pred in predictions:
        x, y, w, h = pred["x"], pred["y"], pred["width"], pred["height"]
        conf_score = pred["confidence"]
        x1, y1 = int(x - w / 2), int(y - h / 2)
        x2, y2 = int(x + w / 2), int(y + h / 2)
        label = f"caries {conf_score * 100:.1f}%"
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
        lt = max(y1 - th - 12, 0)
        cv2.rectangle(annotated, (x1, lt), (x1 + tw + 14, y1), color, -1)
        cv2.putText(annotated, label, (x1 + 7, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, font_scale, (0, 0, 0), font_thick, cv2.LINE_AA)

    return annotated, len(predictions)


def _encode_img(cv2_img):
    """Encode a cv2 BGR image as a base64 JPEG string."""
    _, buf = cv2.imencode(".jpg", cv2_img)
    return base64.b64encode(buf).decode("ascii")


# ── Model 1: Caries + Missing ────────────────────────────────

_M1_NAMES = {0: "Caries", 1: "Missing"}
_M1_COLORS = {0: (50, 205, 114), 1: (18, 156, 243)}


def _annotate_model1(img, result):
    """Draw Model-1 detections. Returns (annotated_img, caries_count, missing_count)."""
    H, W = img.shape[:2]
    thickness = max(3, int(min(H, W) / 350))
    font_scale = max(0.7, min(H, W) / 1000)
    font_thick = max(2, thickness - 1)
    caries = missing = 0

    if result.boxes is not None and len(result.boxes) > 0:
        boxes = result.boxes.xyxy.cpu().numpy()
        classes = result.boxes.cls.cpu().numpy().astype(int)
        scores = result.boxes.conf.cpu().numpy()
        for box, cls_id, score in zip(boxes, classes, scores):
            x1, y1, x2, y2 = map(int, box)
            color = _M1_COLORS.get(cls_id, (255, 255, 255))
            label = f"{_M1_NAMES.get(cls_id, str(cls_id))}  {score:.2f}"
            if cls_id == 0:
                caries += 1
            else:
                missing += 1
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
            lt = max(y1 - th - baseline - 12, 0)
            cv2.rectangle(img, (x1, lt), (x1 + tw + 14, lt + th + baseline + 8), color, -1)
            cv2.putText(img, label, (x1 + 7, lt + th + 2), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (255, 255, 255), font_thick, cv2.LINE_AA)

    return img, caries, missing


# ── Model 2: Filling (ignores class 1) ───────────────────────

_M2_NAMES = {0: "Filling", 1: "Caries"}
_M2_COLORS = {0: (0, 200, 255), 1: (0, 60, 230)}
_M2_IGNORE = 1


def _annotate_model2(img, result):
    """Draw Model-2 detections (fillings only). Returns (annotated_img, filling_count)."""
    H, W = img.shape[:2]
    thickness = max(3, int(min(H, W) / 300))
    font_scale = max(0.8, min(H, W) / 900)
    fillings = 0

    if result.boxes is not None and len(result.boxes) > 0:
        boxes = result.boxes.xyxy.cpu().numpy()
        classes = result.boxes.cls.cpu().numpy().astype(int)
        scores = result.boxes.conf.cpu().numpy()
        for box, cls_id, score in zip(boxes, classes, scores):
            if cls_id == _M2_IGNORE:
                continue
            fillings += 1
            x1, y1, x2, y2 = map(int, box)
            color = _M2_COLORS.get(cls_id, (200, 200, 200))
            label = f"{_M2_NAMES.get(cls_id, str(cls_id))} {score:.2f}"
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
            cv2.rectangle(img, (x1, y1 - th - 12), (x1 + tw + 10, y1), color, -1)
            cv2.putText(img, label, (x1 + 5, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)

    return img, fillings


# ── Model 3: Caries confirmation ─────────────────────────────

_M3_CUSTOM = {0: "Caries", 1: "Caries"}


def _annotate_model3(img, result):
    """Draw Model-3 detections. Returns (annotated_img, detection_count)."""
    H, W = img.shape[:2]
    thickness = max(3, int(min(W, H) / 400))
    font_scale = max(0.7, min(W, H) / 1200)
    font_thick = max(2, thickness - 1)
    count = 0
    color = (0, 200, 255)

    if result.boxes is not None and len(result.boxes) > 0:
        boxes = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        classes = result.boxes.cls.cpu().numpy().astype(int)
        for box, score, cls_id in zip(boxes, confs, classes):
            count += 1
            x1, y1, x2, y2 = map(int, box)
            name = _M3_CUSTOM.get(cls_id, str(cls_id))
            label = f"{name} {score:.2f}"
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
            lt = max(y1 - th - 12, 0)
            cv2.rectangle(img, (x1, lt), (x1 + tw + 14, y1), color, -1)
            cv2.putText(img, label, (x1 + 7, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (255, 255, 255), font_thick, cv2.LINE_AA)

    return img, count


def predict_caries(file_storage):
    """Run all 3 caries detection models on an uploaded image file.

    Returns a dict with base64-encoded annotated images, detection counts,
    original bytes, and annotated cv2 images (for optional disk storage).
    """
    raw_bytes = file_storage.read()
    file_bytes = np.frombuffer(raw_bytes, np.uint8)
    img = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode uploaded image")

    # Cap image dimensions before inference — reduces memory and processing time
    # for very large photos without affecting detection quality (YOLO rescales anyway).
    _MAX_DIM = 1920
    h, w = img.shape[:2]
    if max(h, w) > _MAX_DIM:
        scale = _MAX_DIM / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_AREA)

    models = _get_caries_models()

    # Model 1 — Caries + Missing
    r1 = models["model1"].predict(source=img, conf=0.25, imgsz=1024, verbose=False)
    img1, m1_caries, m1_missing = _annotate_model1(img.copy(), r1[0])

    # Model 2 — Filling detection (ignores caries class)
    r2 = models["model2"].predict(source=img, conf=0.50, imgsz=1280, verbose=False)
    img2, m2_fillings = _annotate_model2(img.copy(), r2[0])

    # Model 3 — Caries confirmation via Roboflow API
    img3, m3_count = _run_roboflow_caries(img)

    result_label = f"Caries: {m1_caries}, Missing: {m1_missing}, Fillings: {m2_fillings}"

    return {
        "service_type": "caries",
        "result_label": result_label,
        "confidence": None,
        "img1_b64": _encode_img(img1),
        "img2_b64": _encode_img(img2),
        "img3_b64": _encode_img(img3),
        "m1_caries": m1_caries,
        "m1_missing": m1_missing,
        "m2_fillings": m2_fillings,
        "m3_count": m3_count,
        # For disk storage (used by route when user is a patient)
        "original_bytes": raw_bytes,
        "img1_cv2": img1,
        "img2_cv2": img2,
        "img3_cv2": img3,
    }


def save_caries_images(prediction_id, original_bytes, img1, img2, img3):
    """Save original + 3 annotated images to disk and update the Prediction record.

    Path: uploads/caries/{prediction_id}/
    Files: original.jpg, result_model1.jpg, result_model2.jpg, result_model3.jpg

    Errors are logged but never propagate — the textual prediction is already saved.
    """
    from flask import current_app
    try:
        upload_dir = os.path.join(current_app.root_path, "..", "uploads", "caries", str(prediction_id))
        os.makedirs(upload_dir, exist_ok=True)

        # Save original
        orig_path = os.path.join(upload_dir, "original.jpg")
        with open(orig_path, "wb") as f:
            f.write(original_bytes)

        # Save annotated results
        for filename, cv2_img in [
            ("result_model1.jpg", img1),
            ("result_model2.jpg", img2),
            ("result_model3.jpg", img3),
        ]:
            cv2.imwrite(os.path.join(upload_dir, filename), cv2_img)

        # Update DB record with relative filenames
        record = Prediction.query.get(prediction_id)
        if record:
            record.original_image = "original.jpg"
            record.result_image_1 = "result_model1.jpg"
            record.result_image_2 = "result_model2.jpg"
            record.result_image_3 = "result_model3.jpg"
            db.session.commit()
            _log.info("Caries images saved for prediction %d", prediction_id)

    except OSError as exc:
        _log.error("Failed to save caries images for prediction %d: %s", prediction_id, exc)
