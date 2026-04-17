import base64
import logging
import math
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


# ── Crown / Missing ONNX model (TeethDetector) ───────────────

_teeth_detector = None
_teeth_lock = threading.Lock()

_clip_filter      = None
_clip_filter_lock = threading.Lock()


def _get_clip_filter():
    """Lazy-load the ClipCariesFilter with double-checked locking.

    Returns None silently if the clip package is not installed or reference
    images have not been placed in the references/ directories yet — the
    caller falls back to using raw Roboflow predictions in that case.
    """
    global _clip_filter
    if _clip_filter is None:
        with _clip_filter_lock:
            if _clip_filter is None:
                try:
                    from app.ai_models.CairesDetection.models.clip_filter import (
                        EmbeddingEngine,
                        ReferenceManager,
                        ClipCariesFilter,
                        _CLIP_CONFIG,
                        _REFS_BASE,
                        _CACHE_PATH,
                    )
                    engine  = EmbeddingEngine(_CLIP_CONFIG["clip_model"])
                    ref_mgr = ReferenceManager(engine)
                    ref_mgr.load_or_compute(
                        _REFS_BASE / "caries",
                        _REFS_BASE / "crowns",
                        _CACHE_PATH,
                    )
                    _clip_filter = ClipCariesFilter(engine, ref_mgr, _CLIP_CONFIG)
                    _log.info("CLIP caries filter loaded (%s).", _CLIP_CONFIG["clip_model"])
                except Exception as exc:
                    _log.warning(
                        "CLIP filter not available (%s) — crown false-positive "
                        "filtering disabled.",
                        exc,
                    )
                    # Store a sentinel so we don't retry on every request
                    _clip_filter = False  # type: ignore[assignment]
    return _clip_filter if _clip_filter else None


def _get_teeth_detector():
    """Lazy-load the TeethDetector (crown_missing.onnx) with double-checked locking.

    Uses importlib so the standalone teeth_detector module can be imported
    without making the ai_models directory a package.

    The module is registered in sys.modules before exec_module() is called so
    that Python's dataclass / type-hint machinery can resolve
    sys.modules['teeth_detector'].__dict__ correctly at runtime.
    """
    global _teeth_detector
    if _teeth_detector is None:
        with _teeth_lock:
            if _teeth_detector is None:
                import importlib.util
                import sys
                _module_path = os.path.join(
                    os.path.dirname(__file__), "..", "ai_models",
                    "CairesDetection", "models", "teeth_detector.py",
                )
                _onnx_path = os.path.join(
                    os.path.dirname(__file__), "..", "ai_models",
                    "CairesDetection", "weights", "crown_missing.onnx",
                )
                spec = importlib.util.spec_from_file_location(
                    "teeth_detector", os.path.abspath(_module_path)
                )
                mod = importlib.util.module_from_spec(spec)
                # Register BEFORE exec_module so that @dataclass and type-hint
                # resolution can find the module via sys.modules["teeth_detector"].
                sys.modules["teeth_detector"] = mod
                try:
                    spec.loader.exec_module(mod)
                except Exception:
                    # Remove the broken entry so the next call retries cleanly.
                    sys.modules.pop("teeth_detector", None)
                    raise
                _teeth_detector = mod.TeethDetector(os.path.abspath(_onnx_path))
                _log.info("Crown/Missing ONNX model (TeethDetector) loaded.")
    return _teeth_detector


# ── Composite image helpers ───────────────────────────────────

# BGR color palette for composite image
_COLOR_CARIES  = (30,  30, 220)   # Red
_COLOR_MISSING = (0,  140, 255)   # Orange
_COLOR_FILLING = (220, 100,  0)   # Blue
_COLOR_CROWN   = (160, 160, 160)  # Silver/Gray

# IoU threshold used to decide "this caries box is actually a crown"
_CROWN_SUPPRESS_IOU = 0.45


def _iou(a, b):
    """IoU between two (x1,y1,x2,y2,conf) tuples."""
    ix1 = max(a[0], b[0]); iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2]); iy2 = min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _nms_caries(boxes_confs, iou_threshold=0.5):
    """NMS on list of (x1,y1,x2,y2,conf). Keeps highest-confidence box per region."""
    if not boxes_confs:
        return []
    boxes_confs = sorted(boxes_confs, key=lambda b: b[4], reverse=True)
    kept = []
    while boxes_confs:
        best = boxes_confs.pop(0)
        kept.append(best)
        boxes_confs = [b for b in boxes_confs if _iou(best, b) < iou_threshold]
    return kept


def _crown_dets_to_pixel_boxes(crown_dets, W, H):
    """Convert TeethDetector Detection objects (normalized box_norm) to absolute pixel boxes.

    Returns two lists of (x1, y1, x2, y2, conf):
        crown_boxes   — detected crowns/implants
        teeth_missing — missing-tooth detections from TeethDetector
    """
    crown_boxes   = []
    teeth_missing = []
    for det in (crown_dets or []):
        x1n, y1n, x2n, y2n = det.box_norm
        x1 = int(max(x1n * W, 0));  y1 = int(max(y1n * H, 0))
        x2 = int(min(x2n * W, W));  y2 = int(min(y2n * H, H))
        entry = (x1, y1, x2, y2, float(det.confidence))
        if det.cls_name in ("crown", "filled"):  # model uses "filled" for crown/implant teeth
            crown_boxes.append(entry)
        elif det.cls_name == "missing":
            teeth_missing.append(entry)
    return crown_boxes, teeth_missing


def _build_composite_image(img, r1_result, roboflow_preds, r2_result, crown_dets=None):
    """Build one composite annotated image from all model outputs.

    Pipeline:
      1. Collect caries from Model 1 + Roboflow → pool → NMS → Red boxes
      2. Collect missing from Model 1 → Orange boxes
      3. Collect fillings from Model 2 → Blue boxes
      4. Collect crowns + missing from TeethDetector (crown_dets) → Silver boxes

    Conflict resolution (runs before drawing):
      • Any caries box whose IoU with a crown box ≥ _CROWN_SUPPRESS_IOU is silently
        dropped.  A confirmed crown cannot be active caries — crown wins always.
      • Missing boxes from Model 1 that overlap (IoU ≥ 0.5) with TeethDetector
        missing are deduplicated: the TeethDetector detection is kept (it is the
        specialist model for this class).

    Returns (annotated_img, caries_count, missing_count, fillings_count, crowns_count).
    """
    H, W = img.shape[:2]
    thickness  = max(2, int(min(W, H) / 350))
    font_scale = max(0.5, min(W, H) / 1000)
    font_thick = max(1, thickness - 1)

    # ── 1. Collect caries + missing from Model 1 ─────────────
    caries_boxes  = []   # (x1,y1,x2,y2,conf)
    missing_boxes = []
    if r1_result.boxes is not None and len(r1_result.boxes) > 0:
        xyxy    = r1_result.boxes.xyxy.cpu().numpy()
        classes = r1_result.boxes.cls.cpu().numpy().astype(int)
        confs   = r1_result.boxes.conf.cpu().numpy()
        for box, cls_id, conf in zip(xyxy, classes, confs):
            x1, y1, x2, y2 = map(int, box)
            if cls_id == 0:
                caries_boxes.append((x1, y1, x2, y2, float(conf)))
            elif cls_id == 1:
                missing_boxes.append((x1, y1, x2, y2, float(conf)))

    # ── 2. Collect caries from Roboflow (Model 3) ────────────
    for pred in roboflow_preds:
        x, y, w, h = pred["x"], pred["y"], pred["width"], pred["height"]
        x1, y1 = int(x - w / 2), int(y - h / 2)
        x2, y2 = int(x + w / 2), int(y + h / 2)
        caries_boxes.append((x1, y1, x2, y2, float(pred["confidence"])))

    # Within-class NMS: keep highest-confidence box when models agree on same region
    caries_boxes = _nms_caries(caries_boxes, iou_threshold=0.5)

    # ── 3. Collect fillings from Model 2 (class 0 only) ──────
    filling_boxes = []
    if r2_result.boxes is not None and len(r2_result.boxes) > 0:
        xyxy    = r2_result.boxes.xyxy.cpu().numpy()
        classes = r2_result.boxes.cls.cpu().numpy().astype(int)
        confs   = r2_result.boxes.conf.cpu().numpy()
        for box, cls_id, conf in zip(xyxy, classes, confs):
            if cls_id == 0:
                x1, y1, x2, y2 = map(int, box)
                filling_boxes.append((x1, y1, x2, y2, float(conf)))

    # ── 4. Crown model detections (normalized → pixel) ───────
    crown_boxes, teeth_missing_boxes = _crown_dets_to_pixel_boxes(crown_dets, W, H)

    # ── 5. Cross-model conflict resolution ───────────────────
    # Rule A — Caries suppression:
    #   Drop any caries box that substantially overlaps a crown box.
    #   Rationale: a prosthetic crown is not active caries; the gray color of the
    #   crown is the likely trigger for the false positive.
    if crown_boxes:
        caries_boxes = [
            cb for cb in caries_boxes
            if not any(_iou(cb, cr) >= _CROWN_SUPPRESS_IOU for cr in crown_boxes)
        ]

    # Rule B — Missing deduplication:
    #   Model 1 and TeethDetector may both fire on the same gap.
    #   Keep only TeethDetector's detection when they overlap (it is the specialist).
    if teeth_missing_boxes:
        missing_boxes = [
            mb for mb in missing_boxes
            if not any(_iou(mb, tm) >= 0.5 for tm in teeth_missing_boxes)
        ]
        missing_boxes = missing_boxes + teeth_missing_boxes

    # Apply NMS on the merged missing list to clean up any remaining duplicates
    missing_boxes = _nms_caries(missing_boxes, iou_threshold=0.5)

    # ── 6. Draw all boxes ─────────────────────────────────────
    def _draw_boxes(boxes, color, label_prefix):
        for (x1, y1, x2, y2, conf) in boxes:
            label = f"{label_prefix} {conf:.0%}"
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
            lt = max(y1 - th - 10, 0)
            cv2.rectangle(img, (x1, lt), (x1 + tw + 10, y1), color, -1)
            cv2.putText(img, label, (x1 + 5, y1 - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, font_scale, (255, 255, 255), font_thick, cv2.LINE_AA)

    # Draw crown boxes with a dark label so it reads on the silver background
    def _draw_crown_boxes(boxes):
        for (x1, y1, x2, y2, conf) in boxes:
            label = f"Crown {conf:.0%}"
            cv2.rectangle(img, (x1, y1), (x2, y2), _COLOR_CROWN, thickness, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
            lt = max(y1 - th - 10, 0)
            cv2.rectangle(img, (x1, lt), (x1 + tw + 10, y1), _COLOR_CROWN, -1)
            cv2.putText(img, label, (x1 + 5, y1 - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, font_scale, (30, 30, 30), font_thick, cv2.LINE_AA)

    _draw_boxes(caries_boxes,  _COLOR_CARIES,  "Caries")
    _draw_boxes(missing_boxes, _COLOR_MISSING, "Missing")
    _draw_boxes(filling_boxes, _COLOR_FILLING, "Filling")
    _draw_crown_boxes(crown_boxes)

    # ── 7. Legend (top-left) ──────────────────────────────────
    legend = []
    if caries_boxes:  legend.append(("Caries",  _COLOR_CARIES))
    if missing_boxes: legend.append(("Missing", _COLOR_MISSING))
    if filling_boxes: legend.append(("Filling", _COLOR_FILLING))
    if crown_boxes:   legend.append(("Crown",   _COLOR_CROWN))
    lx, ly = 10, 10
    for name, color in legend:
        cv2.rectangle(img, (lx, ly), (lx + 16, ly + 16), color, -1)
        text_color = (30, 30, 30) if color == _COLOR_CROWN else color
        cv2.putText(img, name, (lx + 22, ly + 13),
                    cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, font_thick, cv2.LINE_AA)
        ly += 26

    return img, len(caries_boxes), len(missing_boxes), len(filling_boxes), len(crown_boxes)


# ── Model 3: Roboflow caries confirmation API ─────────────────

_ROBOFLOW_MODEL_ID = "tooth-caries-test-21/1"
_ROBOFLOW_CONF    = 0.10
_ROBOFLOW_OVERLAP = 0.60


def _run_roboflow_caries(img_bgr):
    """Call Roboflow HTTP API directly (no SDK) and return (annotated_bgr_image, detection_count)."""
    import base64
    import requests as _requests
    from ..config import Config

    api_key = Config.ROBOFLOW_API_KEY
    if not api_key:
        _log.warning("ROBOFLOW_API_KEY not set — skipping model3 inference")
        return img_bgr.copy(), 0, []

    try:
        _, buf = cv2.imencode(".jpg", img_bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
        img_b64 = base64.b64encode(buf).decode("utf-8")

        resp = _requests.post(
            "https://detect.roboflow.com/tooth-caries-test-21/1",
            params={"api_key": api_key, "confidence": 10, "overlap": 60},
            data=img_b64,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        resp.raise_for_status()
        result = resp.json()
    except Exception as exc:
        _log.error("Roboflow inference failed: %s", exc)
        return img_bgr.copy(), 0, []

    predictions = result.get("predictions", [])

    # ── CLIP post-processing: filter out crown false positives ────
    try:
        cf = _get_clip_filter()
        if cf is not None and predictions:
            predictions, rejected = cf.filter_detections(img_bgr, predictions)
            _log.info(
                "[CLIP] %d kept, %d rejected as crown after filtering",
                len(predictions),
                len(rejected),
            )
    except Exception as _clip_exc:
        _log.warning("[CLIP] Filter error (%s) — using raw Roboflow predictions", _clip_exc)
    # ─────────────────────────────────────────────────────────────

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

    return annotated, len(predictions), predictions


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


def _build_teeth_detector_image(img, crown_dets):
    """Build an annotated image using only TeethDetector results (crown + missing).

    Called when TeethDetector found something on the image and we skip the
    caries-model pipeline entirely for that angle.

    Returns (annotated_img, c_caries, c_missing, c_fillings, c_crowns).
    """
    H, W = img.shape[:2]
    thickness  = max(2, int(min(W, H) / 350))
    font_scale = max(0.5, min(W, H) / 1000)
    font_thick = max(1, thickness - 1)

    crown_boxes, missing_boxes = _crown_dets_to_pixel_boxes(crown_dets, W, H)

    def _draw(boxes, color, label_prefix):
        for (x1, y1, x2, y2, conf) in boxes:
            label = f"{label_prefix} {conf:.0%}"
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thick)
            lt = max(y1 - th - 10, 0)
            cv2.rectangle(img, (x1, lt), (x1 + tw + 10, y1), color, -1)
            text_color = (30, 30, 30) if color == _COLOR_CROWN else (255, 255, 255)
            cv2.putText(img, label, (x1 + 5, y1 - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, font_thick, cv2.LINE_AA)

    _draw(crown_boxes,   _COLOR_CROWN,   "Crown")
    _draw(missing_boxes, _COLOR_MISSING, "Missing")

    # Legend
    legend = []
    if crown_boxes:   legend.append(("Crown",   _COLOR_CROWN))
    if missing_boxes: legend.append(("Missing", _COLOR_MISSING))
    lx, ly = 10, 10
    for name, color in legend:
        cv2.rectangle(img, (lx, ly), (lx + 16, ly + 16), color, -1)
        text_color = (30, 30, 30) if color == _COLOR_CROWN else color
        cv2.putText(img, name, (lx + 22, ly + 13),
                    cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, font_thick, cv2.LINE_AA)
        ly += 26

    return img, 0, len(missing_boxes), 0, len(crown_boxes)


def run_crown_missing_batch(imgs_bgr: list) -> list:
    """Run TeethDetector on all angle images at once (consensus mode).

    Accepts a list of decoded cv2 BGR numpy arrays (one per angle) and returns
    a parallel list of per-image Detection lists, e.g.:
        [[det, det, ...], [], [det], ...]

    Using a single batch call lets the model apply confidence aggregation across
    all angles before returning per-image bounding boxes, which produces more
    reliable crown/missing detections than N independent single-image calls.

    Returns an empty list-of-empty-lists of the same length on any failure so the
    rest of the pipeline continues gracefully.
    """
    try:
        detector = _get_teeth_detector()
        report = detector.predict_from_arrays(imgs_bgr, verbose=False)
        return report.per_image_dets   # list[list[Detection]], same length as imgs_bgr
    except Exception as exc:
        _log.warning("Crown/Missing batch inference failed (non-fatal): %s", exc)
        return [[] for _ in imgs_bgr]


def predict_caries(file_storage):
    """Run the caries/fillings pipeline on one uploaded image.

    Models:
      1  YOLO model1.pt  — Caries + Missing (from caries perspective)
      2  YOLO model2.pt  — Fillings
      3  Roboflow API    — Caries confirmation

    TeethDetector is NOT called here. Crown/missing detection is a separate
    mode selected by the user via the analysis_mode toggle.

    Returns a dict with base64-encoded annotated composite, per-class counts,
    original bytes, and the annotated cv2 image (for optional disk storage).
    """
    raw_bytes = file_storage.read()
    file_bytes = np.frombuffer(raw_bytes, np.uint8)
    img = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode uploaded image")

    # Cap image dimensions — reduces memory without affecting detection quality
    _MAX_DIM = 1920
    h, w = img.shape[:2]
    if max(h, w) > _MAX_DIM:
        scale = _MAX_DIM / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_AREA)

    models = _get_caries_models()

    # Model 1 — Caries + Missing
    r1 = models["model1"].predict(source=img, conf=0.25, imgsz=1024, verbose=False)

    # Model 2 — Filling detection (ignores caries class)
    r2 = models["model2"].predict(source=img, conf=0.50, imgsz=1280, verbose=False)

    # Model 3 — Caries confirmation via Roboflow API
    _img3, m3_count, m3_preds = _run_roboflow_caries(img)

    # Build composite — no crown_dets, no conflict resolution needed
    img_composite, c_caries, c_missing, c_fillings, c_crowns = _build_composite_image(
        img.copy(), r1[0], m3_preds, r2[0], crown_dets=[]
    )

    result_label = f"Caries: {c_caries}, Missing: {c_missing}, Fillings: {c_fillings}"

    return {
        "service_type": "caries",
        "result_label": result_label,
        "confidence": None,
        "img_composite_b64": _encode_img(img_composite),
        "c_caries":   c_caries,
        "c_missing":  c_missing,
        "c_fillings": c_fillings,
        "c_crowns":   0,
        # For disk storage (used by route when user is a patient)
        "original_bytes":    raw_bytes,
        "img_composite_cv2": img_composite,
    }


def predict_crown_missing_batch(raw_bytes_list: list) -> list:
    """Run the crown/missing pipeline on a batch of pre-read image byte strings.

    Decodes all images, runs TeethDetector in consensus mode (all angles at once),
    then builds an annotated composite per image using _build_teeth_detector_image().

    Parameters
    ----------
    raw_bytes_list : list of bytes objects, one per angle (in order)

    Returns list of per-angle result dicts, parallel to raw_bytes_list.
    Angles that fail to decode are returned as None in the list.
    """
    imgs_bgr = []
    for raw in raw_bytes_list:
        arr = np.frombuffer(raw, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            _MAX_DIM = 1920
            h, w = img.shape[:2]
            if max(h, w) > _MAX_DIM:
                scale = _MAX_DIM / max(h, w)
                img = cv2.resize(img, (int(w * scale), int(h * scale)),
                                 interpolation=cv2.INTER_AREA)
        imgs_bgr.append(img)

    valid_imgs = [im for im in imgs_bgr if im is not None]
    if valid_imgs:
        per_img_dets = run_crown_missing_batch(valid_imgs)
    else:
        return [None] * len(raw_bytes_list)

    # Map valid-image detections back to original slots (including None slots)
    det_iter = iter(per_img_dets)
    results = []
    for raw, img in zip(raw_bytes_list, imgs_bgr):
        if img is None:
            results.append(None)
            continue
        crown_dets = next(det_iter)
        img_composite, c_caries, c_missing, c_fillings, c_crowns = _build_teeth_detector_image(
            img.copy(), crown_dets
        )
        result_label = f"Missing: {c_missing}, Crowns: {c_crowns}"
        results.append({
            "service_type": "crown_missing",
            "result_label": result_label,
            "confidence": None,
            "img_composite_b64": _encode_img(img_composite),
            "c_caries":   0,
            "c_missing":  c_missing,
            "c_fillings": 0,
            "c_crowns":   c_crowns,
            "original_bytes":    raw,
            "img_composite_cv2": img_composite,
        })
    return results


def compute_crown_missing_vote(results: list) -> dict:
    """Majority-vote summary for crown/missing mode.

    An angle is positive when it detected at least one missing tooth or crown.
    Majority = positive_count >= ceil(total / 2).
    """
    total = len(results)
    positive_count = sum(
        1 for r in results
        if r.get("c_missing", 0) > 0 or r.get("c_crowns", 0) > 0
    )
    majority = positive_count >= math.ceil(total / 2)
    verdict = "Crown/Missing Found" if majority else "All Clear"
    return {
        "majority_verdict":  verdict,
        "positive_count":    positive_count,
        "total_count":       total,
        "c_caries_total":    0,
        "c_missing_total":   sum(r.get("c_missing", 0) for r in results),
        "c_fillings_total":  0,
        "result_label":      f"Majority: {verdict} ({positive_count}/{total})",
    }


def compute_majority_vote(results: list) -> dict:
    """Compute majority-vote summary across per-angle predict_caries results.

    Verdict logic:
      • "Caries Detected"  — majority of angles have c_caries > 0
      • "All Clear"        — no active caries found
    Missing teeth and crowns are structural/restorative findings and do NOT
    trigger a "Caries Detected" verdict on their own.

    Majority = caries_positive_count >= ceil(total / 2).
    """
    total = len(results)
    # Only active caries contribute to the positive verdict.
    # Missing teeth detected by the crown/missing specialist model are a separate
    # structural finding — they must not be conflated with active decay.
    positive_count = sum(1 for r in results if r.get("c_caries", 0) > 0)
    majority = positive_count >= math.ceil(total / 2)
    verdict = "Caries Detected" if majority else "All Clear"
    return {
        "majority_verdict": verdict,
        "positive_count": positive_count,
        "total_count": total,
        "c_caries_total": sum(r.get("c_caries", 0) for r in results),
        "c_missing_total": sum(r.get("c_missing", 0) for r in results),
        "c_fillings_total": sum(r.get("c_fillings", 0) for r in results),
        "result_label": f"Majority: {verdict} ({positive_count}/{total})",
    }


# Column names for each angle index (1-based) — mirrors the Prediction model
_ORIG_COLS = {
    1: "original_image",
    2: "original_image_2",
    3: "original_image_3",
    4: "original_image_4",
    5: "original_image_5",
}
_RESULT_COLS = {
    1: "result_image_1",
    2: "result_image_2",
    3: "result_image_3",
    4: "result_image_4",
    5: "result_image_5",
}


def save_caries_images(prediction_id, angle_data: list):
    """Save original + composite images for each uploaded angle and update the DB record.

    Path: uploads/caries/{prediction_id}/
    Files: original_1.jpg … original_N.jpg, result_1.jpg … result_N.jpg

    angle_data: list of (original_bytes, composite_cv2) tuples, one per angle (1-based index).
    Errors are logged but never propagate — the textual prediction is already saved.
    """
    from flask import current_app
    try:
        upload_dir = os.path.join(
            current_app.root_path, "..", "uploads", "caries", str(prediction_id)
        )
        os.makedirs(upload_dir, exist_ok=True)

        record = Prediction.query.get(prediction_id)

        for idx, (original_bytes, img_composite) in enumerate(angle_data, start=1):
            orig_filename = f"original_{idx}.jpg"
            result_filename = f"result_{idx}.jpg"

            # Write files
            with open(os.path.join(upload_dir, orig_filename), "wb") as f:
                f.write(original_bytes)
            cv2.imwrite(os.path.join(upload_dir, result_filename), img_composite)

            # Update DB columns
            if record:
                setattr(record, _ORIG_COLS[idx], orig_filename)
                setattr(record, _RESULT_COLS[idx], result_filename)

        if record:
            db.session.commit()
            _log.info("Caries images saved for prediction %d (%d angles)", prediction_id, len(angle_data))

    except OSError as exc:
        _log.error("Failed to save caries images for prediction %d: %s", prediction_id, exc)
