"""AI image enhancement.

Pipeline:
  1. light non-local-means denoising (removes JPEG/sensor noise so it isn't amplified)
  2. deep-learning super-resolution (ESPCN / FSRCNN CNN via OpenCV dnn_superres) - 2x upscale
  3. CLAHE local-contrast boost on the luminance channel
  4. unsharp mask for crisp edges

If the neural model can't be loaded, steps 2 falls back to Lanczos upscaling so the
feature still works (the response header says which path was used).
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .config import MODELS_DIR

log = logging.getLogger(__name__)

MODEL_URLS = {
    "espcn": "https://github.com/fannymonori/TF-ESPCN/raw/master/export/ESPCN_x2.pb",
    "fsrcnn": "https://github.com/Saafke/FSRCNN_Tensorflow/raw/master/models/FSRCNN_x2.pb",
}
SCALE = 2
# Images whose longest side is above this are not upscaled (only sharpened) to keep CPU time sane.
# (rover images are at most ~1650 px wide, so all of them get super-resolution)
MAX_SR_INPUT_SIDE = 2048


@dataclass
class EnhanceResult:
    data: bytes
    model: str
    width: int
    height: int
    original_width: int
    original_height: int


# The network runs on tiles so peak memory stays small (fits 512 MB hosts such as
# Render's free plan): ~45 MB per tile instead of ~500 MB for a whole 1600 px image.
TILE = 384
TILE_PAD = 8  # overlap so tile seams are invisible (ESPCN's receptive field is ~4 px)


def ensure_model(name: str = "espcn") -> str | None:
    """Return the path to the model file, downloading it once if needed.

    Looks in the project's models/ folder first. Downloads go there too, or to the
    system temp folder when the project folder is read-only (e.g. serverless hosts).
    """
    filename = f"{name.upper()}_x{SCALE}.pb"
    candidates = [MODELS_DIR / filename, Path(tempfile.gettempdir()) / "mre-models" / filename]
    for path in candidates:
        if path.exists() and path.stat().st_size > 0:
            return str(path)
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            log.info("Downloading %s super-resolution model to %s", name, path)
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(MODEL_URLS[name], tmp)
            tmp.replace(path)
            return str(path)
        except Exception as exc:  # read-only folder, network issues...
            log.warning("Could not download model %s to %s: %s", name, path, exc)
    return None


def upsample_tiled(sr, img: np.ndarray, tile: int = TILE, pad: int = TILE_PAD) -> np.ndarray:
    """Run the super-resolution network tile by tile and stitch the result."""
    h, w = img.shape[:2]
    out = np.empty((h * SCALE, w * SCALE, img.shape[2]), dtype=img.dtype)
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            y0, x0 = max(y - pad, 0), max(x - pad, 0)
            y1, x1 = min(y + tile + pad, h), min(x + tile + pad, w)
            up = sr.upsample(img[y0:y1, x0:x1])
            th, tw = min(tile, h - y), min(tile, w - x)
            oy, ox = (y - y0) * SCALE, (x - x0) * SCALE
            out[y * SCALE:(y + th) * SCALE, x * SCALE:(x + tw) * SCALE] = \
                up[oy:oy + th * SCALE, ox:ox + tw * SCALE]
    return out


class ImageEnhancer:
    def __init__(self, model_name: str = "espcn",
                 max_concurrent: int = int(os.environ.get("ENHANCE_CONCURRENCY", "2")),
                 cache_size: int = int(os.environ.get("ENHANCE_CACHE_SIZE", "40"))):
        self.model_name = model_name
        self._local = threading.local()  # dnn models are not thread-safe: one per thread
        self._model_path: str | None = None
        self._model_checked = False
        self._init_lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(max_concurrent)
        self._cache: OrderedDict[str, EnhanceResult] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._cache_size = cache_size

    # ---- model ------------------------------------------------------------

    def _sr(self):
        with self._init_lock:
            if not self._model_checked:
                self._model_path = ensure_model(self.model_name)
                self._model_checked = True
        if not self._model_path or not hasattr(cv2, "dnn_superres"):
            return None
        sr = getattr(self._local, "sr", None)
        if sr is None:
            try:
                sr = cv2.dnn_superres.DnnSuperResImpl_create()
                sr.readModel(self._model_path)
                sr.setModel(self.model_name, SCALE)
            except cv2.error as exc:
                log.warning("Super-resolution model unusable (%s); falling back to Lanczos", exc)
                self._model_path = None
                return None
            self._local.sr = sr
        return sr

    # ---- cache ------------------------------------------------------------

    def cached(self, key: str) -> EnhanceResult | None:
        with self._cache_lock:
            res = self._cache.get(key)
            if res:
                self._cache.move_to_end(key)
            return res

    def _store(self, key: str, res: EnhanceResult) -> None:
        with self._cache_lock:
            self._cache[key] = res
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    # ---- pipeline ---------------------------------------------------------

    def enhance_bytes(self, raw: bytes, cache_key: str | None = None) -> EnhanceResult:
        if cache_key and (hit := self.cached(cache_key)):
            return hit
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("The file is not a decodable image")
        with self._sem:
            out, model = self._enhance(img)
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            raise ValueError("Could not encode enhanced image")
        res = EnhanceResult(buf.tobytes(), model, out.shape[1], out.shape[0], img.shape[1], img.shape[0])
        if cache_key:
            self._store(cache_key, res)
        return res

    def _enhance(self, img: np.ndarray) -> tuple[np.ndarray, str]:
        h, w = img.shape[:2]
        # 1. denoise (gentle; keeps fine rock texture)
        img = cv2.fastNlMeansDenoisingColored(img, None, 2, 2, 7, 21)

        # 2. super-resolution
        model = "sharpen-only"
        if max(h, w) <= MAX_SR_INPUT_SIDE:
            sr = self._sr()
            if sr is not None:
                img = upsample_tiled(sr, img)
                model = f"{self.model_name}-x{SCALE}"
            else:
                img = cv2.resize(img, (w * SCALE, h * SCALE), interpolation=cv2.INTER_LANCZOS4)
                model = f"lanczos-x{SCALE}"

        # 3. local contrast (CLAHE on L channel)
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        l_eq = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(l)
        l = cv2.addWeighted(l_eq, 0.6, l, 0.4, 0)  # keep it natural
        img = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)

        # 4. unsharp mask
        blur = cv2.GaussianBlur(img, (0, 0), sigmaX=1.2)
        img = cv2.addWeighted(img, 1.5, blur, -0.5, 0)
        return img, model
