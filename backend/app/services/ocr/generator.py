"""Synthetic CCCD (front + MRZ back) and scanned GCN images for evaluation and demos."""

from __future__ import annotations

import hashlib
import io
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app.services.ocr.mrz import build_td1
from app.services.ocr.normalize import strip_diacritics

VI_FONT = Path("/usr/share/fonts/truetype/sand-box/google/Be Vietnam Pro/BeVietnamPro-Regular.ttf")
VI_BOLD = Path("/usr/share/fonts/truetype/sand-box/google/Be Vietnam Pro/BeVietnamPro-Bold.ttf")
MONO = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")

SURNAMES = ["NGUYỄN", "TRẦN", "LÊ", "PHẠM", "HOÀNG", "HUỲNH", "PHAN", "VŨ", "VÕ", "ĐẶNG", "BÙI", "ĐỖ", "HỒ", "NGÔ", "DƯƠNG"]
MIDDLES = ["VĂN", "THỊ", "HỮU", "MINH", "THANH", "HOÀNG", "ĐỨC", "NGỌC", "KIM"]
GIVENS_M = ["AN", "BÌNH", "CƯỜNG", "DŨNG", "ĐẠT", "HẢI", "HÙNG", "KHÁNH", "LONG", "NAM", "PHÚC", "QUANG", "SƠN", "TUẤN"]
GIVENS_F = ["ANH", "CHI", "HÀ", "HẠNH", "HIỀN", "HOA", "HƯƠNG", "LAN", "LINH", "MAI", "NGỌC", "TRANG", "VY", "YẾN"]
ADDRESSES = [
    "12 Nguyễn Huệ, Phường Bến Nghé, Quận 1, TP. Hồ Chí Minh",
    "45 Lý Thường Kiệt, Phường Trần Hưng Đạo, Quận Hoàn Kiếm, Hà Nội",
    "88 Trần Phú, Phường Hải Châu I, Quận Hải Châu, Đà Nẵng",
    "03 Pasteur, Phường Xuân Hòa, TP. Long Khánh, Đồng Nai",
    "27 Lê Lợi, Phường Vĩnh Ninh, TP. Huế, Thừa Thiên Huế",
    "19 Hoàng Diệu, Phường 5, TP. Đà Lạt, Lâm Đồng",
    "61 Nguyễn Trãi, Phường Thanh Xuân Trung, Quận Thanh Xuân, Hà Nội",
]


@dataclass
class Person:
    id_number: str
    surname: str
    middle: str
    given: str
    sex: str  # M/F
    birth: date
    expiry: date
    nationality: str
    residence: str
    issued: date
    old_id: str = ""

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.surname, self.middle, self.given) if p)

    @property
    def mrz_surname(self) -> str:
        return strip_diacritics(self.surname).upper()

    @property
    def mrz_given(self) -> str:
        return strip_diacritics(f"{self.middle} {self.given}").upper()


def _rng(seed: int | str) -> random.Random:
    if isinstance(seed, str):
        seed = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)
    return random.Random(seed)


def _font(path: Path, size: int):
    from PIL import ImageFont

    if path.exists():
        return ImageFont.truetype(str(path), size)
    is_bold = "bold" in path.name.lower()
    win_candidates = (
        [Path("C:/Windows/Fonts/arialbd.ttf"), Path("C:/Windows/Fonts/segoeui.ttf")]
        if is_bold
        else [Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/segoeui.ttf")]
    )
    for cand in win_candidates:
        if cand.exists():
            return ImageFont.truetype(str(cand), size)
    return ImageFont.load_default()


def random_person(rng: random.Random) -> Person:
    sex = rng.choice(["M", "F"])
    surname = rng.choice(SURNAMES)
    if sex == "F":
        middle = "THỊ"
        given = rng.choice(GIVENS_F)
    else:
        middle = rng.choice([m for m in MIDDLES if m != "THỊ"])
        given = rng.choice(GIVENS_M)
    year = rng.randint(1970, 2005)
    month = rng.randint(1, 12)
    day = rng.randint(1, 28)
    birth = date(year, month, day)
    # Always a future expiry so the MRZ year is unambiguously 20xx
    expiry = date(rng.randint(2034, 2039), month, min(day, 28))
    # 12-digit CCCD: 3-digit province + 1 century/sex + 2 year + 6 seq (simplified)
    province = rng.choice(["001", "031", "046", "048", "079", "092", "075"])
    century_sex = {"M": "0", "F": "1"}[sex] if year >= 2000 else {"M": "2", "F": "3"}[sex]  # rough, lab only
    # Keep a simpler unique-ish number
    seq = f"{rng.randint(0, 999999):06d}"
    id_number = f"{province}{rng.randint(0, 9)}{year % 100:02d}{seq[:6]}"
    id_number = id_number[:12].ljust(12, "0")
    # Issue date: after the 2021 chip-CCCD rollout, before expiry
    issued = date(rng.randint(2021, 2024), rng.randint(1, 12), rng.randint(1, 28))
    if issued <= birth:
        issued = date(birth.year + 16, birth.month, min(birth.day, 28))
    old_id = f"{rng.randint(100000000, 999999999)}" if rng.random() < 0.5 else ""
    return Person(
        id_number=id_number,
        surname=surname,
        middle=middle,
        given=given,
        sex=sex,
        birth=birth,
        expiry=expiry,
        nationality="Việt Nam",
        residence=rng.choice(ADDRESSES),
        issued=issued,
        old_id=old_id,
    )


def _yymmdd(d: date) -> str:
    return d.strftime("%y%m%d")


def render_cccd_front(person: Person, *, scale: int = 2) -> bytes:
    from PIL import Image, ImageDraw

    w, h = 1012 * scale // 2, 638 * scale // 2  # ~ID-1 @ ~200dpi when scale=2 -> 1012x638
    w, h = 1012, 638
    img = Image.new("RGB", (w, h), "#E8F0FB")
    d = ImageDraw.Draw(img)
    # Card chrome
    d.rounded_rectangle((16, 16, w - 16, h - 16), radius=24, fill="#F7FBFF", outline="#1E3A5F", width=3)
    d.rectangle((16, 16, w - 16, 118), fill="#1E3A5F")
    title = _font(VI_BOLD, 22)
    sub = _font(VI_BOLD, 16)
    d.text((w / 2, 36), "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", font=title, fill="white", anchor="mt")
    d.text((w / 2, 68), "Độc lập – Tự do – Hạnh phúc", font=sub, fill="#FDE68A", anchor="mt")
    d.text((w / 2, 96), "CĂN CƯỚC CÔNG DÂN", font=title, fill="white", anchor="mt")

    label_f = _font(VI_FONT, 18)
    value_f = _font(VI_BOLD, 26)
    small = _font(VI_FONT, 13)

    # Photo placeholder
    d.rounded_rectangle((40, 150, 250, 430), radius=8, fill="#D9E4F2", outline="#1E3A5F", width=2)
    d.text((145, 290), "ẢNH", font=title, fill="#1E3A5F", anchor="mm")

    x = 280
    rows = [
        ("Số / No.:", person.id_number, True),
        ("Họ và tên / Full name:", person.full_name, True),
        ("Ngày sinh / Date of birth:", person.birth.strftime("%d/%m/%Y"), False),
        ("Giới tính / Sex:", "Nam / Male" if person.sex == "M" else "Nữ / Female", False),
        ("Quốc tịch / Nationality:", person.nationality, False),
        ("Nơi thường trú / Place of residence:", person.residence, False),
    ]
    y = 150
    for label, value, big in rows:
        d.text((x, y), label, font=small, fill="#475569")
        d.text((x, y + 20), value, font=value_f if big else label_f, fill="#0F172A")
        y += 70 if not label.startswith("Nơi") else 88

    # Chip-CCCD QR (pipe-separated payload) — primary source for the reader
    try:
        from app.services.ocr.qr import build_cccd_qr_payload, encode_qr_array
        from PIL import Image as _Image

        payload = build_cccd_qr_payload(
            id_number=person.id_number,
            full_name=person.full_name,
            birth_ddmmyyyy=person.birth.strftime("%d%m%Y"),
            sex=person.sex,
            residence=person.residence,
            issue_ddmmyyyy=person.issued.strftime("%d%m%Y"),
            old_id=person.old_id,
        )
        qr = _Image.fromarray(encode_qr_array(payload, pixel=200))
        img.paste(qr, (40, 430))
    except Exception:
        d.text((40, 500), "QR (lỗi tạo mã)", font=small, fill="#9B2C2C")

    d.text((40, 580), "Mặt trước (mô phỏng lab) — không có giá trị pháp lý", font=small, fill="#64748B")
    return _png(img)


def render_cccd_back(person: Person) -> bytes:
    from PIL import Image, ImageDraw

    w, h = 1012, 638
    img = Image.new("RGB", (w, h), "#EEF3F8")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((16, 16, w - 16, h - 16), radius=24, fill="#F8FAFC", outline="#1E3A5F", width=3)
    head = _font(VI_BOLD, 20)
    body = _font(VI_FONT, 16)
    d.text((w / 2, 40), "CĂN CƯỚC CÔNG DÂN — MẶT SAU", font=head, fill="#1E3A5F", anchor="mt")
    d.text((40, 90), "Đặc điểm nhận dạng / Personal identification:", font=body, fill="#334155")
    d.text((40, 130), "Nốt ruồi cỡ nhỏ tại má phải (mô phỏng).", font=body, fill="#0F172A")
    d.text((40, 180), f"Ngày hết hạn / Date of expiry: {person.expiry.strftime('%d/%m/%Y')}", font=body, fill="#0F172A")
    d.text((40, 230), "Cơ quan cấp: Cục Cảnh sát quản lý hành chính về trật tự xã hội (mô phỏng).", font=body, fill="#0F172A")

    l1, l2, l3 = build_td1(
        id_number=person.id_number,
        surname=person.mrz_surname,
        given_names=person.mrz_given,
        birth_yymmdd=_yymmdd(person.birth),
        sex=person.sex,
        expiry_yymmdd=_yymmdd(person.expiry),
    )
    # MRZ band — high-contrast, generous letter-spacing via mono font
    d.rectangle((16, 390, w - 16, h - 16), fill="#111111")
    mono = _font(MONO, 32)
    y = 420
    for line in (l1, l2, l3):
        x = 40
        for ch in line:
            d.text((x, y), ch, font=mono, fill="#F8F4EC")
            x += 31
        y += 58
    return _png(img)


def render_gcn(fields: dict, *, size: tuple[int, int] = (1240, 1754)) -> bytes:
    """A4-ish scanned GCN / legal certificate with the extractable fields clearly labeled."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), "#F4EFE4")
    d = ImageDraw.Draw(img)
    d.rectangle((40, 40, w - 40, h - 40), outline="#7A1F1F", width=4)
    d.rectangle((52, 52, w - 52, h - 52), outline="#7A1F1F", width=1)
    title = _font(VI_BOLD, 28)
    sub = _font(VI_BOLD, 20)
    body = _font(VI_FONT, 22)
    small = _font(VI_FONT, 16)
    d.text((w / 2, 80), "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", font=sub, fill="#7A1F1F", anchor="mt")
    d.text((w / 2, 114), "Độc lập – Tự do – Hạnh phúc", font=small, fill="#7A1F1F", anchor="mt")
    d.text((w / 2, 180), "GIẤY CHỨNG NHẬN", font=title, fill="#7A1F1F", anchor="mt")
    d.text((w / 2, 220), "QUYỀN SỬ DỤNG ĐẤT, QUYỀN SỞ HỮU NHÀ Ở", font=sub, fill="#7A1F1F", anchor="mt")
    d.text((w / 2, 254), "VÀ TÀI SẢN KHÁC GẮN LIỀN VỚI ĐẤT", font=sub, fill="#7A1F1F", anchor="mt")
    d.text((w / 2, 300), "(Tài liệu mô phỏng phục vụ lab RWA — không có giá trị pháp lý)", font=small, fill="#7C2D12", anchor="mt")

    meta = fields.get("metadata_sha256") or ""
    if meta and meta.lower() not in {"chưa có", "chua co"}:
        try:
            from app.services.ocr.qr import build_meta_qr_payload, encode_qr_array
            from PIL import Image as _Image

            qr = _Image.fromarray(encode_qr_array(build_meta_qr_payload(str(meta)), pixel=220))
            img.paste(qr, (w - 280, 70))
            d.text((w - 170, 300), "QR metadataHash", font=small, fill="#7A1F1F", anchor="mt")
        except Exception:
            pass

    rows = [
        ("Số Giấy CN QSDĐ (serial)", fields.get("serial") or ""),
        ("Thửa đất số", str(fields.get("parcel_number") or "")),
        ("Tờ bản đồ số", str(fields.get("map_sheet") or "")),
        ("Diện tích", f"{fields.get('area_m2')} m²" if fields.get("area_m2") is not None else ""),
        ("Địa chỉ", fields.get("address") or ""),
        ("Chủ sở hữu", fields.get("owner") or ""),
        ("SHA-256 metadata on-chain", fields.get("metadata_sha256") or ""),
    ]
    y = 380
    for label, value in rows:
        d.text((80, y), f"{label}:", font=small, fill="#7A1F1F")
        # wrap long values
        val_font = body
        if len(str(value)) > 54:
            val_font = small
        d.text((80, y + 28), str(value), font=val_font, fill="#1C1917")
        y += 100
    d.text((80, h - 120), "UBND cấp huyện (mô phỏng) — chữ ký / dấu không có giá trị.", font=small, fill="#57534E")
    return _png(img)


def degrade(png: bytes, rng: random.Random, *, level: str = "mild") -> bytes:
    """Rotate / blur / noise. 'harsh' is for a realistic lower-bound; 'mild' is still optimistic."""
    from PIL import Image, ImageFilter, ImageEnhance

    img = Image.open(io.BytesIO(png)).convert("RGB")
    if level == "none":
        return png
    angle = rng.uniform(-1.2, 1.2) if level == "mild" else rng.uniform(-4.0, 4.0)
    img = img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(240, 236, 228))
    if level == "mild":
        if rng.random() < 0.7:
            img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.2, 0.7)))
        enh = ImageEnhance.Contrast(img)
        img = enh.enhance(rng.uniform(0.92, 1.08))
        # light noise
        pix = img.load()
        n = int(img.size[0] * img.size[1] * 0.002)
        for _ in range(n):
            x, y = rng.randint(0, img.size[0] - 1), rng.randint(0, img.size[1] - 1)
            c = pix[x, y]
            delta = rng.randint(-12, 12)
            pix[x, y] = tuple(max(0, min(255, ch + delta)) for ch in c)
    else:
        img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.6, 1.6)))
        img = ImageEnhance.Brightness(img).enhance(rng.uniform(0.85, 1.1))
        pix = img.load()
        n = int(img.size[0] * img.size[1] * 0.01)
        for _ in range(n):
            x, y = rng.randint(0, img.size[0] - 1), rng.randint(0, img.size[1] - 1)
            pix[x, y] = tuple(max(0, min(255, ch + rng.randint(-28, 28))) for ch in pix[x, y])
    return _png(img)


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def sample_gcn_fields(rng: random.Random, *, owner: str, address: str | None = None, area: float | None = None) -> dict:
    return {
        "serial": f"CS-{rng.choice(['HN','HCM','DN','HUE'])}-{rng.randint(100000, 999999)}-VN",
        "parcel_number": str(rng.randint(1, 350)),
        "map_sheet": str(rng.randint(1, 80)),
        "area_m2": area if area is not None else round(rng.uniform(45, 180), 2),
        "address": address or rng.choice(ADDRESSES),
        "owner": owner,
        "metadata_sha256": "0x" + hashlib.sha256(f"meta-{rng.random()}".encode()).hexdigest(),
    }
