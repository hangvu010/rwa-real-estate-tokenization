# OCR hồ sơ pháp lý và CCCD cho KYC

Tài liệu mô tả cách hệ thống **đọc tự động** (QR / OCR / trích xuất) căn cước công dân và giấy tờ pháp lý bất động sản, rồi **chỉ gợi ý** cho người dùng và bộ phận Tuân thủ. **AI/OCR không duyệt KYC, không whitelist, không ký EIP-712 thay người.** Cùng triết lý với module AML: máy gợi ý, Compliance quyết định.

Phiên bản lab, 26/11/2026. Engine: Tesseract 5 + gói ngôn ngữ `vie`, cộng bộ giải mã QR OpenCV (tùy chọn pyzbar), chạy offline trên CPU.

---

## 1. Vì sao không dùng PaddleOCR `lang='vi'`

Kế hoạch ban đầu chọn PaddleOCR (`lang='vi'`), chạy offline, không gọi API ngoài. Khi đo trên máy lab:

- PaddleOCR `lang='vi'` (và RapidOCR ONNX dùng mô hình **latin PP-OCRv3** cùng họ) ánh xạ tiếng Việt sang nhóm Latin. Từ điển nhận dạng **thiếu phần lớn chữ Việt** (không có `ă`, `ơ`, `ư` và hầu hết tổ hợp thanh). Máy không thể phát ra ký tự không có trong từ điển, nên họ tên/địa chỉ mất dấu (CER với dấu ~17% trên tài liệu sạch, trong khi Tesseract `vie` khoảng 0,3–1% trên tài liệu in rõ — xem đo lường công khai cùng hiện tượng này).
- Bản PaddlePaddle đầy đủ nặng RAM/ổ, không hợp máy Windows/WSL 8 GB RAM của đồ án.

Do đó engine mặc định là **Tesseract 5** (CPU, `vie+eng`), cài bằng `apt` (~vài chục MB traineddata). Mô hình không được tải lúc pytest: các test đơn vị chạy trên text/MRZ/QR; một test tùy chọn đánh dấu skip khi thiếu `tesseract-ocr-vie`. Script `scripts/ocr_demo.py --eval` chạy OCR thật ít nhất một lần trên box để ghi `docs/ocr-metrics.json`.

Thư viện Python: `pytesseract`, `Pillow`, `opencv-python-headless`, `pypdfium2` (PDF không cần Poppler). OCR và QR được nạp lười (chỉ khi gọi).

### VietOCR (tùy chọn, không mặc định)

Có wrapper lười `backend/app/services/ocr/vietocr_engine.py` cho crop họ tên / địa chỉ. **VietOCR không nằm trong `requirements.txt`:** gói kéo theo PyTorch CPU, lần tải đầu không gọn và dễ chật RAM trên WSL 8 GB khi Tesseract, OpenCV và API đã chạy cùng lúc. Nếu môi trường đã có `vietocr` + trọng số cache thì engine dùng; nếu không, Tesseract là fallback. Pytest **không** tải trọng số. `GET /kyc/ocr/status` trả `vietocr` và `vietocr_reason`.

---

## 2. Luồng dữ liệu

```
Ảnh CCCD mặt trước/sau
        │
        ├─ Làm phẳng thẻ (phát hiện viền, warp phối cảnh, deskew, CLAHE)
        ├─ Giải mã QR chip-CCCD (OpenCV QRCodeDetector, tùy chọn pyzbar)
        │     payload: số CCCD|số CMND cũ|họ tên|ngày sinh ddmmyyyy|giới tính|địa chỉ|ngày cấp
        ├─ OCR ROI theo mẫu + Tesseract mặt trước (fallback / đối chiếu)
        └─ MRZ TD1 mặt sau: crop dải MRZ, whitelist A-Z0-9<, sửa ký tự dễ nhầm theo checksum
        ▼
  QR là nguồn chính; MRZ dùng khi checksum đạt; OCR bổ sung khi QR không đọc được
  Quốc tịch chỉ lấy từ MRZ/QR (VNM → «Việt Nam»), không lấy dòng in song ngữ
  Địa chỉ được fuzzy-match với danh mục đơn vị hành chính đi kèm
        │
        ▼
  Prefill form KYC  (nhà đầu tư kiểm tra, sửa, rồi nộp)
        │
        ▼
  Compliance xem cảnh báo, cờ QR/MRZ, quyết định duyệt / từ chối
        │
        ▼
  fieldsHash (keccak256 các trường đã xác nhận) ghi vào hồ sơ duyệt
  + chữ ký EIP-712 kiểu KycFieldsAttestation (cùng domain DocumentRegistry,
    struct mới, không đổi DocumentAttestation / không phá DOC_SIGNING_GATE)

Hồ sơ pháp lý (.docx) ──► đọc XML trực tiếp; nếu có ảnh QR metadataHash trong word/media thì giải mã
Ảnh / PDF scan        ──► giải mã QR «TTCS-META:0x…» (so với metadataHash on-chain)
                          + OCR cả trang (deskew nhẹ; không warp cứng khổ GCN)
                          → số GCN, thửa, tờ bản đồ, diện tích, địa chỉ, chủ sở hữu
        │
        ▼
  So với form tài sản, tên KYC chủ sở hữu, metadataHash on-chain → cảnh báo lệch
  Khi Compliance ký COMPLIANCE_REVIEW, fieldsHash được ghi kèm trên document_signatures
  (cột off-chain; message on-chain giữ nguyên).
```

---

## 3. Quyền riêng tư CCCD

- Ảnh CCCD **không** được pin lên IPFS và **không** ghi lên chain.
- Mặc định ảnh bị **hủy sau khi trích xuất**. Chỉ lưu SHA-256 của file và các trường (số CCCD đầy đủ nằm trong `extracted_enc`, AES-256-GCM, cùng khóa `PII_ENC_KEY` / `crypto.py`). Có thể giữ ảnh mã hóa nếu gọi API với `keep_image=true`.
- Số CCCD trên hàng đợi Compliance vẫn bị che (••••1234); xem đầy đủ qua `GET /kyc/{id}/identity` hoặc chi tiết OCR, mỗi lần đều ghi `audit_signs`.

Bảng `ocr_extractions` (Alembic 0006) là nơi lưu kết quả. `kyc_applications` thêm `ocr_extraction_id`, `ocr_fields_hash` và chữ ký gợi ý (nếu lab có DocumentRegistry).

---

## 4. QR chip-CCCD và MRZ ICAO TD1

### 4.1. Mã QR mặt trước (nguồn chính)

CCCD gắn chip (từ 2021) in mã QR với payload phân tách bằng `|`:

```
số CCCD | số CMND cũ | họ tên | ngày sinh ddmmyyyy | giới tính | địa chỉ | ngày cấp ddmmyyyy
```

Số CMND cũ có thể để trống. Quốc tịch suy ra `VNM` khi đọc được số 12 chữ số và họ tên. Bộ sinh mẫu lab nhúng QR thật (OpenCV `QRCodeEncoder`, mức sửa lỗi H). Giải mã: `QRCodeDetector` (OpenCV), fallback tùy chọn `pyzbar` nếu có `libzbar`. QR là nguồn chính; OCR đối chiếu / dùng khi QR không đọc được.

### 4.2. MRZ mặt sau

Ba dòng, mỗi dòng 30 ký tự. Với CCCD Việt Nam:

1. `IDVNM` + 9 số đầu + check digit + 3 số còn lại + filler `<`
2. Ngày sinh `YYMMDD` + check, giới tính `M`/`F`, hết hạn `YYMMDD` + check, `VNM`, check tổng
3. `HO<<TEN` (ASCII, không dấu; `Đ` → `D`)

Thuật toán check digit: trọng số 7-3-1, `0–9` = 0–9, `A–Z` = 10–35, `<` = 0.

Cải thiện so với bản đầu:

- Crop đúng dải MRZ, đảo nền nếu tối, Tesseract whitelist `A-Z0-9<`, PSM 7/13/6; ưu tiên traineddata `mrz` / `ocrb` nếu có trên đĩa, không thì `eng` (lab hiện không có OCR-B offline).
- Sửa **có hướng dẫn checksum** các cặp dễ nhầm (`O/0`, `I/1`, `B/8`, `S/5`, `Z/2`, `G/6`, `D/0`) theo loại trường (chỉ số / chữ). Chỉ chấp nhận ứng viên làm đúng check digit. Check tổng (composite) chỉ được sửa khi chữ in và chữ tính ra là một cặp dễ nhầm — không tự ghi đè typo / dấu hiệu giả mạo bất kỳ.
- Nếu không sửa được, hệ thống **cảnh báo**, không bịa số. Họ tên MRZ được so với mặt trước / QR sau khi bỏ dấu.
- Quốc tịch **không** lấy từ dòng in «QUỐC TỊCH / NATIONALITY» (dễ OCR thành chữ khác); chỉ từ `VNM` trong MRZ hoặc QR.

---

## 5. Hồ sơ pháp lý và QR metadataHash

- File `.docx` (hồ sơ hệ thống sinh ra) được đọc cấu trúc OOXML, không qua OCR. Khi `metadata_sha256` là `0x` + 64 hex, bộ sinh docx **nhúng** ảnh QR `TTCS-META:0x…` vào `word/media/` (không nhúng khi hash là «Chưa có»).
- Ảnh/PDF scan: giải mã QR metadata (cả trang hoặc ROI góc trên-phải) rồi so với `RealEstate.metadata_sha256` / form. Trường chữ (số GCN, thửa, tờ bản đồ, diện tích, địa chỉ, chủ) lấy từ OCR cả trang sau deskew nhẹ — **không** warp cứng về khổ GCN vì làm méo nhãn và phá regex.
- So khớp: địa chỉ (lỏng, theo token), diện tích (sai số > 2%), tên chủ (bỏ hoa/dấu), `metadataHash` (ưu tiên QR, không OCR chuỗi hex), số GCN với `legal_status` nếu form có chứa serial.

---

## 6. Tiền xử lý, ROI và chuẩn hóa địa chỉ

- CCCD: phát hiện viền tứ giác, warp phối cảnh về khổ thẻ (1012×638), deskew, phóng to, CLAHE / ngưỡng thích nghi; OCR theo ROI từng trường (`backend/app/services/ocr/roi.py`) rồi bổ sung cả trang.
- GCN: chỉ deskew nhẹ + giải mã QR; OCR cả trang (xem mục 5).
- Địa chỉ: bung viết tắt (TP.HCM, Q., P., …) rồi fuzzy-match (`difflib`) với danh mục offline `backend/app/services/ocr/data/vn_admin_units.json` — 63 tỉnh/thành theo công bố của Tổng cục Thống kê (cấp tỉnh trước sắp xếp 2025) và 44 phường/quận/thành phố thuộc tỉnh thường gặp. Tên sau sắp xếp đơn vị hành chính 2025 được đưa vào bí danh khi trùng (ví dụ Thừa Thiên Huế → Thành phố Huế). Nguồn: [Danh mục đơn vị hành chính, GSO](https://www.gso.gov.vn/phuong-phap-thong-ke/danh-muc/don-vi-hanh-chinh/) và Nghị quyết Quốc hội về sắp xếp đơn vị hành chính năm 2025; lấy ngày 26/11/2026. Bộ dữ liệu **cố ý nhỏ**, không phải toàn bộ danh mục phường/xã.

---

## 7. API

| Phương thức | Mô tả |
|---|---|
| `GET /kyc/ocr/status` | Engine đã sẵn sàng hay chưa (`qr`, `qr_backend`, `mrz_lang`, `vietocr`) |
| `POST /kyc/ocr` | Ảnh `front` (+ `back` tùy chọn). Prefill, lưu extraction |
| `GET /kyc/ocr/{id}` | Chi tiết (Compliance xem PII bị ghi audit) |
| `POST /kyc/submit` | Thêm `ocr_extraction_id` tùy chọn |
| `POST /kyc/{id}/approve` | Tính `ocr_fields_hash` và ký `KycFieldsAttestation` nếu chain sẵn |
| `POST /assets/{id}/documents/ocr` | File mới hoặc `document_id` đã lưu (docx/PDF/ảnh) |
| `GET /assets/{id}/documents/ocr` | Lịch sử OCR của tài sản |

---

## 8. Giao diện

- Nhà đầu tư: form KYC trên trang chủ (Dashboard) — tải 2 mặt, «Đọc OCR & điền sẵn», sửa tay, gửi. Hiện trạng QR / MRZ; quốc tịch điền từ MRZ/QR.
- Compliance: hàng đợi KYC nêu độ tin cậy, «QR đạt / MRZ đạt», cảnh báo lệch, `fieldsHash`.
- Hồ sơ tài sản: nút **OCR** trên từng tệp, panel kết quả + cảnh báo lệch; `metadata_sha256` ghi chú khi lấy từ QR.

i18n VI/EN.

---

## 9. Độ đo trước / sau trên dữ liệu tổng hợp

Script: `PYTHONPATH=backend .venv/bin/python scripts/ocr_demo.py --eval`. Kết quả: `docs/ocr-metrics.json`. Cùng seed: CCCD mild n=16 seed 7; CCCD harsh n=8 seed 17; GCN mild n=10 seed 7; GCN harsh n=5 seed 17. Cột «Trước» là số đã công bố 26/11/2026 (Tesseract `vie`, chưa có QR / sửa MRZ / ROI). Cột «Sau» đo lại cùng ngày, cùng seed, sau các cải thiện này.

`mrz_checksum_pass_rate_raw` là tỷ lệ checksum đạt **trước** bước sửa ký tự dễ nhầm; `mrz_checksum_pass_rate` là sau khi sửa. `qr_decode_rate` đo trên mẫu tổng hợp có nhúng QR.

**Lưu ý trung thực:** Ảnh là **mẫu typography sạch** (font Be Vietnam Pro / DejaVu Mono) có nhúng QR, rồi thêm xoay–mờ–nhiễu mức `mild` / `harsh`. Cách này **làm đẹp số liệu** so với ảnh điện thoại của thẻ nhựa bóng (lóa QR), con dấu, chữ viết tay hoặc scan lệch sáng. `harsh` vẫn chưa phải ảnh thật.

### CCCD mild (n=16, seed 7)

| Trường | Trước | Sau | Ghi chú |
|---|---:|---:|---|
| Số CCCD | 1,000 | 0,938 | Lùi nhẹ: 1/16 QR không đọc, fallback OCR trượt |
| Họ tên | 0,938 | 0,938 | |
| Ngày sinh | 1,000 | 1,000 | |
| Giới tính | 0,938 | 1,000 | |
| Quốc tịch | 0,375 | 1,000 | Lấy từ MRZ/QR (`VNM`), không còn dòng in song ngữ |
| Nơi thường trú | 0,813 | 1,000 | QR + chuẩn hóa địa chỉ |
| MRZ checksum đạt | 0,063 | 0,938 | Thô (trước sửa): 0,250 |
| QR giải mã | — | 0,938 | |
| mean CER | 0,166 | 0,063 | |

### CCCD harsh (n=8, seed 17)

| Trường | Trước | Sau | Ghi chú |
|---|---:|---:|---|
| Số CCCD | 1,000 | 1,000 | |
| Họ tên | 0,500 | 0,875 | |
| Ngày sinh | 0,375 | 0,750 | |
| Giới tính | 0,500 | 0,750 | |
| Quốc tịch | 0,000 | 0,750 | |
| Nơi thường trú | 0,000 | 0,500 | |
| MRZ checksum đạt | 0,250 | 0,750 | Thô (trước sửa): 0,000 |
| QR giải mã | — | 0,375 | QR nhỏ, nhiễu/xoay mạnh |
| mean CER | 0,600 | 0,151 | |

### GCN mild (n=10, seed 7)

| Trường | Trước | Sau | Ghi chú |
|---|---:|---:|---|
| Serial | 1,000 | 1,000 | |
| Thửa đất số | 0,800 | 1,000 | Đọc giá trị ở dòng sau nhãn (kể cả nhãn OCR hơi méo) |
| Tờ bản đồ số | 0,900 | 1,000 | |
| Diện tích | 1,000 | 1,000 | |
| Địa chỉ | 0,800 | 1,000 | |
| Chủ sở hữu | 0,800 | 1,000 | |
| metadata SHA-256 | 0,000 | 1,000 | Lấy từ QR `TTCS-META`, không OCR chuỗi hex |
| QR giải mã | — | 1,000 | |
| mean CER | 0,466 | 0,072 | |

### GCN harsh (n=5, seed 17)

| Trường | Trước | Sau | Ghi chú |
|---|---:|---:|---|
| Serial | 1,000 | 1,000 | |
| Thửa đất số | 0,000 | 0,600 | |
| Tờ bản đồ số | 0,200 | 0,600 | |
| Diện tích | 1,000 | 0,800 | Lùi nhẹ 1 mẫu khi nhãn bị nhiễu |
| Địa chỉ | 0,200 | 0,600 | |
| Chủ sở hữu | 0,400 | 0,800 | |
| metadata SHA-256 | 0,000 | 0,800 | Cùng tỷ lệ với QR giải mã |
| QR giải mã | — | 0,800 | |
| mean CER | 0,684 | 0,291 | |

Kết luận dùng trong báo cáo: **QR CCCD và QR metadataHash là đường chắc nhất khi mã còn đọc được**; số in rõ (serial, diện tích) vẫn tốt; MRZ sau bước sửa checksum đạt hơn rõ trên mẫu lab nhưng **vẫn không đủ tin để tự duyệt**. Quốc tịch đã ổn khi có MRZ/QR. Tỷ lệ QR harsh trên CCCD còn thấp — đúng với thiết kế có người trong vòng lặp.

---

## 10. Liên kết blockchain

Struct on-chain `DocumentAttestation` **không đổi** (các test EIP-712 và cổng `DOC_SIGNING_GATE` giữ nguyên). Hash trường đã xác nhận:

- được ghi trên hồ sơ duyệt KYC (`ocr_fields_hash`);
- được ký *off-chain* bằng kiểu mới `KycFieldsAttestation` (cùng `EIP712Domain` của DocumentRegistry, `purpose = keccak256("KYC_FIELDS")`);
- khi Compliance ký `COMPLIANCE_REVIEW`, `document_signatures.ocr_fields_hash` lưu hash OCR pháp lý nếu có, **không** nhét vào message `attest()`.

---

## 11. Việc cần làm trên WSL

Bắt buộc (như bản trước, không thêm gói pip cứng):

```bash
sudo apt install tesseract-ocr tesseract-ocr-vie
uv pip install --python .venv/bin/python -r backend/requirements.txt
# pytesseract, Pillow, opencv-python-headless, pypdfium2
CHAIN=besu make demo-up   # Alembic 0006 chạy trong demo-up
```

Tùy chọn:

```bash
# Fallback giải mã QR nếu OpenCV Detector trượt (không bắt buộc; lab dùng OpenCV)
sudo apt install libzbar0
uv pip install --python .venv/bin/python pyzbar

# Traineddata OCR-B / MRZ nếu tự kiếm được file .traineddata (lab không đi kèm)
# Sao chép vào /usr/share/tesseract-ocr/*/tessdata/mrz.traineddata hoặc ocrb.traineddata

# VietOCR *không* được khuyến nghị trên WSL 8 GB (PyTorch nặng; xem mục 1)
```

Chạy đánh giá / sinh ảnh mẫu:

```bash
PYTHONPATH=backend .venv/bin/python scripts/ocr_demo.py --eval --samples ./ocr-samples
```

---

## 12. Giới hạn

- Không thay thế kiểm tra của Compliance; độ tin cậy phụ thuộc chất lượng ảnh.
- Dữ liệu tổng hợp (kèm QR in rõ) làm đẹp accuracy; cần đo lại trên ảnh CCCD/GCN thật trước khi dùng ngoài lab. QR trên thẻ nhựa bóng, trầy hoặc góc lệch sẽ giảm mạnh (trên mẫu harsh, QR CCCD chỉ đạt 0,375).
- Số CCCD mild lùi 1/16 khi QR trượt và OCR không gỡ được — không giấu số này.
- Diện tích GCN harsh lùi 1,000 → 0,800 trên một mẫu nhiễu mạnh.
- Lab không có traineddata `mrz`/`ocrb` offline; MRZ chạy `eng` + whitelist + sửa checksum. Check tổng không bị ghi đè nếu chữ in không thuộc cặp dễ nhầm.
- VietOCR không được đóng gói (PyTorch / lần tải đầu không hợp WSL 8 GB); Tesseract là fallback.
- Danh mục hành chính đi kèm chỉ có 63 tỉnh và 44 đơn vị thường gặp, không phủ hết phường/xã; chỉ sửa phần đuôi hành chính, giữ số nhà / tên đường.
- Không dùng SHAP hay mô hình ngôn ngữ để “hiểu” văn bản; chỉ QR + regex + MRZ + so trường.
