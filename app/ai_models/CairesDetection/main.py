import cv2
from pathlib import Path
from ultralytics import YOLO

# Import prediction functions
from models.model1 import predict_model1 
from models.model2 import predict_model2 
from models.model3 import predict_model3
import random

random_number  = random.randrange(0,99999,1)
output_dir=Path("outputs")

def main():

    print("=" * 60)
    print("Multi-Model Dental Detection System")
    print("=" * 60)

    image_path = input("Enter image path: ").strip()

    if not Path(image_path).exists():
        print("[ERROR] Image not found.")
        return
    print("=" * 60)
    print("\n[INFO] Loading models...")
    model1 = YOLO("weights/model1.pt")
    model2 = YOLO("weights/model2.pt")
    model3 = YOLO("weights/model3.pt")
    print("[SUCCESS] All models loaded successfully.\n")
    print("=" * 60)

    # ─────────────────────────────────────
    # Run Model 1 
    # ─────────────────────────────────────
    print("========== Running Model 1 ==========")

    img1 = predict_model1(
        image_path=image_path,
        model=model1,
        conf=0.25,
    )

    out1 =  output_dir / f"output_model1_{str(random_number)}.jpg"
    cv2.imwrite(str(out1), img1)
    print(f"[INFO] Model 1 Output Saved → {out1}\n")
    # ─────────────────────────────────────
    # Run Model 2 
    # ─────────────────────────────────────
    print("========== Running Model 2 ==========")

    img2 = predict_model2(
        image_path=image_path,
        model=model2,
        conf=0.25,
        save=False,
        show=False
    )

    out2 =  output_dir / f"output_model2_{str(random_number)}.jpg"
    cv2.imwrite(str(out2), img2)
    print(f"[INFO] Model 2 Output Saved → {out2}\n")
    # ─────────────────────────────────────
    # Run Model 3 
    # ─────────────────────────────────────
    print("========== Running Model 3 ==========")
    try:
        custom_names = {0: "Caries", 1: "Caries"}
        result3 = predict_model3(
            image_path=image_path,
            model=model3,
            conf=0.25,
            class_name_override=custom_names
        )

        img3 = result3["annotated_image"]
        out3 =  output_dir / f"output_model3_{str(random_number)}.jpg"
        cv2.imwrite(str(out3), img3)
        print(f"[INFO] Model 3 Output Saved → {out3}\n")
    except Exception as e:
                print(f"\n[ERROR] {e}")
    print("=" * 60)
    print("All models executed successfully.")
    print("3 output images generated.")
    print("=" * 60)
    input("Press Enter to exit...")


    
if __name__ == "__main__":
    main()