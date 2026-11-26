"""Card/page detection, perspective warp, deskew, upscale, CLAHE / adaptive threshold."""

from __future__ import annotations

import io
import logging

log = logging.getLogger("rwa.ocr.preprocess")

# Canonical sizes used by the synthetic templates (and by ROI maps).
CCCD_SIZE = (1012, 638)
GCN_SIZE = (1240, 1754)


def _cv2():
    import cv2

    return cv2


def _np():
    import numpy as np

    return np


def decode_bgr(data: bytes):
    import cv2
    import numpy as np

    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def encode_png(bgr) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        raise RuntimeError("không ghi được PNG")
    return buf.tobytes()


def _order_corners(pts):
    import numpy as np

    pts = np.array(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).reshape(4)
    tl, br = pts[np.argmin(s)], pts[np.argmax(s)]
    # top-right has smallest (y-x) roughly: x-y min? tr: diff = y-x is min (x large, y small)
    tr, bl = pts[np.argmin(diff)], pts[np.argmax(diff)]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _find_quad(bgr):
    """Largest 4-point contour that looks like a card/page, or None."""
    import cv2
    import numpy as np

    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    best_area = 0.0
    img_area = float(h * w)
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 0.25 * img_area:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) == 4 and area > best_area:
            best, best_area = approx, area
    if best is None:
        # Fallback: thresholded silhouette (works on our pastel card on a plain background)
        _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # Card may be lighter or darker than the margin
        for candidate in (th, 255 - th):
            contours, _ = cv2.findContours(candidate, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < 0.25 * img_area:
                    continue
                peri = cv2.arcLength(cnt, True)
                approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
                if len(approx) == 4 and area > best_area:
                    best, best_area = approx, area
    return best


def _deskew(bgr):
    import cv2
    import numpy as np

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Invert if dark background (MRZ band pages etc.)
    if float(gray.mean()) < 80:
        gray = 255 - gray
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) < 100:
        return bgr
    rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
    angle = rect[-1]
    if angle < -45:
        angle = 90 + angle
    # minAreaRect angle in OpenCV is [-90, 0)
    if angle > 45:
        angle = angle - 90
    if abs(angle) < 0.3:
        return bgr
    h, w = bgr.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(bgr, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=(240, 236, 228))


def flatten_document(data: bytes, *, target: tuple[int, int] | None = None) -> bytes:
    """Detect a card/page, perspective-warp (or deskew), optionally resize to ``target``."""
    import cv2
    import numpy as np

    bgr = decode_bgr(data)
    if bgr is None:
        return data
    quad = _find_quad(bgr)
    if quad is not None:
        corners = _order_corners(quad)
        if target:
            tw, th = target
        else:
            w1 = float(np.linalg.norm(corners[1] - corners[0]))
            w2 = float(np.linalg.norm(corners[2] - corners[3]))
            h1 = float(np.linalg.norm(corners[3] - corners[0]))
            h2 = float(np.linalg.norm(corners[2] - corners[1]))
            tw, th = int(max(w1, w2)), int(max(h1, h2))
            tw, th = max(tw, 200), max(th, 200)
        dest = np.array([[0, 0], [tw - 1, 0], [tw - 1, th - 1], [0, th - 1]], dtype=np.float32)
        M = cv2.getPerspectiveTransform(corners, dest)
        warped = cv2.warpPerspective(bgr, M, (tw, th), flags=cv2.INTER_CUBIC, borderValue=(240, 236, 228))
        return encode_png(warped)
    deskewed = _deskew(bgr)
    if target:
        deskewed = cv2.resize(deskewed, target, interpolation=cv2.INTER_CUBIC)
    return encode_png(deskewed)


def upscale(data: bytes, *, min_side: int = 900, factor: float = 2.0) -> bytes:
    import cv2

    bgr = decode_bgr(data)
    if bgr is None:
        return data
    h, w = bgr.shape[:2]
    if min(h, w) >= min_side:
        return data
    bgr = cv2.resize(bgr, (int(w * factor), int(h * factor)), interpolation=cv2.INTER_CUBIC)
    return encode_png(bgr)


def enhance_for_ocr(data: bytes, *, adaptive: bool = False) -> bytes:
    """Grayscale + CLAHE, optionally adaptive threshold (binary PNG)."""
    import cv2

    bgr = decode_bgr(data)
    if bgr is None:
        return data
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    if adaptive:
        gray = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10)
    return encode_png(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))


def invert_if_dark(data: bytes, *, threshold: float = 80.0) -> bytes:
    """MRZ bands are often printed light-on-dark; Tesseract prefers dark-on-light."""
    import cv2

    bgr = decode_bgr(data)
    if bgr is None:
        return data
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if float(gray.mean()) < threshold:
        bgr = cv2.cvtColor(255 - gray, cv2.COLOR_GRAY2BGR)
        return encode_png(bgr)
    return data


def crop_px(data: bytes, box: tuple[int, int, int, int]) -> bytes:
    """Crop ``(left, top, right, bottom)`` in pixel coordinates."""
    bgr = decode_bgr(data)
    if bgr is None:
        return data
    h, w = bgr.shape[:2]
    l, t, r, b = box
    l, t = max(0, l), max(0, t)
    r, b = min(w, r), min(h, b)
    if r <= l or b <= t:
        return data
    return encode_png(bgr[t:b, l:r])


def crop_frac(data: bytes, box: tuple[float, float, float, float]) -> bytes:
    """Crop a box given as fractions of width/height ``(x0, y0, x1, y1)``."""
    bgr = decode_bgr(data)
    if bgr is None:
        return data
    h, w = bgr.shape[:2]
    l, t, r, btm = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    return crop_px(data, (l, t, r, btm))
