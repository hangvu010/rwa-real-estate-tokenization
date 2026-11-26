"""Plain text from a .docx (Office Open XML). No OCR — uses the existing zip+XML approach."""

from __future__ import annotations

import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET

from app.services.docx_service import is_docx_bytes

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_to_text(raw: bytes) -> str:
    if not is_docx_bytes(raw):
        raise ValueError("không phải tệp .docx")
    with zipfile.ZipFile(BytesIO(raw)) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    lines: list[str] = []
    for p in root.iter(f"{W}p"):
        parts = [t.text or "" for t in p.iter(f"{W}t")]
        text = "".join(parts).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)
