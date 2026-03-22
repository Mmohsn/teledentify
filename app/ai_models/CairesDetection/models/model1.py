import cv2
import time
from pathlib import Path
from ultralytics import YOLO

CLASS_NAMES = {
    0: "Caries",
    1: "Missing",
}

CLASS_COLORS = {
    0: (50, 205, 114),   # Green
    1: (18, 156, 243),   # Orange
}


def predict_model1(
    image_path: str,
    model: YOLO,
    conf: float = 0.25,
    imgsz: int = 1024,
):
    """
    Production-ready visualization.
    """

    image_path = Path(image_path)

    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(f"Cannot read image: {image_path}")

    # If model path passed instead of loaded model
    if not isinstance(model, YOLO):
        model = YOLO(model)

    H, W = img.shape[:2]

    # Adaptive scaling for medical images
    thickness = max(3, int(min(H, W) / 350))
    font_scale = max(0.7, min(H, W) / 1000)
    font_thickness = max(2, thickness - 1)

    start = time.perf_counter()
    results = model.predict(
        source=img,
        conf=conf,
        imgsz=imgsz,
        verbose=False,
    )
    inference_ms = (time.perf_counter() - start) * 1000

    r = results[0]
    annotated = img.copy()

    caries_count = 0
    missing_count = 0

    if r.boxes is not None and len(r.boxes) > 0:
        boxes = r.boxes.xyxy.cpu().numpy()
        classes = r.boxes.cls.cpu().numpy().astype(int)
        scores = r.boxes.conf.cpu().numpy()

        print(f"[INFO] Total detections: {len(boxes)}")

        # Priority drawing (Caries on top)
        for priority in (0, 1):
            for box, cls_id, score in zip(boxes, classes, scores):
                if cls_id != priority:
                    continue

                x1, y1, x2, y2 = map(int, box)

                color = CLASS_COLORS.get(cls_id, (255, 255, 255))
                label = f"{CLASS_NAMES.get(cls_id)}  {score:.2f}"

                if cls_id == 0:
                    caries_count += 1
                else:
                    missing_count += 1

                # ───── Draw Thick Bounding Box ─────
                cv2.rectangle(
                    annotated,
                    (x1, y1),
                    (x2, y2),
                    color,
                    thickness,
                    lineType=cv2.LINE_AA,
                )

                # ───── Label Background ─────
                (tw, th), baseline = cv2.getTextSize(
                    label,
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    font_thickness,
                )

                label_top = max(y1 - th - baseline - 12, 0)

                cv2.rectangle(
                    annotated,
                    (x1, label_top),
                    (x1 + tw + 14, label_top + th + baseline + 8),
                    color,
                    -1,
                )

                # ───── Shadow Text (for contrast) ─────
                cv2.putText(
                    annotated,
                    label,
                    (x1 + 7, label_top + th + 2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    (0, 0, 0),
                    font_thickness + 1,
                    cv2.LINE_AA,
                )

                # ───── Main White Text ─────
                cv2.putText(
                    annotated,
                    label,
                    (x1 + 7, label_top + th + 2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    (255, 255, 255),
                    font_thickness,
                    cv2.LINE_AA,
                )

    else:
        print("[INFO] No detections found.")

    # ─────────────────────────────────────
    # Professional Summary Panel
    # ─────────────────────────────────────
    summary_text = (
        f"Caries: {caries_count}   |   Missing: {missing_count}   "
        f"|   Time: {inference_ms:.1f} ms"
    )

    cv2.rectangle(
        annotated,
        (0, 0),
        (W, 55),
        (30, 30, 30),
        -1,
    )

    cv2.putText(
        annotated,
        summary_text,
        (20, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )

    print("\n[SUMMARY]")
    print(f"  Caries Detected  : {caries_count}")
    print(f"  Missing Detected : {missing_count}")
    print(f"  Inference Time   : {inference_ms:.2f} ms")

    return annotated