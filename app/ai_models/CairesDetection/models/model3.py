import time
from pathlib import Path
import cv2
from ultralytics import YOLO

def predict_model3(
    image_path: str,
    model: YOLO,
    conf: float = 0.5,
    iou: float = 0.6,
    imgsz: int = 1024,
    draw: bool = True,
    class_name_override: dict | None = None
) -> dict:

    image_path = Path(image_path)

    if not image_path.exists():
        raise FileNotFoundError(f"[ERROR] Image not found: {image_path}")

    image = cv2.imread(str(image_path))
    if image is None:
        raise ValueError("[ERROR] Failed to load image")

    height, width = image.shape[:2]

    print("\n[INFO] Running inference...")
    print(f"[INFO] Image Resolution : {width} x {height}")
    print(f"[INFO] Confidence       : {conf}")
    print(f"[INFO] IoU Threshold    : {iou}")

    # ── Inference ─────────────────────────────
    start = time.perf_counter()
    results = model.predict(
        source=image,
        conf=conf,
        iou=iou,
        imgsz=imgsz,
        verbose=False
    )
    inference_ms = (time.perf_counter() - start) * 1000

    detections = []
    result = results[0]

    if result.boxes is not None and len(result.boxes):
        boxes = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        classes = result.boxes.cls.cpu().numpy().astype(int)

        print(f"[INFO] Detections Found: {len(boxes)}\n")

        for idx, (box, score, cls_id) in enumerate(zip(boxes, confs, classes), 1):
            x1, y1, x2, y2 = map(int, box)

            if class_name_override and cls_id in class_name_override:
                class_name = class_name_override[cls_id]
            else:
                class_name = model.names[int(cls_id)]

            detections.append({
                "class_id": int(cls_id),
                "class_name": class_name,
                "confidence": float(score),
                "bbox": [x1, y1, x2, y2]
            })

            print(f"  [{idx}] {class_name:<12} | Confidence: {score:.2%} | "
                  f"BBox: ({x1},{y1},{x2},{y2})")

            if draw:
                draw_detection(
                    image,
                    (x1, y1, x2, y2),
                    f"{class_name} {score:.2f}"
                )
    else:
        print("[INFO] No detections found.")

    print(f"\n[INFO] Inference Time: {inference_ms:.2f} ms")

    return {
        "image_path": str(image_path),
        "resolution": (width, height),
        "num_detections": len(detections),
        "detections": detections,
        "inference_ms": round(inference_ms, 2),
        "annotated_image": image
    }


# ──────────────────────────────────────────────
# Drawing Function
# ──────────────────────────────────────────────

def draw_detection(img, box, label, color=(0, 200, 255)):

    x1, y1, x2, y2 = box
    h, w = img.shape[:2]

    thickness = max(3, int(min(w, h) / 400))
    font_scale = max(0.7, min(w, h) / 1200)
    font_thickness = max(2, thickness - 1)

    cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)

    (tw, th), _ = cv2.getTextSize(
        label,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        font_thickness
    )

    label_top = max(y1 - th - 12, 0)

    cv2.rectangle(
        img,
        (x1, label_top),
        (x1 + tw + 14, y1),
        color,
        -1
    )

    cv2.putText(
        img,
        label,
        (x1 + 7, y1 - 6),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (255, 255, 255),
        font_thickness,
        cv2.LINE_AA
    )


