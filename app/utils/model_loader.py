import hashlib
import json
import logging
import os
import warnings

import joblib
from sklearn.exceptions import InconsistentVersionWarning

logger = logging.getLogger(__name__)

_CHECKSUMS_FILE = os.path.join(os.path.dirname(__file__), "model_checksums.json")

_MODEL_FILES = {
    "anxiety_model":    ("DentalAnxietyModel",          "Dental-Anxiety-ReducedModel.pkl"),
    "anxiety_scaler":   ("DentalAnxietyModel",          "scaler.pkl"),
    "anxiety_features": ("DentalAnxietyModel",          "selected_features.pkl"),
    "behavior_model":   ("UncooperativeBehaviorModel",  "Behavior-ReducedModel.pkl"),
    "behavior_scaler":  ("UncooperativeBehaviorModel",  "scaler_behavior.pkl"),
    "behavior_features":("UncooperativeBehaviorModel",  "selected_features_behavior.pkl"),
}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _base_path() -> str:
    return os.path.join(os.path.dirname(__file__), "..", "ai_models")


def generate_checksums():
    """Run once to create model_checksums.json from current model files.
    Usage: flask shell → from app.utils.model_loader import generate_checksums; generate_checksums()
    """
    base = _base_path()
    checksums = {}
    for key, (folder, filename) in _MODEL_FILES.items():
        path = os.path.join(base, folder, filename)
        checksums[key] = _sha256(path)
    with open(_CHECKSUMS_FILE, "w") as f:
        json.dump(checksums, f, indent=2)
    logger.info("model_checksums.json generated with %d entries.", len(checksums))


def _verify_checksums(base: str):
    if not os.path.exists(_CHECKSUMS_FILE):
        logger.info("model_checksums.json not found — generating now.")
        generate_checksums()
        return
    with open(_CHECKSUMS_FILE) as f:
        expected = json.load(f)
    for key, (folder, filename) in _MODEL_FILES.items():
        if key not in expected:
            continue
        path = os.path.join(base, folder, filename)
        actual = _sha256(path)
        if actual != expected[key]:
            raise RuntimeError(
                f"Model file integrity check FAILED for {filename}. "
                "The file may have been tampered with. "
                "If you updated the model intentionally, re-run generate_checksums()."
            )
    logger.info("All model file checksums verified OK.")


class ModelRegistry:

    models = {}

    @classmethod
    def load_models(cls):
        base = _base_path()
        _verify_checksums(base)

        paths = {
            "anxiety_model":    os.path.join(base, "DentalAnxietyModel",         "Dental-Anxiety-ReducedModel.pkl"),
            "anxiety_scaler":   os.path.join(base, "DentalAnxietyModel",         "scaler.pkl"),
            "anxiety_features": os.path.join(base, "DentalAnxietyModel",         "selected_features.pkl"),
            "behavior_model":   os.path.join(base, "UncooperativeBehaviorModel", "Behavior-ReducedModel.pkl"),
            "behavior_scaler":  os.path.join(base, "UncooperativeBehaviorModel", "scaler_behavior.pkl"),
            "behavior_features":os.path.join(base, "UncooperativeBehaviorModel", "selected_features_behavior.pkl"),
        }

        # Load models, capturing any InconsistentVersionWarning
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", InconsistentVersionWarning)
            for key, path in paths.items():
                try:
                    cls.models[key] = joblib.load(path)
                except Exception as exc:
                    logger.error(
                        "Failed to load model '%s' from %s: %s — "
                        "predictions using this model will return 503.",
                        key, path, exc,
                    )
                    cls.models[key] = None

        # If any model was saved with a different sklearn version, re-save it
        # now so the warning disappears on every subsequent startup.
        if any(issubclass(w.category, InconsistentVersionWarning) for w in caught):
            logger.info(
                "sklearn version mismatch detected — re-saving models with current version."
            )
            for key, path in paths.items():
                joblib.dump(cls.models[key], path)
            generate_checksums()
            logger.info("Models re-saved. Version warning will not appear on next start.")

    @classmethod
    def get(cls, name):
        return cls.models.get(name)
