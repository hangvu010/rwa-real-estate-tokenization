# P3-05 — Đóng băng/cưỡng chế có mã lý do + căn cứ, và cổng Kiểm toán

- **Nhánh:** `p3-05-audit-portal`
- **Agent chính:** Gemini · **Dự phòng:** Codex
- **Lớp:** backend (migration mới) + frontend + pytest (không sửa hợp đồng)
- **Phụ thuộc:** **P1-08** (vai trò auditor), **P2-01/P2-02** (số đã khớp trên OrderSettlement để đối chiếu), **P3-02** (sự kiện doanh nghiệp vào nhật ký). Làm sau P3-04.

## Mục tiêu
Đặc tả F9 bước 4–5 và màn "Kiểm toán":
1. **Đóng băng và chuyển cưỡng chế** (`setFrozen` / `forcedTransfer`, có sẵn) **bắt buộc kèm lý do có mã và hash văn bản căn cứ** (lệnh tòa, quyết định cơ quan). **Gỡ đóng băng cũng cần lý do và ghi nhật ký.** Có thể thu hồi claim ONCHAINID nếu cần (chỉ liên kết sang chức năng có sẵn nếu đã có).
2. **Cổng Kiểm toán** (chỉ đọc, xuất báo cáo, không có quyền ghi):
   - **Nhật ký kiểm toán**: lọc theo người, tài sản, loại; đối chiếu hash on-chain (RiskAnchor có sẵn).
   - **Đối chiếu chain–DB**: sổ cổ đông on-chain so với DB, tiền escrow so với lệnh, **số đã khớp trên OrderSettlement** so với `orders.filled_raw`.
   - **Báo cáo kỳ**: link sang màn ký báo cáo kỳ (P2-06).
   - Xuất CSV/PDF.

## Bối cảnh
- Đóng băng: `POST` trong `backend/app/api/kyc.py` (`FreezeBody`, `set_frozen` gọi `token.functions.setFrozen`), trang `frontend/src/app/dashboard/freeze/page.tsx`.
- Cưỡng chế: `backend/app/api/forced.py` (`ForcedTransferBody` có `reason` dạng chữ tự do, `REASON_MIN`/`REASON_MAX`), trang `frontend/src/app/dashboard/forced/`.
- Nhật ký băm: `GET /workflow/audit`, `GET /workflow/audit/verify`, `POST/GET /workflow/audit/anchor` (`backend/app/api/workflow.py`), trang `frontend/src/app/dashboard/audit/page.tsx`.
- Đối chiếu: `GET /sync-status`, reconcile (`backend/app/api/system.py`), trang `frontend/src/app/dashboard/sync/page.tsx`.
- Xuất CSV: `backend/app/api/export.py` (`/audit.csv`, `/holders/{asset_id}.csv`...).
- `AuditSign` (bảng nhật ký hành động on-chain cũ) và `StateTransition` (nhật ký băm P0).

## Thiết kế bắt buộc
**Mã lý do** (hằng trong backend, có nhãn VI/EN): `COURT_ORDER`, `AUTHORITY_DECISION`, `AML_SUSPICION`, `KYC_EXPIRED`, `LOST_WALLET_RECOVERY`, `ERROR_CORRECTION`, `OTHER` (OTHER bắt buộc mô tả ≥ 20 ký tự).
**Bảng mới** `enforcement_actions` (migration số kế tiếp): id, kind (`freeze/unfreeze/forced_transfer/claim_revoke`), asset_id, target_user_id, reason_code, reason_text, basis_doc_sha256, basis_doc_uri, tx_hash, actor_id, created_at.
- `freeze`, `unfreeze`, `forced_transfer`: **bắt buộc** `reason_code` + `basis_doc` (tệp → sha256) trừ `ERROR_CORRECTION`/`KYC_EXPIRED` (chỉ cần mô tả). Thiếu → 400.
- Ghi vào nhật ký băm (`workflow.append_audit`, entity_type `enforcement`).
- Không đổi hợp đồng: hash căn cứ lưu off-chain + trong nhật ký băm (được neo bởi RiskAnchor).

**API cổng kiểm toán** (router mới `backend/app/api/auditor.py`, prefix `/auditor`, chỉ `auditor` và `admin`, **chỉ GET**):
- `GET /auditor/audit-log?actor=&asset_id=&entity_type=&from=&to=` (gộp `StateTransition` + `AuditSign` + `enforcement_actions`), kèm kết quả `verify` và head đã neo.
- `GET /auditor/reconcile/holders/{asset_id}`: số dư on-chain (holders snapshot) vs DB.
- `GET /auditor/reconcile/escrow`: token escrow Marketplace vs các niêm yết đang mở; mUSDC OfferingEscrow vs đăng ký.
- `GET /auditor/reconcile/orders`: `OrderSettlement.filled(orderHash)` vs `orders.filled_raw`.
- `GET /auditor/export/{report}.csv` (audit-log, holders, enforcement, reconcile).
- Test: mọi phương thức ghi trên router này không tồn tại; auditor gọi API ghi ở router khác → 403.

**Frontend:**
- Form đóng băng/gỡ đóng băng/cưỡng chế: chọn **mã lý do**, mô tả, tải **văn bản căn cứ** (hiện hash), xác nhận.
- Menu **Kiểm toán**: 3 tab Nhật ký kiểm toán (lọc + trạng thái chuỗi băm + neo on-chain), Đối chiếu chain–DB (bảng lệch, màu theo mức), Báo cáo kỳ (link P2-06); nút xuất CSV.
- "Sổ cái", VI + EN.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_enforcement_actions.py`
- `backend/app/api/kyc.py` (đóng băng), `backend/app/api/forced.py` (cưỡng chế), `backend/app/api/auditor.py` (mới), `backend/app/main.py`
- `frontend/src/app/dashboard/freeze/`, `frontend/src/app/dashboard/forced/`, `frontend/src/app/dashboard/auditor/**` (mới), `frontend/src/components/AppShell.tsx`, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_enforcement_audit_unit.py`

## File KHÔNG được đụng
- `contracts/**`; logic nhật ký băm và RiskAnchor (chỉ đọc); test có sẵn (nếu test cũ gửi `reason` tự do cho cưỡng chế thì **giữ tương thích**: `reason` cũ được hiểu là `OTHER` + mô tả).

## Tiêu chí xong
- [ ] Migration mới tạo `enforcement_actions`; lên/xuống được.
- [ ] Đóng băng, gỡ đóng băng, cưỡng chế bắt buộc mã lý do + hash văn bản căn cứ (trừ mã được miễn); thiếu → 400; có nhật ký băm.
- [ ] Test cũ của cưỡng chế vẫn pass (tương thích `reason` cũ).
- [ ] Router `/auditor` chỉ có GET; auditor bị 403 ở mọi API ghi.
- [ ] Đối chiếu: holders on-chain vs DB, escrow vs lệnh, `OrderSettlement.filled` vs `orders.filled_raw`.
- [ ] Xuất CSV các báo cáo kiểm toán.
- [ ] Màn Kiểm toán 3 tab + form lý do có mã; VI + EN; "Sổ cái".
- [ ] `make check-backend` 0 failed; `tsc`/`eslint` 0 lỗi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-05-audit-portal (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-05-freeze-reasons-audit-portal.md fully first.

Task (spec flow F9, steps 4-5):
1. Freeze, unfreeze and forced transfer must carry a reason code (COURT_ORDER, AUTHORITY_DECISION, AML_SUSPICION,
   KYC_EXPIRED, LOST_WALLET_RECOVERY, ERROR_CORRECTION, OTHER) and the sha256 of a basis document (exempt:
   ERROR_CORRECTION, KYC_EXPIRED). New table enforcement_actions (new migration after the latest, reversible). Write each
   action to the hash-chained audit log. Keep backward compatibility: an old free-text `reason` maps to OTHER + text so
   existing tests still pass. Do not change contracts.
2. Auditor portal: new GET-only router backend/app/api/auditor.py for auditor/admin: merged audit log with filters and
   chain verification + anchored head; reconciliations (on-chain holders vs DB, Marketplace/OfferingEscrow escrow vs
   orders/subscriptions, OrderSettlement.filled(orderHash) vs orders.filled_raw); CSV exports.
   Auditor must get 403 on every write endpoint elsewhere.
3. UI: reason-code + basis-document forms on freeze/forced pages; "Kiểm toán" menu with tabs audit log, chain-DB
   reconciliation, period reports (link to P2-06).

Rules:
- Follow TDD: failing tests first in backend/tests/test_enforcement_audit_unit.py.
- Do not touch contracts/**, the audit chain logic or existing tests.
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
