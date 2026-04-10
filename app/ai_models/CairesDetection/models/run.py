from teeth_detector import TeethDetector

detector = TeethDetector("best.onnx")

# Single image — returns preliminary result
report = detector.predict(["test9.jpeg"])

# Multiple images — consensus mode
#report = detector.predict(["img4.jpg", "img5.jpg"])

# With visualisation saved
report = detector.predict(["test9.jpeg"], save_viz="result8.jpg")

# As JSON dict for APIs
result = detector.predict_as_dict(["test9.jpeg"])