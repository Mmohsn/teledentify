# predict_single_production.py

import time
from pathlib import Path
import cv2
import matplotlib.pyplot as plt
from ultralytics import YOLO

# ──────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────

CLASS_NAMES = {
    0: "Filling",
    1: "Caries"
}

CLASS_COLORS = {
    0: (0, 200, 255),   # Amber (Filling)
    1: (0, 60, 230)     # Red (Caries)
}

IGNORE_CLASS_ID = 1


# ──────────────────────────────────────────────
# Core Prediction Function
# ──────────────────────────────────────────────

def predict_model2(
    image_path: str,
    model: YOLO,
    conf: float = 0.50,
    imgsz: int = 1280,
    save: bool = True,
    show: bool = True
):

    image_path = Path(image_path)

    if not image_path.exists():
        raise FileNotFoundError(f"[ERROR] Image not found: {image_path}")

    image = cv2.imread(str(image_path))
    if image is None:
        raise ValueError("[ERROR] Failed to load image")

    h, w = image.shape[:2]

    print("\n[INFO] Starting inference...")
    print(f"[INFO] Image: {image_path.name}")
    print(f"[INFO] Resolution: {w} x {h}")
    print(f"[INFO] Confidence threshold: {conf}")

    # ── Inference ─────────────────────────────
    start = time.perf_counter()

    results = model.predict(
        source=image,
        conf=conf,
        imgsz=imgsz,
        verbose=False
    )

    inference_ms = (time.perf_counter() - start) * 1000
    result = results[0]

    filling_count = 0
    ignored_count = 0

    # Adaptive thickness & font scaling
    thickness = max(3, int(min(h, w) / 300))
    font_scale = max(0.8, min(h, w) / 900)

    if result.boxes is not None and len(result.boxes) > 0:

        boxes = result.boxes.xyxy.cpu().numpy()
        classes = result.boxes.cls.cpu().numpy().astype(int)
        scores = result.boxes.conf.cpu().numpy()

        print(f"[INFO] Total detections before filtering: {len(boxes)}")

        for idx, (box, cls_id, score) in enumerate(zip(boxes, classes, scores), 1):

            class_name = CLASS_NAMES.get(cls_id, str(cls_id))

            if cls_id == IGNORE_CLASS_ID:
                ignored_count += 1
                print(f"  [IGNORED] {class_name:<10} | {score:.2%}")
                continue

            filling_count += 1

            x1, y1, x2, y2 = map(int, box)
            color = CLASS_COLORS.get(cls_id, (200, 200, 200))

            print(f"  [DETECTED] Filling #{filling_count} | "
                  f"Confidence: {score:.2%} | "
                  f"BBox: ({x1},{y1},{x2},{y2})")

            # Draw bounding box
            cv2.rectangle(image, (x1, y1), (x2, y2), color, thickness)

            label = f"{class_name} {score:.2f}"

            (tw, th), _ = cv2.getTextSize(
                label,
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                thickness
            )

            cv2.rectangle(
                image,
                (x1, y1 - th - 12),
                (x1 + tw + 10, y1),
                color,
                -1
            )

            cv2.putText(
                image,
                label,
                (x1 + 5, y1 - 6),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                (255, 255, 255),
                thickness,
                lineType=cv2.LINE_AA
            )

    else:
        print("[INFO] No detections found.")

    print("\n[SUMMARY]")
    print(f"  Fillings Detected : {filling_count}")
    print(f"  Inference Time    : {inference_ms:.2f} ms")


    return image