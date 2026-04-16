"""
teeth_detector.py
-----------------
Production-ready inference module for Children Teeth Detection.
Classes : crown (0), missing (1)
Model   : YOLOv8s exported to ONNX

Usage:
    from teeth_detector import TeethDetector

    detector = TeethDetector("best.onnx")

    # Single image
    report = detector.predict(["patient_img1.jpg"])

    # Multiple images — consensus mode
    report = detector.predict(["img1.jpg", "img2.jpg", "img3.jpg"])

    # With visualisation saved to disk
    report = detector.predict(["img1.jpg", "img2.jpg"], save_viz="output.jpg")
"""

from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

# ── Standard library ──────────────────────────────────────────────────────────
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# ── Numerical ─────────────────────────────────────────────────────────────────
import numpy as np

# ── Image ─────────────────────────────────────────────────────────────────────
try:
    import cv2
    _CV2_AVAILABLE = True
except ImportError:
    _CV2_AVAILABLE = False

from PIL import Image, ImageDraw, ImageFont

# ── ONNX Runtime ──────────────────────────────────────────────────────────────
try:
    import onnxruntime as ort
except ImportError:
    raise ImportError(
        "onnxruntime is required. Install it with:\n"
        "  pip install onnxruntime          # CPU only\n"
        "  pip install onnxruntime-gpu      # GPU support"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Configuration
# ══════════════════════════════════════════════════════════════════════════════

CLASS_NAMES = ["filled", "missing"]

# Confidence thresholds (calibrated on validation set)
CONFIRM_THRESHOLD   = 0.40   # avg_conf >= this  → confirmed
UNCERTAIN_THRESHOLD = 0.20   # avg_conf in band   → ask for more images
# avg_conf < UNCERTAIN_THRESHOLD → not detected

# Per-class detection thresholds (stricter for missing to reduce false positives)
PER_CLASS_CONF = {
    "filled"  : 0.35,
    "missing": 0.25,
}

NMS_IOU_THRESHOLD  = 0.45
INPUT_SIZE         = 640      # must match training imgsz

# Visualisation colours  (BGR for cv2, RGB for PIL)
COLOURS_RGB = {
    "filled"  : (76,  114, 176),   # blue
    "missing": (221, 132,  66),   # orange
}


# ══════════════════════════════════════════════════════════════════════════════
# Data classes
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Detection:
    cls_id    : int
    cls_name  : str
    confidence: float
    # Normalised [0,1] bounding box  x1 y1 x2 y2
    box_norm  : List[float]


@dataclass
class ClassResult:
    cls_name        : str
    status          : str          # 'confirmed' | 'uncertain' | 'not_detected'
    avg_confidence  : float
    max_confidence  : float
    detections_count: int
    images_with_det : int


@dataclass
class PatientReport:
    n_images       : int
    results        : dict                    # cls_name → ClassResult
    ask_more_images: bool
    is_preliminary : bool                    # True when only 1 image passed
    inference_ms   : float
    per_image_dets : List[List[Detection]]   # raw detections per image
    image_paths    : List[str]


# ══════════════════════════════════════════════════════════════════════════════
# ONNX pre/post processing helpers
# ══════════════════════════════════════════════════════════════════════════════

def _letterbox(
    image: np.ndarray,
    target: int = INPUT_SIZE,
    colour: tuple = (114, 114, 114),
) -> tuple[np.ndarray, float, tuple[int, int]]:
    """
    Resize image with aspect-ratio preservation and pad to square.
    Returns (padded_image, scale, (pad_w, pad_h)).
    """
    h, w = image.shape[:2]
    scale = min(target / h, target / w)
    new_h, new_w = int(round(h * scale)), int(round(w * scale))

    image = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    pad_h = (target - new_h) / 2
    pad_w = (target - new_w) / 2
    top, bottom = int(round(pad_h - 0.1)), int(round(pad_h + 0.1))
    left, right = int(round(pad_w - 0.1)), int(round(pad_w + 0.1))

    image = cv2.copyMakeBorder(
        image, top, bottom, left, right,
        cv2.BORDER_CONSTANT, value=colour
    )
    return image, scale, (pad_w, pad_h)


def _preprocess(image_path: str) -> tuple[np.ndarray, float, tuple, tuple]:
    """
    Load and preprocess one image for ONNX inference.
    Returns (blob, scale, pad, original_shape).
    """
    img_pil = Image.open(image_path).convert("RGB")
    orig_shape = (img_pil.height, img_pil.width)

    if _CV2_AVAILABLE:
        img_np = np.array(img_pil)
        img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
        padded, scale, pad = _letterbox(img_bgr, INPUT_SIZE)
        padded_rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    else:
        img_np = np.array(img_pil.resize((INPUT_SIZE, INPUT_SIZE)))
        scale  = INPUT_SIZE / max(orig_shape)
        pad    = (0, 0)
        padded_rgb = img_np

    blob = padded_rgb.astype(np.float32) / 255.0          # normalise
    blob = np.transpose(blob, (2, 0, 1))[np.newaxis, ...]  # HWC → 1CHW
    return blob, scale, pad, orig_shape


def _preprocess_array(img_bgr: np.ndarray) -> tuple[np.ndarray, float, tuple, tuple]:
    """
    Preprocess a cv2 BGR numpy array for ONNX inference (no file I/O).
    Returns (blob, scale, pad, original_shape).
    """
    orig_shape = (img_bgr.shape[0], img_bgr.shape[1])   # (H, W)
    padded, scale, pad = _letterbox(img_bgr, INPUT_SIZE)
    padded_rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    blob = padded_rgb.astype(np.float32) / 255.0
    blob = np.transpose(blob, (2, 0, 1))[np.newaxis, ...]  # HWC → 1CHW
    return blob, scale, pad, orig_shape


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thresh: float) -> List[int]:
    """CPU non-maximum suppression."""
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep  = []

    while order.size > 0:
        i = order[0]
        keep.append(int(i))
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou   = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        order = order[1:][iou <= iou_thresh]

    return keep


def _postprocess(
    output     : np.ndarray,
    orig_shape : tuple,
    scale      : float,
    pad        : tuple,
    conf_thresh: float = 0.25,
    iou_thresh : float = NMS_IOU_THRESHOLD,
) -> List[Detection]:
    """
    Decode YOLOv8 ONNX output → list of Detection objects.
    Output shape: (1, 6+, num_anchors)  →  (cx, cy, w, h, cls0_conf, cls1_conf, ...)
    """
    pred = output[0]             # (6, num_anchors)  or  (num_anchors, 6)
    if pred.shape[0] < pred.shape[1]:
        pred = pred.T            # ensure shape (num_anchors, 4+num_classes)

    boxes_cxcywh = pred[:, :4]
    class_scores = pred[:, 4:]   # shape (num_anchors, num_classes)

    # Best class per anchor
    cls_ids    = np.argmax(class_scores, axis=1)
    confidences= np.max(class_scores,   axis=1)

    # Filter by base confidence
    mask = confidences >= conf_thresh
    if mask.sum() == 0:
        return []

    boxes_cxcywh = boxes_cxcywh[mask]
    confidences  = confidences[mask]
    cls_ids      = cls_ids[mask]

    # cx cy w h → x1 y1 x2 y2  (still in padded-image pixel space)
    x1 = boxes_cxcywh[:, 0] - boxes_cxcywh[:, 2] / 2
    y1 = boxes_cxcywh[:, 1] - boxes_cxcywh[:, 3] / 2
    x2 = boxes_cxcywh[:, 0] + boxes_cxcywh[:, 2] / 2
    y2 = boxes_cxcywh[:, 1] + boxes_cxcywh[:, 3] / 2
    boxes_xyxy = np.stack([x1, y1, x2, y2], axis=1)

    # NMS
    keep = _nms(boxes_xyxy, confidences, iou_thresh)
    boxes_xyxy  = boxes_xyxy[keep]
    confidences = confidences[keep]
    cls_ids     = cls_ids[keep]

    # Remove padding and undo scale → original image pixel space
    pad_w, pad_h = pad
    orig_h, orig_w = orig_shape

    boxes_xyxy[:, [0, 2]] = (boxes_xyxy[:, [0, 2]] - pad_w) / scale
    boxes_xyxy[:, [1, 3]] = (boxes_xyxy[:, [1, 3]] - pad_h) / scale
    boxes_xyxy = np.clip(boxes_xyxy, 0, [orig_w, orig_h, orig_w, orig_h])

    # Normalise to [0, 1]
    boxes_norm = boxes_xyxy / [orig_w, orig_h, orig_w, orig_h]

    detections = []
    for i in range(len(keep)):
        cls_id   = int(cls_ids[i])
        cls_name = CLASS_NAMES[cls_id] if cls_id < len(CLASS_NAMES) else str(cls_id)
        detections.append(Detection(
            cls_id    = cls_id,
            cls_name  = cls_name,
            confidence= float(confidences[i]),
            box_norm  = boxes_norm[i].tolist(),
        ))

    return detections


# ══════════════════════════════════════════════════════════════════════════════
# Main detector class
# ══════════════════════════════════════════════════════════════════════════════

class TeethDetector:
    """
    Production inference class for children teeth crown/missing detection.

    Parameters
    ----------
    model_path          : Path to best.onnx
    confirm_threshold   : avg confidence to confirm a finding (default 0.65)
    uncertain_threshold : avg confidence to flag uncertain (default 0.40)
    per_class_conf      : dict of per-class detection thresholds
    iou_threshold       : NMS IoU threshold (default 0.45)
    use_gpu             : Use CUDA execution provider if available
    """

    def __init__(
        self,
        model_path         : str,
        confirm_threshold  : float = CONFIRM_THRESHOLD,
        uncertain_threshold: float = UNCERTAIN_THRESHOLD,
        per_class_conf     : dict  = None,
        iou_threshold      : float = NMS_IOU_THRESHOLD,
        use_gpu            : bool  = False,
    ):
        self.model_path          = Path(model_path)
        self.confirm_threshold   = confirm_threshold
        self.uncertain_threshold = uncertain_threshold
        self.per_class_conf      = per_class_conf or PER_CLASS_CONF
        self.iou_threshold       = iou_threshold

        if not self.model_path.exists():
            raise FileNotFoundError(f"Model not found: {self.model_path}")

        # ── ONNX session setup ─────────────────────────────────────────────
        providers = ["CPUExecutionProvider"]
        if use_gpu:
            available = ort.get_available_providers()
            if "CUDAExecutionProvider" in available:
                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                print("🚀 Using GPU (CUDA) for inference")
            else:
                print("⚠️  CUDA not available, falling back to CPU")

        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = (
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        )
        sess_options.intra_op_num_threads = 4

        self.session    = ort.InferenceSession(
            str(self.model_path),
            sess_options=sess_options,
            providers=providers,
        )
        self.input_name = self.session.get_inputs()[0].name
        print(f"✅ Model loaded: {self.model_path.name}")
        print(f"   Input  : {self.input_name}  {self.session.get_inputs()[0].shape}")
        print(f"   Outputs: {[o.name for o in self.session.get_outputs()]}")

    # ── Internal: single image inference ──────────────────────────────────

    def _infer_one(self, image_path: str) -> List[Detection]:
        """Run ONNX inference on a single image path."""
        blob, scale, pad, orig_shape = _preprocess(image_path)
        outputs = self.session.run(None, {self.input_name: blob})
        raw     = outputs[0]   # YOLOv8 ONNX primary output

        # Use the lowest per-class threshold as the base filter
        base_conf = min(self.per_class_conf.values()) * 0.8
        dets = _postprocess(raw, orig_shape, scale, pad,
                            conf_thresh=base_conf,
                            iou_thresh=self.iou_threshold)

        # Apply per-class threshold filter
        dets = [
            d for d in dets
            if d.confidence >= self.per_class_conf.get(d.cls_name, 0.50)
        ]
        return dets

    def infer_from_array(self, img_bgr: np.ndarray) -> List[Detection]:
        """Run ONNX inference on a cv2 BGR numpy array (no file I/O required).

        This is the preferred entry point when the image is already decoded in
        memory (e.g. inside a Flask request handler or another model pipeline).
        Returns the same list[Detection] as _infer_one().
        """
        blob, scale, pad, orig_shape = _preprocess_array(img_bgr)
        outputs  = self.session.run(None, {self.input_name: blob})
        raw      = outputs[0]
        base_conf = min(self.per_class_conf.values()) * 0.8
        dets = _postprocess(raw, orig_shape, scale, pad,
                            conf_thresh=base_conf,
                            iou_thresh=self.iou_threshold)
        dets = [
            d for d in dets
            if d.confidence >= self.per_class_conf.get(d.cls_name, 0.50)
        ]
        return dets

    def predict_from_arrays(
        self,
        imgs_bgr: List[np.ndarray],
        verbose : bool = False,
    ) -> "PatientReport":
        """Run multi-image consensus detection on a list of decoded cv2 BGR arrays.

        Equivalent to predict() but operates on already-decoded numpy arrays
        instead of file paths — no file I/O required.

        Parameters
        ----------
        imgs_bgr : list of cv2 BGR numpy arrays (one per dental angle)
        verbose  : if True, print the patient report to console

        Returns
        -------
        PatientReport with per_image_dets populated (index matches imgs_bgr).
        """
        if not imgs_bgr:
            raise ValueError("At least one image array is required.")

        t0 = time.perf_counter()

        all_dets: List[List[Detection]] = []
        for img in imgs_bgr:
            dets = self.infer_from_array(img)
            all_dets.append(dets)

        inference_ms = (time.perf_counter() - t0) * 1000

        results, ask_more = self._aggregate(all_dets)

        report = PatientReport(
            n_images        = len(imgs_bgr),
            results         = results,
            ask_more_images = ask_more,
            is_preliminary  = len(imgs_bgr) == 1,
            inference_ms    = round(inference_ms, 1),
            per_image_dets  = all_dets,
            image_paths     = [],   # no file paths in array mode
        )

        if verbose:
            self._print_report(report)

        return report

    # ── Internal: aggregate across images ─────────────────────────────────

    def _aggregate(
        self,
        all_dets: List[List[Detection]],
    ) -> tuple[dict, bool]:
        """
        Aggregate detections from multiple images using confidence averaging.
        Returns (results_dict, ask_more_images).
        """
        class_confidences: dict = defaultdict(list)

        for img_dets in all_dets:
            for det in img_dets:
                class_confidences[det.cls_name].append(det.confidence)

        results  = {}
        ask_more = False

        for cls_name in CLASS_NAMES:
            confs = class_confidences.get(cls_name, [])

            if not confs:
                status    = "not_detected"
                avg_conf  = 0.0
                max_conf  = 0.0
            else:
                avg_conf = float(np.mean(confs))
                max_conf = float(np.max(confs))

                if avg_conf >= self.confirm_threshold:
                    status = "confirmed"
                elif avg_conf >= self.uncertain_threshold:
                    status   = "uncertain"
                    ask_more = True
                else:
                    status = "not_detected"

            images_with_det = sum(
                1 for img_dets in all_dets
                if any(d.cls_name == cls_name for d in img_dets)
            )

            results[cls_name] = ClassResult(
                cls_name        = cls_name,
                status          = status,
                avg_confidence  = round(avg_conf, 4),
                max_confidence  = round(max_conf, 4),
                detections_count= len(confs),
                images_with_det = images_with_det,
            )

        return results, ask_more

    # ── Public: main predict entry point ──────────────────────────────────

    def predict(
        self,
        image_paths: List[str],
        save_viz   : Optional[str] = None,
        verbose    : bool          = True,
    ) -> PatientReport:
        """
        Run detection on one or more images of the same patient.

        Parameters
        ----------
        image_paths : list of image file paths (str or Path)
        save_viz    : if provided, save annotated image(s) to this path
        verbose     : print the patient report to console

        Returns
        -------
        PatientReport dataclass with full results
        """
        if not image_paths:
            raise ValueError("At least one image path is required.")

        image_paths = [str(p) for p in image_paths]

        # Validate all files exist before starting
        for p in image_paths:
            if not Path(p).exists():
                raise FileNotFoundError(f"Image not found: {p}")

        t0 = time.perf_counter()

        # ── Run inference on each image ────────────────────────────────────
        all_dets = []
        for path in image_paths:
            dets = self._infer_one(path)
            all_dets.append(dets)

        inference_ms = (time.perf_counter() - t0) * 1000

        # ── Aggregate ─────────────────────────────────────────────────────
        results, ask_more = self._aggregate(all_dets)

        report = PatientReport(
            n_images        = len(image_paths),
            results         = results,
            ask_more_images = ask_more,
            is_preliminary  = len(image_paths) == 1,
            inference_ms    = round(inference_ms, 1),
            per_image_dets  = all_dets,
            image_paths     = image_paths,
        )

        if verbose:
            self._print_report(report)

        if save_viz:
            self._save_visualisation(report, save_viz)

        return report

    # ── Reporting ─────────────────────────────────────────────────────────

    @staticmethod
    def _print_report(report: PatientReport) -> None:
        status_icon = {
            "confirmed"   : "✅",
            "uncertain"   : "⚠️ ",
            "not_detected": "❌",
        }

        print("\n" + "═" * 60)
        print(f"  🦷 TEETH DETECTION REPORT  —  {report.n_images} image(s)")
        print(f"  ⏱  Inference time: {report.inference_ms:.1f} ms")
        print("═" * 60)

        for cls_name, res in report.results.items():
            icon   = status_icon.get(res.status, "?")
            status = res.status.replace("_", " ").title()
            print(
                f"  {icon}  {cls_name.upper():<10}"
                f"  Status : {status:<14}"
                f"  Avg Conf : {res.avg_confidence:.1%}"
                f"  Max Conf : {res.max_confidence:.1%}"
                f"  Boxes : {res.detections_count}"
                f"  In {res.images_with_det}/{report.n_images} image(s)"
            )

        print("═" * 60)

        if report.is_preliminary:
            print("  ℹ️  PRELIMINARY — only 1 image provided.")
            print("      Capture a 2nd image for a confirmed result.")

        if report.ask_more_images:
            print("  ⚠️  UNCERTAIN findings detected.")
            print("  👉 Please provide additional images for confirmation.")
        elif not report.ask_more_images and not report.is_preliminary:
            print("  ✅ Result is CONFIRMED across multiple images.")

        print("═" * 60 + "\n")

    def _save_visualisation(
        self,
        report  : PatientReport,
        out_path: str,
    ) -> None:
        """
        Draw bounding boxes on all images and save a side-by-side composite.
        Works with PIL only (no cv2 dependency required).
        """
        annotated = []

        for img_path, dets in zip(report.image_paths, report.per_image_dets):
            img  = Image.open(img_path).convert("RGB")
            draw = ImageDraw.Draw(img)
            W, H = img.size

            for det in dets:
                x1n, y1n, x2n, y2n = det.box_norm
                x1, y1 = int(x1n * W), int(y1n * H)
                x2, y2 = int(x2n * W), int(y2n * H)
                colour = COLOURS_RGB.get(det.cls_name, (255, 0, 0))

                # Draw rectangle (3px thick)
                for t in range(3):
                    draw.rectangle(
                        [x1 - t, y1 - t, x2 + t, y2 + t],
                        outline=colour
                    )

                # Label background + text
                label = f"{det.cls_name} {det.confidence:.0%}"
                try:
                    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
                except Exception:
                    font = ImageFont.load_default()

                bbox_text = draw.textbbox((x1, y1 - 18), label, font=font)
                draw.rectangle(bbox_text, fill=colour)
                draw.text((x1, y1 - 18), label, fill=(255, 255, 255), font=font)

            # Add filename as caption
            caption_img = Image.new("RGB", (W, 30), color=(30, 30, 30))
            cap_draw    = ImageDraw.Draw(caption_img)
            try:
                cap_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
            except Exception:
                cap_font = ImageFont.load_default()
            cap_draw.text((5, 7), Path(img_path).name, fill=(220, 220, 220), font=cap_font)

            combined = Image.new("RGB", (W, H + 30))
            combined.paste(caption_img, (0, 0))
            combined.paste(img, (0, 30))
            annotated.append(combined)

        # Composite all images side by side
        total_w = sum(a.width for a in annotated)
        max_h   = max(a.height for a in annotated)
        canvas  = Image.new("RGB", (total_w, max_h), color=(20, 20, 20))

        x_offset = 0
        for ann in annotated:
            canvas.paste(ann, (x_offset, 0))
            x_offset += ann.width

        canvas.save(out_path, quality=95)
        print(f"💾 Visualisation saved → {out_path}")

    # ── Convenience: result as plain dict ─────────────────────────────────

    def predict_as_dict(
        self,
        image_paths: List[str],
        save_viz   : Optional[str] = None,
        verbose    : bool          = True,
    ) -> dict:
        """
        Same as predict() but returns a plain JSON-serialisable dict.
        Useful for REST APIs.
        """
        report = self.predict(image_paths, save_viz=save_viz, verbose=verbose)

        return {
            "n_images"       : report.n_images,
            "is_preliminary" : report.is_preliminary,
            "ask_more_images": report.ask_more_images,
            "inference_ms"   : report.inference_ms,
            "results": {
                cls_name: {
                    "status"          : res.status,
                    "avg_confidence"  : res.avg_confidence,
                    "max_confidence"  : res.max_confidence,
                    "detections_count": res.detections_count,
                    "images_with_det" : res.images_with_det,
                }
                for cls_name, res in report.results.items()
            },
            "per_image_detections": [
                [
                    {
                        "cls_name"  : d.cls_name,
                        "confidence": round(d.confidence, 4),
                        "box_norm"  : [round(v, 4) for v in d.box_norm],
                    }
                    for d in img_dets
                ]
                for img_dets in report.per_image_dets
            ],
        }


# ══════════════════════════════════════════════════════════════════════════════
# CLI  —  python teeth_detector.py best.onnx img1.jpg img2.jpg
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys
    import json

    if len(sys.argv) < 3:
        print("Usage: python teeth_detector.py <best.onnx> <img1> [img2] [img3] ...")
        print("       python teeth_detector.py best.onnx patient1.jpg patient2.jpg --save viz.jpg")
        sys.exit(1)

    args       = sys.argv[1:]
    model_path = args[0]
    save_path  = None

    if "--save" in args:
        idx       = args.index("--save")
        save_path = args[idx + 1]
        args      = [a for i, a in enumerate(args) if i != idx and i != idx + 1]

    image_paths = args[1:]

    detector = TeethDetector(model_path, use_gpu=False)
    result   = detector.predict_as_dict(image_paths, save_viz=save_path)

    print("\n📄 JSON result:")
    print(json.dumps(result, indent=2))