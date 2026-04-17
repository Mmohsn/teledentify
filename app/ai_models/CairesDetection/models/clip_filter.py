"""
clip_filter.py
==============
CLIP-based post-processing filter for Roboflow caries detections.

For each bounding box returned by the Roboflow model:
  1. Crop the region (+ padding) from the original image.
  2. Embed the crop with OpenAI CLIP (ViT-B/32).
  3. Compare cosine similarity against pre-computed centroids for
     "caries" and "crown" reference images.
  4. Keep the detection only if it scores higher for caries than crowns
     AND meets the minimum similarity threshold.

This module is imported lazily (never at startup) so that the CLIP
package import and model download only happen on the first caries
prediction request, and only if CLIP is actually installed.

Usage (from prediction_service.py):
    from app.ai_models.CairesDetection.models.clip_filter import (
        EmbeddingEngine, ReferenceManager, ClipCariesFilter,
        _CLIP_CONFIG, _REFS_BASE, _CACHE_PATH,
    )
"""

from __future__ import annotations

import os
import pickle
import threading
from pathlib import Path

import numpy as np
from PIL import Image

# ── Module-level defaults consumed by prediction_service._get_clip_filter() ──
_CLIP_CONFIG: dict = {
    "similarity_threshold": 0.40,   # min caries score to keep a detection
    "crown_margin": 0.00,           # caries must beat crown by at least this
    "bbox_padding": 0.15,           # relative padding around each crop
    "clip_model": "ViT-B/32",
}

# References live one level above this file (…/CairesDetection/references/)
_REFS_BASE: Path  = Path(__file__).parent.parent / "references"
_CACHE_PATH: Path = Path(__file__).parent.parent / "reference_embeddings.pkl"


# ─────────────────────────────────────────────────────────────────────────────
# EmbeddingEngine
# ─────────────────────────────────────────────────────────────────────────────

class EmbeddingEngine:
    """Thread-safe CLIP embedding engine (singleton per process)."""

    _instance: "EmbeddingEngine | None" = None
    _lock = threading.Lock()

    def __new__(cls, model_name: str = "ViT-B/32") -> "EmbeddingEngine":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    obj = super().__new__(cls)
                    obj._model_name = model_name
                    obj._loaded = False
                    cls._instance = obj
        return cls._instance

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return

        # CLIP uses pkg_resources only for version lookups.
        # Patch it before importing CLIP so it never fails regardless of
        # the setuptools version installed.
        import sys, types
        try:
            import pkg_resources as _pr
            if not hasattr(_pr, "packaging"):
                import packaging as _pkg
                _pr.packaging = _pkg
        except ImportError:
            _shim = types.ModuleType("pkg_resources")
            _shim.get_distribution = lambda name: types.SimpleNamespace(version="0.0.0")  # type: ignore[attr-defined]
            try:
                import packaging as _pkg
                _shim.packaging = _pkg  # type: ignore[attr-defined]
            except ImportError:
                # Minimal stub — CLIP only calls packaging.version.Version()
                _ver = types.ModuleType("pkg_resources.packaging.version")
                _ver.Version = lambda v: v  # type: ignore[attr-defined]
                _shim.packaging = types.SimpleNamespace(version=_ver)  # type: ignore[attr-defined]
            sys.modules["pkg_resources"] = _shim

        import torch
        import clip  # pip install git+https://github.com/openai/CLIP.git

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model, self.preprocess = clip.load(self._model_name, device=self.device)
        self.model.eval()
        self._torch = torch
        self._loaded = True

    def get_embedding(self, image: Image.Image) -> np.ndarray:
        """Return a normalised L2 embedding vector for a single PIL image."""
        self._ensure_loaded()
        img_input = self.preprocess(image).unsqueeze(0).to(self.device)
        with self._torch.no_grad():
            emb = self.model.encode_image(img_input)
        emb = emb.cpu().numpy().flatten()
        norm = np.linalg.norm(emb)
        return emb / norm if norm > 0 else emb

    def get_embeddings_batch(self, images: list) -> np.ndarray:
        """Return an (N, D) array of normalised embeddings for a list of PIL images."""
        self._ensure_loaded()
        inputs = self._torch.stack([self.preprocess(img) for img in images]).to(self.device)
        with self._torch.no_grad():
            embs = self.model.encode_image(inputs)
        embs = embs.cpu().numpy()
        norms = np.linalg.norm(embs, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1, norms)
        return embs / norms


# ─────────────────────────────────────────────────────────────────────────────
# ReferenceManager
# ─────────────────────────────────────────────────────────────────────────────

class ReferenceManager:
    """Loads (or computes and caches) reference embeddings for caries vs crowns."""

    def __init__(self, engine: EmbeddingEngine) -> None:
        self.engine = engine
        self.caries_embeddings: np.ndarray | None = None
        self.crown_embeddings:  np.ndarray | None = None
        self.caries_centroid:   np.ndarray | None = None
        self.crown_centroid:    np.ndarray | None = None

    def load_or_compute(
        self,
        caries_dir: Path | str,
        crowns_dir: Path | str,
        cache_path: Path | str,
    ) -> None:
        caries_dir  = Path(caries_dir)
        crowns_dir  = Path(crowns_dir)
        cache_path  = Path(cache_path)

        if cache_path.exists():
            with open(cache_path, "rb") as f:
                data = pickle.load(f)
            self.caries_embeddings = data["caries_embeddings"]
            self.crown_embeddings  = data["crown_embeddings"]
        else:
            self.caries_embeddings = self._compute_folder(caries_dir)
            self.crown_embeddings  = self._compute_folder(crowns_dir)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(cache_path, "wb") as f:
                pickle.dump(
                    {
                        "caries_embeddings": self.caries_embeddings,
                        "crown_embeddings":  self.crown_embeddings,
                    },
                    f,
                )

        c = np.mean(self.caries_embeddings, axis=0)
        self.caries_centroid = c / np.linalg.norm(c)
        cr = np.mean(self.crown_embeddings, axis=0)
        self.crown_centroid  = cr / np.linalg.norm(cr)

    def clear_cache(self, cache_path: Path | str) -> None:
        cache_path = Path(cache_path)
        if cache_path.exists():
            cache_path.unlink()

    def _compute_folder(self, folder: Path) -> np.ndarray:
        valid_ext = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
        images = []
        for fname in sorted(os.listdir(folder)):
            if Path(fname).suffix.lower() in valid_ext:
                img = Image.open(folder / fname).convert("RGB")
                images.append(img)
        if not images:
            raise ValueError(
                f"No reference images found in '{folder}'. "
                "Populate with ≥5 cropped images before enabling the CLIP filter."
            )
        return self.engine.get_embeddings_batch(images)


# ─────────────────────────────────────────────────────────────────────────────
# Helper functions (identical logic to reference code)
# ─────────────────────────────────────────────────────────────────────────────

def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))


def _crop_detection(image: Image.Image, bbox: dict, padding: float = 0.15) -> Image.Image:
    """Crop a Roboflow-style center-based bbox {x, y, width, height} with padding."""
    img_w, img_h = image.size
    cx, cy = bbox["x"], bbox["y"]
    bw, bh = bbox["width"], bbox["height"]
    pad_w, pad_h = bw * padding, bh * padding

    x1 = max(0, int(cx - bw / 2 - pad_w))
    y1 = max(0, int(cy - bh / 2 - pad_h))
    x2 = min(img_w, int(cx + bw / 2 + pad_w))
    y2 = min(img_h, int(cy + bh / 2 + pad_h))
    return image.crop((x1, y1, x2, y2))


def _classify_detection(
    crop_embedding: np.ndarray,
    ref_manager: ReferenceManager,
    config: dict,
) -> dict:
    """Return classification dict with label, scores, margin, and confidence tier."""
    sim_caries = _cosine_similarity(crop_embedding, ref_manager.caries_centroid)
    sim_crown  = _cosine_similarity(crop_embedding, ref_manager.crown_centroid)

    k = min(5, len(ref_manager.caries_embeddings), len(ref_manager.crown_embeddings))
    caries_sims = [_cosine_similarity(crop_embedding, e) for e in ref_manager.caries_embeddings]
    crown_sims  = [_cosine_similarity(crop_embedding, e) for e in ref_manager.crown_embeddings]
    top_k_caries = float(np.mean(sorted(caries_sims, reverse=True)[:k]))
    top_k_crown  = float(np.mean(sorted(crown_sims,  reverse=True)[:k]))

    final_caries = 0.4 * sim_caries + 0.6 * top_k_caries
    final_crown  = 0.4 * sim_crown  + 0.6 * top_k_crown
    margin = final_caries - final_crown

    is_caries = (
        final_caries >= config["similarity_threshold"]
        and margin >= config["crown_margin"]
    )

    if   margin > 0.15: confidence = "high"
    elif margin > 0.05: confidence = "medium"
    else:               confidence = "low"

    return {
        "label":            "caries" if is_caries else "crown",
        "is_caries":        is_caries,
        "caries_similarity": round(final_caries, 4),
        "crown_similarity":  round(final_crown,  4),
        "margin":            round(margin,        4),
        "confidence":        confidence,
    }


# ─────────────────────────────────────────────────────────────────────────────
# ClipCariesFilter  (main entry point)
# ─────────────────────────────────────────────────────────────────────────────

class ClipCariesFilter:
    """
    Filter Roboflow predictions using CLIP similarity to reference images.

    Parameters
    ----------
    engine      : EmbeddingEngine
    ref_manager : ReferenceManager  (already loaded via load_or_compute)
    config      : dict with keys similarity_threshold, crown_margin, bbox_padding
    """

    def __init__(
        self,
        engine: EmbeddingEngine,
        ref_manager: ReferenceManager,
        config: dict,
    ) -> None:
        self.engine      = engine
        self.ref_manager = ref_manager
        self.config      = config

    def filter_detections(
        self,
        img_bgr,          # numpy BGR array (cv2 format)
        roboflow_preds: list,
    ) -> tuple[list, list]:
        """
        Parameters
        ----------
        img_bgr        : OpenCV BGR image (numpy array)
        roboflow_preds : list of Roboflow prediction dicts
                         Each dict has keys: x, y, width, height, confidence, …

        Returns
        -------
        (kept, rejected)
            kept     — predictions classified as real caries
            rejected — predictions classified as crowns (false positives)
        """
        if not roboflow_preds:
            return [], []

        import cv2
        # Convert BGR → RGB PIL for CLIP preprocessing
        img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(img_rgb)

        kept: list = []
        rejected: list = []

        for pred in roboflow_preds:
            crop       = _crop_detection(pil_img, pred, self.config["bbox_padding"])
            embedding  = self.engine.get_embedding(crop)
            result     = _classify_detection(embedding, self.ref_manager, self.config)

            if result["is_caries"]:
                kept.append(pred)
            else:
                rejected.append(pred)

        return kept, rejected
