"""Lazy, CPU-only OCR engine.

We use Tesseract 5 with the official `vie` traineddata rather than PaddleOCR.
PaddleOCR `lang='vi'` (and RapidOCR's latin PP-OCRv3 rec) ships a Latin dictionary
that is missing most Vietnamese letters (ă, ơ, ư and combined tones), so names and
addresses lose diacritics. Full PaddlePaddle is also heavy for an 8 GB RAM WSL
laptop. Tesseract + vie is offline, small, and accurate on printed CCCD / GCN.

Tests must not download models: call `ocr_available()` and skip when tesseract or
the `vie` pack is missing. The first real end-to-end run happens in scripts and
in an optional pytest marked test.
"""

from __future__ import annotations

import io
import logging
import shutil
from dataclasses import dataclass, field

from app.core.i18n import tr

log = logging.getLogger("rwa.ocr")

_TESS_CHECKED: bool | None = None


@dataclass
class OcrLine:
    text: str
    conf: float  # 0-100
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0


@dataclass
class OcrPage:
    text: str
    lines: list[OcrLine] = field(default_factory=list)
    mean_confidence: float = 0.0
    engine: str = "tesseract-vie"
    lang: str = "vie+eng"


class OcrUnavailable(RuntimeError):
    """Tesseract or the Vietnamese traineddata is not installed."""


def ocr_available() -> bool:
    global _TESS_CHECKED
    if _TESS_CHECKED is not None:
        return _TESS_CHECKED
    try:
        if not shutil.which("tesseract"):
            _TESS_CHECKED = False
            return False
        import pytesseract

        langs = set(pytesseract.get_languages(config=""))
        _TESS_CHECKED = "vie" in langs
    except Exception:
        _TESS_CHECKED = False
    return bool(_TESS_CHECKED)



def mrz_tesseract_lang() -> str:
    """Prefer a dedicated MRZ/OCR-B traineddata if it is already on disk; else eng."""
    try:
        import pytesseract

        langs = set(pytesseract.get_languages(config=""))
    except Exception:
        return "eng"
    for name in ("mrz", "ocrb", "OCRB"):
        if name in langs:
            return name
    return "eng"


def _pil(data: bytes):
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img


def ocr_image(
    data: bytes,
    *,
    lang: str = "vie+eng",
    psm: int = 6,
    whitelist: str | None = None,
) -> OcrPage:
    if not ocr_available():
        raise OcrUnavailable(
            tr(
                "Tính năng quét tài liệu tự động (OCR) hiện chưa sẵn sàng trên máy chủ.",
                "Automatic document scanning (OCR) is not available on this server right now.",
            )
        )
    import pytesseract

    img = _pil(data)
    config = f"--psm {int(psm)} --oem 3"
    if whitelist:
        config += f" -c tessedit_char_whitelist={whitelist}"
    text = pytesseract.image_to_string(img, lang=lang, config=config) or ""
    lines: list[OcrLine] = []
    confs: list[float] = []
    try:
        payload = pytesseract.image_to_data(img, lang=lang, config=config, output_type=pytesseract.Output.DICT)
        n = len(payload.get("text") or [])
        buf = []
        buf_conf = []
        buf_box = None

        def flush():
            nonlocal buf, buf_conf, buf_box
            if buf:
                c = sum(buf_conf) / len(buf_conf) if buf_conf else 0.0
                left, top, w, h = buf_box or (0, 0, 0, 0)
                lines.append(OcrLine(text=" ".join(buf), conf=c, left=left, top=top, width=w, height=h))
                confs.append(c)
            buf, buf_conf, buf_box = [], [], None

        for i in range(n):
            word = (payload["text"][i] or "").strip()
            try:
                conf = float(payload["conf"][i])
            except (ValueError, TypeError):
                conf = -1.0
            if not word or conf < 0:
                # row break
                if payload.get("block_num") is not None:
                    flush()
                continue
            box = (
                int(payload["left"][i]),
                int(payload["top"][i]),
                int(payload["width"][i]),
                int(payload["height"][i]),
            )
            if buf_box is None:
                buf_box = box
            else:
                l, t, w, h = buf_box
                r, b = l + w, t + h
                r2, b2 = box[0] + box[2], box[1] + box[3]
                nl, nt = min(l, box[0]), min(t, box[1])
                buf_box = (nl, nt, max(r, r2) - nl, max(b, b2) - nt)
            buf.append(word)
            buf_conf.append(conf)
            # New line when word is the last in a line
            if i + 1 == n or payload["line_num"][i] != payload["line_num"][i + 1]:
                flush()
        flush()
    except Exception:
        log.exception("image_to_data failed; falling back to raw text")
        if text.strip():
            lines = [OcrLine(text=text.strip(), conf=0.0)]
    mean = sum(confs) / len(confs) if confs else 0.0
    return OcrPage(text=text, lines=lines, mean_confidence=mean, lang=lang)


def ocr_to_text(data: bytes, **kwargs) -> str:
    return ocr_image(data, **kwargs).text


def ocr_crop(
    data: bytes,
    *,
    lang: str = "vie+eng",
    psm: int = 7,
    whitelist: str | None = None,
    enhance: bool = True,
) -> "OcrPage":
    """OCR a single field crop: optional CLAHE, upscale, then Tesseract."""
    from app.services.ocr.preprocess import enhance_for_ocr, upscale

    blob = data
    if enhance:
        try:
            blob = enhance_for_ocr(blob, adaptive=False)
            blob = upscale(blob, min_side=120, factor=2.0)
        except Exception:
            blob = data
    return ocr_image(blob, lang=lang, psm=psm, whitelist=whitelist)


def _mrz_band(data: bytes) -> bytes:
    """Crop the MRZ band, invert light-on-dark, upscale 3x."""
    from app.services.ocr.preprocess import crop_frac, invert_if_dark, upscale
    from app.services.ocr.roi import CCCD_BACK_ROIS

    try:
        band = crop_frac(data, CCCD_BACK_ROIS["mrz"])
    except Exception:
        from PIL import Image

        img = _pil(data)
        w, h = img.size
        band_img = img.crop((0, int(h * 0.58), w, h))
        buf = io.BytesIO()
        band_img.save(buf, format="PNG")
        band = buf.getvalue()
    band = invert_if_dark(band, threshold=90)
    return upscale(band, min_side=600, factor=3.0)


def _split_mrz_lines(band: bytes) -> list[bytes]:
    """Slice a cropped MRZ band into up to 3 horizontal line images."""
    from app.services.ocr.preprocess import crop_px, decode_bgr

    bgr = decode_bgr(band)
    if bgr is None:
        return [band]
    h, w = bgr.shape[:2]
    # drop a little margin; 3 equally spaced rows
    top, bot = int(h * 0.04), int(h * 0.98)
    usable = max(bot - top, 3)
    out = []
    for i in range(3):
        a = top + int(usable * i / 3)
        b = top + int(usable * (i + 1) / 3)
        # overlap slightly
        a = max(0, a - 4)
        b = min(h, b + 4)
        out.append(crop_px(band, (0, a, w, b)))
    return out


def ocr_mrz_region(data: bytes) -> str:
    """OCR the MRZ band with a tight A-Z0-9< whitelist, per-line PSM 7, then a block pass."""
    whitelist = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<"
    lang = mrz_tesseract_lang()
    band = _mrz_band(data)
    lines_out: list[str] = []
    for crop in _split_mrz_lines(band):
        best = ""
        for psm in (7, 13, 6):
            page = ocr_image(crop, lang=lang, psm=psm, whitelist=whitelist)
            cand = "".join(ch for ch in (page.text or "").upper() if ch in whitelist)
            # Prefer a line close to 30 chars
            if not best or abs(len(cand) - 30) < abs(len(best) - 30) or (len(cand) >= 26 and page.mean_confidence > 0):
                if len(cand) >= len(best) * 0.8 or abs(len(cand) - 30) <= abs(len(best) - 30):
                    best = cand or best
            if 28 <= len(cand) <= 32:
                best = cand
                break
        lines_out.append(best)
    # Also a full-band pass in case line splitting cut glyphs
    block = ocr_image(band, lang=lang, psm=6, whitelist=whitelist)
    block_text = block.text or ""
    merged = "\n".join(lines_out) + "\n" + block_text
    return merged


def render_pdf_pages(data: bytes, *, max_pages: int = 4, scale: float = 2.0) -> list[bytes]:
    """Rasterize PDF pages with pypdfium2 (no Poppler)."""
    import pypdfium2 as pdfium

    out: list[bytes] = []
    pdf = pdfium.PdfDocument(data)
    try:
        n = min(len(pdf), max_pages)
        for i in range(n):
            page = pdf[i]
            bitmap = page.render(scale=scale)
            pil = bitmap.to_pil()
            buf = io.BytesIO()
            pil.convert("RGB").save(buf, format="PNG")
            out.append(buf.getvalue())
    finally:
        pdf.close()
    return out
