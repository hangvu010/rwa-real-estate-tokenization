# P3-03 — Công bố thông tin định kỳ và bất thường

- **Nhánh:** `p3-03-disclosures`
- **Agent chính:** Codex · **Dự phòng:** Gemini
- **Lớp:** backend (migration mới) + frontend + pytest
- **Phụ thuộc:** toàn bộ P1 và P2; **P2-05** (số liệu thu chi cho báo cáo tháng), **P2-06** (báo cáo kỳ). Dừng giao dịch dùng halt của **P2-02**.

## Mục tiêu
Đặc tả F9, bước 1–2 và màn Issuer "Công bố thông tin":
- **Công bố định kỳ**: báo cáo tháng (thu chi), quý (tài chính), năm (có kiểm toán), định giá lại hằng năm.
- **Công bố bất thường**: trống phòng, hư hỏng, kiện tụng, thay đổi định giá > 10%, thay đổi quản lý. **Có thể kèm tạm dừng giao dịch.**
- Mỗi công bố có **loại**, nội dung, tệp, hash; hash ghi on-chain qua `DocumentRegistry` (thêm purpose cho công bố).
- Hiện trên trang tài sản NĐT, khối "Quản trị và công bố" (công bố bất thường).

## Bối cảnh
- `contracts/src/DocumentRegistry.sol`: `DocumentAttestation(assetToken, documentHash, cid, docType, purpose, nonce, deadline)`; có hằng `ISSUER_ATTEST`, `COMPLIANCE_REVIEW`; lỗi `InvalidPurpose`. Kiểm tra danh sách purpose hợp lệ trước khi thêm.
- Tài liệu: `PropertyDocument`, `backend/app/services/documents.py`, `ipfs.py`.
- Ký EIP-712 tài liệu: `backend/app/api/signatures.py`.
- Dừng giao dịch theo tài sản: P2-01/P2-02 (`tradingPaused`, `/orderbook/assets/{id}/halt`).
- Trang tài sản NĐT: `frontend/src/app/dashboard/assets/[id]/`.

## Thiết kế bắt buộc
**Bảng mới** `disclosures` (migration số kế tiếp): id, asset_id, category (`periodic/extraordinary`), kind (`monthly_operations`, `quarterly_finance`, `annual_audited`, `annual_valuation`, `vacancy`, `damage`, `litigation`, `valuation_change`, `manager_change`, `other`), title, body, period (nullable), file_sha256, file_uri, halt_trading (bool), status (`draft → published`), published_at, registry_tx, created_by.
Thông báo cho người nắm token khi công bố (bảng `notifications` có sẵn).

**On-chain:** `DocumentRegistry.attest` hiện chỉ nhận 2 purpose (`ISSUER_ATTEST`, `COMPLIANCE_REVIEW`; khác thì revert `InvalidPurpose`). Đặc tả muốn "DocumentRegistry thêm purpose". **Cách làm trong gói này (không sửa hợp đồng):** ghi hash bằng purpose `ISSUER_ATTEST` và phân loại bằng `docType` = `keccak256("DISCLOSURE_PERIODIC")` / `keccak256("DISCLOSURE_EXTRAORDINARY")`. Ghi rõ trong báo cáo; thêm purpose thật trên hợp đồng là việc riêng nếu sau này cần.

**API** (router mới `backend/app/api/disclosures.py`, prefix `/disclosures`):
- `POST /disclosures/assets/{asset_id}` (Issuer) tạo nháp; `POST /disclosures/{id}/publish` → ghi hash on-chain, gửi thông báo; nếu `halt_trading` → gọi halt giao dịch của tài sản (P2-02) và ghi nhật ký.
- `GET /disclosures/assets/{asset_id}` (NĐT, công khai cho tài sản công khai), `GET /disclosures/{id}`, `GET /disclosures/{id}/verify` (đối chiếu hash tệp với on-chain).
- Nhắc hạn (không bắt buộc gửi mail): `GET /disclosures/assets/{asset_id}/due` → các báo cáo định kỳ còn thiếu theo tháng/quý/năm.

**Frontend:**
- Issuer: "Công bố thông tin": bảng công bố theo loại, form tạo (loại, kỳ, nội dung, tệp, ô "Tạm dừng giao dịch"), nút Công bố, trạng thái hash on-chain.
- NĐT: khối "Quản trị và công bố" trên trang tài sản: danh sách công bố, nhãn "Bất thường", nút đối chiếu hash.
- "Sổ cái", VI + EN.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_disclosures.py`
- `backend/app/api/disclosures.py` (mới), `backend/app/main.py`
- `frontend/src/app/dashboard/disclosures/**` (mới), `frontend/src/components/AppShell.tsx`, trang tài sản NĐT, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_disclosures_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- Sổ lệnh (chỉ gọi halt có sẵn), test có sẵn

## Tiêu chí xong
- [ ] Migration mới tạo `disclosures`; lên/xuống được.
- [ ] Có đủ loại định kỳ (tháng, quý, năm có kiểm toán, định giá lại năm) và bất thường (trống phòng, hư hỏng, kiện tụng, định giá > 10%, đổi quản lý).
- [ ] Công bố lưu hash tệp và ghi on-chain; có API đối chiếu hash.
- [ ] Công bố bất thường có thể kèm dừng giao dịch của tài sản, có nhật ký.
- [ ] NĐT nhận thông báo và thấy công bố trên trang tài sản.
- [ ] VI + EN; "Sổ cái"; `make check-backend` 0 failed; `tsc`/`eslint` 0 lỗi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-03-disclosures (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-03-disclosures.md fully first.

Task (spec flow F9, steps 1-2): disclosures with types.
- New table disclosures (new migration after the latest, reversible): category periodic/extraordinary; kinds
  monthly_operations, quarterly_finance, annual_audited, annual_valuation, vacancy, damage, litigation, valuation_change,
  manager_change, other; file hash; halt_trading flag; status draft -> published.
- New router backend/app/api/disclosures.py: create draft (issuer), publish (anchor the file hash in DocumentRegistry with
  purpose ISSUER_ATTEST and docType keccak256("DISCLOSURE_PERIODIC"/"DISCLOSURE_EXTRAORDINARY") - attest only accepts
  ISSUER_ATTEST/COMPLIANCE_REVIEW; do not change the contract), list per asset, detail, verify hash, due periodic reports; notify holders; if halt_trading, halt secondary
  trading for the asset using the existing P2-02 halt and write the audit log.
- UI: issuer "Công bố thông tin" screen; investor asset page block "Quản trị và công bố".

Rules:
- Follow TDD: failing tests first in backend/tests/test_disclosures_unit.py.
- Do not touch contracts/**; do not weaken existing tests.
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
