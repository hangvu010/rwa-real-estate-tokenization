# P2-05 — Vận hành tài sản: hợp đồng thuê, sổ thu chi, quỹ dự phòng, sự cố

- **Nhánh:** `p2-05-operations-ledger`
- **Agent chính:** Gemini · **Dự phòng:** Cursor
- **Lớp:** backend (migration mới) + frontend + pytest
- **Phụ thuộc:** toàn bộ P1, nhất là **P1-08** (vai trò `property_manager` — Quản lý vận hành).

## Mục tiêu
Đặc tả F6, bước 1–3 và màn "Vận hành tài sản" của Quản lý vận hành: **mỗi đồng cổ tức truy được về hợp đồng thuê, phiếu thu và phiếu chi đã được duyệt.**
- Hợp đồng thuê: bên thuê, giá thuê, tiền cọc, thời hạn, kỳ thanh toán, điều khoản tăng giá, tệp hợp đồng (lưu hash).
- Sổ thu chi: tiền thuê đã thu, phí quản lý (8–12%), bảo trì, thuế đất, bảo hiểm, phí SPV; mỗi dòng có chứng từ; quy đổi sang **mUSDC**.
- Trích quỹ dự phòng: dự phòng trống phòng (3–5%) và bảo trì (1–3%) theo chính sách trong bản cáo bạch.
- Sự cố và bảo trì: mô tả, ảnh, báo giá; nút "Chuyển thành đề xuất biểu quyết" chỉ là liên kết/giữ chỗ tới P2-07.

Chưa làm duyệt báo cáo kỳ và phân phối (P2-06).

## Bối cảnh
- Vai trò ứng dụng: P1-08 thêm `property_manager`. Kiểm tra `require_role` trong backend và menu theo vai trò trong `frontend/src/components/AppShell.tsx`.
- Tài sản: `RealEstate` (`backend/app/models/db.py`, có `token_address`), hồ sơ `AssetDossier`. Trạng thái tài sản `operating` (xem `ASSET` trong `backend/app/services/workflow.py`).
- Tài liệu/tệp: `PropertyDocument` (gắn `real_estate_id`), hash sha256. Nhật ký băm: `workflow.append_audit`.
- Tiền lưu chuỗi số nguyên raw (mUSDC 6 chữ số thập phân).

## Thiết kế bắt buộc
**Bảng mới** (migration số kế tiếp sau migration mới nhất — `ls backend/alembic/versions`):
- `leases`: id, asset_id, tenant_name, tenant_tax_code (tùy chọn), rent_raw, deposit_raw, start_date, end_date, payment_period (month/quarter), escalation_json (điều khoản tăng giá), file_sha256, file_uri, status (`draft/active/ended/terminated`), created_by, created_at.
- `ledger_entries`: id, asset_id, lease_id (nullable), period (YYYY-MM), kind (`income/expense`), category (`rent`, `management_fee`, `maintenance`, `land_tax`, `insurance`, `spv_fee`, `other`), amount_raw (mUSDC), currency_note (ghi chú nếu quy đổi từ VND + tỷ giá), doc_sha256, doc_uri, note, created_by, created_at, voided (bool), void_reason.
- `reserve_policies`: asset_id, vacancy_bps (300–500), maintenance_bps (100–300), updated_by.
- `incidents`: id, asset_id, title, description, photo_sha256_json, quote_raw, status (`open/in_progress/resolved`), proposal_ref (nullable), created_by.

**API** (router mới `backend/app/api/operations.py`, prefix `/operations`):
- CRUD hợp đồng thuê: `GET/POST /operations/assets/{asset_id}/leases`, `PUT /operations/leases/{id}`.
- Sổ thu chi: `GET/POST /operations/assets/{asset_id}/ledger?period=`, `POST /operations/ledger/{id}/void` (không xóa cứng, chỉ đánh dấu + lý do).
- Chính sách dự phòng: `GET/PUT /operations/assets/{asset_id}/reserves`.
- Tổng hợp kỳ: `GET /operations/assets/{asset_id}/periods/{period}/summary` → thu, chi theo danh mục, dự phòng trống phòng, dự phòng bảo trì, **lợi nhuận phân phối được** = thu − chi − dự phòng. Kỳ trống (thu = 0) vẫn trả về, kèm cờ `vacant`.
- Sự cố: `GET/POST /operations/assets/{asset_id}/incidents`, `PUT /operations/incidents/{id}`.
- Quyền: `property_manager` ghi hợp đồng thuê/sổ/sự cố của tài sản được giao; issuer và auditor đọc; admin đọc. Mọi thao tác ghi → `append_audit` (entity_type `lease` / `ledger`).

**Frontend:**
- Menu "Vận hành tài sản" cho Quản lý vận hành, 3 trang con/tab: **Hợp đồng thuê**, **Sổ thu chi**, **Sự cố và bảo trì**.
- Sổ thu chi dạng bảng sổ cái: cột ngày, kỳ, loại, danh mục, số tiền (mUSDC, căn phải, tabular-nums), chứng từ (hash rút gọn + nút xem), người ghi; dòng tổng cuối bảng; khối tổng hợp kỳ (thu, chi, dự phòng, lợi nhuận phân phối được).
- Dùng token `--ds-*`, menu trái sáng, chuỗi mới VI + EN.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_operations.py`
- `backend/app/api/operations.py` (mới), `backend/app/services/operations.py` (mới), `backend/app/main.py`
- `frontend/src/app/dashboard/operations/**` (mới), `frontend/src/components/AppShell.tsx`, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_operations_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- `backend/app/api/dividends.py`, `DividendDistributor` (P2-06)
- Máy trạng thái tài sản
- Test có sẵn

## Tiêu chí xong
- [ ] Migration mới (số kế tiếp, lên/xuống được) tạo `leases`, `ledger_entries`, `reserve_policies`, `incidents`.
- [ ] Quản lý vận hành tạo/sửa hợp đồng thuê và ghi thu chi có chứng từ (hash); không xóa cứng dòng sổ, chỉ void có lý do.
- [ ] Tổng hợp kỳ tính đúng: lợi nhuận phân phối được = thu − chi − dự phòng trống phòng − dự phòng bảo trì; dự phòng theo bps trong khoảng 3–5% / 1–3% (từ chối ngoài khoảng).
- [ ] Kỳ trống vẫn có tổng hợp, cờ `vacant`.
- [ ] Quyền phía server: chỉ `property_manager` ghi; issuer/auditor/admin đọc; mọi ghi có nhật ký băm.
- [ ] Giao diện 3 tab Vận hành theo "Sổ cái", VI + EN.
- [ ] `make check-backend` 0 failed; `tsc`/`eslint` 0 lỗi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make migrate    # cần lab
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-05-operations-ledger (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-05-operations-lease-ledger.md fully first.

Task (spec flow F6, steps 1-3): build asset operations for the property_manager role (added in P1-08).
- New tables leases, ledger_entries, reserve_policies, incidents in a new migration numbered after the latest in
  backend/alembic/versions/ (reversible). Amounts are raw mUSDC strings (6 decimals).
- New router backend/app/api/operations.py: lease CRUD, ledger entries with receipt hash (no hard delete: void with
  reason), reserve policy (vacancy 300-500 bps, maintenance 100-300 bps), period summary
  (distributable = income - expenses - vacancy reserve - maintenance reserve; vacant periods still returned with vacant=true),
  incidents (description, photos, quote; "turn into governance proposal" is a placeholder link for P2-07).
- Server-side roles: property_manager writes; issuer, auditor, admin read. Every write goes to the hash-chained audit log.
- Frontend: "Vận hành tài sản" menu for property_manager with tabs Hợp đồng thuê, Sổ thu chi, Sự cố và bảo trì;
  ledger-style table with totals and period summary.

Rules:
- Follow TDD: failing tests first in backend/tests/test_operations_unit.py.
- UI: "Sổ cái" tokens (--ds-*), light sidebar, APP_NAME, no cream/grain; every new string in VI and EN.
- Do not touch contracts/**, dividends, the asset state machine, or existing tests.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
