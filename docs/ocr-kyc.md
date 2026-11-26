# OCR hồ sơ pháp lý và CCCD cho KYC

Tài liệu mô tả cách hệ thống **đọc tự động** (OCR / trích xuất) căn cước công dân và giấy tờ pháp lý bất động sản, rồi **chỉ gợi ý** cho người dùng và bộ phận Tuân thủ. **AI/OCR không duyệt KYC, không whitelist, không ký EIP-712 thay người.** Cùng triết lý với module AML: máy gợi ý, Compliance quyết định.

Phiên bản lab, 26/11/2026. Engine: Tesseract 5 + gói ngôn ngữ `vie`, chạy offline trên CPU.

---

## 1. Vì sao không dùng PaddleOCR `lang='vi'`

Kế hoạch ban đầu chọn PaddleOCR (`lang='vi'`), chạy offline, không gọi API ngoài. Khi đo trên máy lab:

- PaddleOCR `lang='vi'` (và RapidOCR ONNX dùng mô hình **latin PP-OCRv3** cùng họ) ánh xạ tiếng Việt sang nhóm Latin. Từ điển nhận dạng **thiếu phần lớn chữ Việt** (không có `ă`, `ơ`, `ư` và hầu hết tổ hợp thanh). Máy không thể phát ra ký tự không có trong từ điển, nên họ tên/địa chỉ mất dấu (CER với dấu ~17% trên tài liệu sạch, trong khi Tesseract `vie` khoảng 0,3–1% trên tài liệu in rõ — xem đo lường công khai cùng hiện tượng này).
- Bản PaddlePaddle đầy đủ nặng RAM/ổ, không hợp máy Windows/WSL 8 GB RAM của đồ án.

Do đó engine mặc định là **Tesseract 5** (CPU, `vie+eng`), cài bằng `apt` (~vài chục MB traineddata). Mô hình không được tải lúc pytest: các test đơn vị chạy trên text/MRZ; một test tùy chọn đánh dấu skip khi thiếu `tesseract-ocr-vie`. Script `scripts/ocr_demo.py --eval` chạy OCR thật ít nhất một lần trên box để ghi `docs/ocr-metrics.json`.

Thư viện Python: `pytesseract`, `Pillow`, `pypdfium2` (PDF không cần Poppler). OCR được nạp lười (chỉ khi gọi).

---

## 2. Luồng dữ liệu

```
Ảnh CCCD mặt trước/sau ──► Tesseract (offline)
        │                      │
        │                      ├─ regex mặt trước (12 số, họ tên, ngày sinh, giới tính, quốc tịch, nơi thường trú)
        │                      └─ MRZ TD1 mặt sau + check digit ICAO 9303
        ▼
  Đối chiếu mặt trước ↔ MRZ  →  cảnh báo lệch
        │
        ▼
  Prefill form KYC  (nhà đầu tư kiểm tra, sửa, rồi nộp)
        │
        ▼
  Compliance xem cảnh báo, quyết định duyệt / từ chối
        │
        ▼
  fieldsHash (keccak256 các trường đã xác nhận) ghi vào hồ sơ duyệt
  + chữ ký EIP-712 kiểu KycFieldsAttestation (cùng domain DocumentRegistry,
    struct mới, không đổi DocumentAttestation / không phá DOC_SIGNING_GATE)

Hồ sơ pháp lý (.docx) ──► đọc XML trực tiếp (docx_service / ocr.docx_text), không OCR
Ảnh / PDF scan        ──► Tesseract → số GCN, thửa, tờ bản đồ, diện tích, địa chỉ, chủ sở hữu, metadataHash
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

## 4. MRZ ICAO TD1 (mặt sau CCCD gắn chip)

Ba dòng, mỗi dòng 30 ký tự. Với CCCD Việt Nam:

1. `IDVNM` + 9 số đầu + check digit + 3 số còn lại + filler `<`
2. Ngày sinh `YYMMDD` + check, giới tính `M`/`F`, hết hạn `YYMMDD` + check, `VNM`, check tổng
3. `HO<<TEN` (ASCII, không dấu; `Đ` → `D`)

Thuật toán check digit: trọng số 7-3-1, `0–9` = 0–9, `A–Z` = 10–35, `<` = 0. Khi checksum sai, hệ thống **cảnh báo**, không tự sửa. Họ tên MRZ được so với mặt trước sau khi bỏ dấu.

---

## 5. Hồ sơ pháp lý

- File `.docx` (hồ sơ hệ thống sinh ra) được đọc cấu trúc OOXML, không qua OCR.
- Ảnh/PDF scan được OCR. Trường: số GCN / serial, thửa đất số, tờ bản đồ số, diện tích, địa chỉ, chủ sở hữu, SHA-256 metadata nếu có trong văn bản.
- So khớp: địa chỉ (lỏng, theo token), diện tích (sai số > 2%), tên chủ (bỏ hoa/dấu), `metadataHash` với `RealEstate.metadata_sha256` / form, số GCN với `legal_status` nếu form có chứa serial.

---

## 6. API

| Phương thức | Mô tả |
|---|---|
| `GET /kyc/ocr/status` | Engine đã sẵn sàng hay chưa |
| `POST /kyc/ocr` | Ảnh `front` (+ `back` tùy chọn). Prefill, lưu extraction |
| `GET /kyc/ocr/{id}` | Chi tiết (Compliance xem PII bị ghi audit) |
| `POST /kyc/submit` | Thêm `ocr_extraction_id` tùy chọn |
| `POST /kyc/{id}/approve` | Tính `ocr_fields_hash` và ký `KycFieldsAttestation` nếu chain sẵn |
| `POST /assets/{id}/documents/ocr` | File mới hoặc `document_id` đã lưu (docx/PDF/ảnh) |
| `GET /assets/{id}/documents/ocr` | Lịch sử OCR của tài sản |

---

## 7. Giao diện

- Nhà đầu tư: form KYC trên trang chủ (Dashboard) — tải 2 mặt, «Đọc OCR & điền sẵn», sửa tay, gửi.
- Compliance: hàng đợi KYC nêu độ tin cậy, cảnh báo lệch mặt trước/MRZ, `fieldsHash`.
- Hồ sơ tài sản: nút **OCR** trên từng tệp, panel kết quả + cảnh báo lệch.

i18n VI/EN.

---

## 8. Độ đo trên dữ liệu tổng hợp

Script: `PYTHONPATH=backend .venv/bin/python scripts/ocr_demo.py --eval`. Kết quả: `docs/ocr-metrics.json` (seed 7, Tesseract `vie`, 26/11/2026).

**Lưu ý trung thực:** Ảnh là **mẫu typography sạch** (font Be Vietnam Pro / DejaVu Mono) rồi thêm xoay–mờ–nhiễu mức `mild` / `harsh`. Cách này **làm đẹp số liệu** so với ảnh điện thoại của thẻ nhựa bóng, con dấu, chữ viết tay hoặc scan lệch sáng. `harsh` vẫn chưa phải ảnh thật.

| Tập | Trường | Accuracy | Ghi chú |
|---|---|---:|---|
| CCCD mild (n=16) | Số CCCD | 1,000 | |
| | Họ tên | 0,938 | CER tên (có dấu) trung bình 0,166; sau khi bỏ dấu 0,063 |
| | Ngày sinh | 1,000 | |
| | Giới tính | 0,938 | |
| | Quốc tịch | 0,375 | Dễ mất dấu / lệch nhãn song ngữ |
| | Nơi thường trú | 0,813 | |
| | MRZ checksum đạt | 0,063 | Tesseract yếu trên MRZ kiểu OCR-B; checksum bắt lỗi |
| CCCD harsh (n=8) | Số CCCD | 1,000 | |
| | Họ tên | 0,500 | |
| | Ngày sinh | 0,375 | |
| | MRZ checksum đạt | 0,250 | |
| GCN mild (n=10) | Serial | 1,000 | |
| | Thửa / tờ / diện tích | 0,80 / 0,90 / 1,00 | |
| | Địa chỉ / chủ sở hữu | 0,80 / 0,80 | |
| | metadata SHA-256 | 0,000 | Chuỗi hex 64 ký tự dễ bị OCR nhầm (8↔g, …) |
| GCN harsh (n=5) | Serial / diện tích | 1,00 / 1,00 | Thửa, địa chỉ, hash giảm mạnh |

Kết luận dùng trong báo cáo: **số CCCD và diện tích/serial in rõ là chắc nhất**; MRZ và hash hex **không đủ tin để tự duyệt** — đúng với thiết kế có người trong vòng lặp.

---

## 9. Liên kết blockchain

Struct on-chain `DocumentAttestation` **không đổi** (các test EIP-712 và cổng `DOC_SIGNING_GATE` giữ nguyên). Hash trường đã xác nhận:

- được ghi trên hồ sơ duyệt KYC (`ocr_fields_hash`);
- được ký *off-chain* bằng kiểu mới `KycFieldsAttestation` (cùng `EIP712Domain` của DocumentRegistry, `purpose = keccak256("KYC_FIELDS")`);
- khi Compliance ký `COMPLIANCE_REVIEW`, `document_signatures.ocr_fields_hash` lưu hash OCR pháp lý nếu có, **không** nhét vào message `attest()`.

---

## 10. Việc cần làm trên WSL

```bash
sudo apt install tesseract-ocr tesseract-ocr-vie
uv pip install --python .venv/bin/python -r backend/requirements.txt
# pytesseract, Pillow, opencv-python-headless, pypdfium2
CHAIN=besu make demo-up   # Alembic 0006 chạy trong demo-up
```

Chạy đánh giá / sinh ảnh mẫu:

```bash
PYTHONPATH=backend .venv/bin/python scripts/ocr_demo.py --eval --samples ./ocr-samples
```

---

## 11. Giới hạn

- Không thay thế kiểm tra của Compliance; độ tin cậy phụ thuộc chất lượng ảnh.
- MRZ in trên mẫu lab vẫn dễ sai checksum — luôn đối chiếu số 12 số mặt trước.
- SHA-256 metadata in trên giấy scan gần như không OCR đúng; so khớp hash nên lấy từ file/IPFS, không từ chữ in.
- Không dùng SHAP hay mô hình ngôn ngữ để “hiểu” văn bản; chỉ regex + MRZ + so trường.
- Dữ liệu tổng hợp làm đẹp accuracy; cần đo lại trên ảnh CCCD/GCN thật trước khi dùng ngoài lab.
