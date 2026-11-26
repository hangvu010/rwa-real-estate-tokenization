"""Offline OCR for KYC (CCCD) and legal property documents.

The engine is Tesseract with the official `vie` traineddata (see engine.py).
OCR only prefills and flags; Compliance decides.
"""

from app.services.ocr.engine import ocr_available, ocr_image, ocr_to_text

__all__ = ["ocr_available", "ocr_image", "ocr_to_text"]
