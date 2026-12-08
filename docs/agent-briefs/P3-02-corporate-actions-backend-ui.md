# P3-02 — Sự kiện doanh nghiệp: backend + màn hình "Mua lại / thanh lý"

- **Nhánh:** `p3-02-corporate-actions`
- **Agent chính:** Gemini · **Dự phòng:** Cursor
- **Lớp:** backend (migration mới) + frontend + đồng bộ chuỗi + pytest
- **Phụ thuộc:** **P3-01** (`RedemptionVault`), **P2-07** (mẫu biểu quyết "Bán tài sản", "Chấp nhận buyback").

## Mục tiêu
Nối `RedemptionVault` vào ứng dụng và máy trạng thái tài sản:
- Issuer: màn **"Mua lại / thanh lý"** — tạo đề nghị mua lại, nạp mUSDC vào vault, theo dõi số token được chào, phân bổ, redeem.
- NĐT: chào bán token cho đợt mua lại; redeem khi thanh lý; xem số mUSDC nhận được.
- Máy trạng thái tài sản: `operating → liquidating → closed` hiện do **admin** chuyển (có lý do). Gắn với chuỗi: vào `liquidating` khi biểu quyết bán tài sản được thực thi (`PropertyRecord` ForSale) và dừng giao dịch; `closed` khi thanh lý tất toán (SPV đóng).

## Bối cảnh
- `contracts/src/RedemptionVault.sol` (P3-01): buyback (`createBuyback`, `fundBuyback`, `tender`, `finalizeBuyback`, `claimBuyback`), thanh lý (`openLiquidation`, `fundLiquidation`, `redeem`, `sweepLiquidation`), sự kiện tương ứng.
- Máy trạng thái: `ASSET` trong `backend/app/services/workflow.py`: `("operating", "liquidating"): Rule(("admin",), reason=True)`, `("liquidating", "closed"): Rule(("admin",), reason=True)`; có vai trò `SYSTEM` cho chuyển do chuỗi quan sát được (ví dụ offering → operating).
- Đồng bộ sự kiện theo cursor: `ChainSyncCursor`.
- Biểu quyết: `GovernanceProposal` (P2-07 thêm `template`, `stage`).
- Dừng giao dịch theo tài sản: `OrderSettlement.setTradingPaused` (P2-01), API halt (P2-02).

## Thiết kế bắt buộc
**Bảng mới** `corporate_actions` (migration số kế tiếp): id, asset_id, kind (`buyback/liquidation`), onchain_id, proposal_row_id (nullable, liên kết biểu quyết), price_per_token_raw, max_amount_raw, funded_raw, start, end, status, contract_hash (hash HĐ mua bán khi thanh lý), created_by, created_at.
Bảng `corporate_action_positions`: corporate_action_id, holder, tendered_raw, accepted_raw, paid_raw, claimed (bool).

**Backend** (router mới `backend/app/api/corporate_actions.py`, prefix `/corporate-actions`):
- `POST /corporate-actions/assets/{asset_id}/buybacks` (Issuer) → chuẩn bị giao dịch `createBuyback` cho ví Issuer ký (theo mẫu wallet_actions nếu có).
- `POST /corporate-actions/{id}/fund` (Issuer).
- `POST /corporate-actions/{id}/tender`, `POST /corporate-actions/{id}/claim` (NĐT).
- `POST /corporate-actions/assets/{asset_id}/liquidations` (Issuer/admin), `/fund`, `/redeem`, `/sweep`.
- `POST /corporate-actions/{id}/sale-contract` {file} → lưu hash, ghi `PropertyRecord.recordDecision` qua timelock/governance nếu cần; ít nhất lưu hash + tài liệu.
- `GET /corporate-actions/assets/{asset_id}`, `GET /corporate-actions/{id}`, `GET /corporate-actions/mine`.
- `POST /corporate-actions/sync`: đọc sự kiện vault qua cursor.
- Máy trạng thái: thêm chuyển do hệ thống: khi `PropertyRecord` chuyển `ForSale` (sự kiện) → tài sản `operating → liquidating` bởi `SYSTEM`, đồng thời dừng giao dịch thứ cấp của tài sản (halt P2-02). Khi sweep/tất toán xong và SPV đóng → `liquidating → closed` (admin xác nhận, có lý do). Không xóa cạnh admin cũ.
- Cạnh F8: giá bán thấp hơn định giá quá ngưỡng → cần biểu quyết lần hai: backend cảnh báo và yêu cầu liên kết một đề xuất biểu quyết đã thông qua trước khi mở thanh lý.

**Frontend:**
- Issuer/Admin: màn **"Mua lại / thanh lý"**: danh sách sự kiện, tạo đề nghị mua lại (giá, số lượng tối đa, cửa sổ), nạp mUSDC, tiến độ chào mua, tỷ lệ phân bổ; thanh lý: trạng thái PropertyRecord, hash HĐ mua bán, tiền đã nạp, tỷ lệ redeem, hạn, nút sweep.
- NĐT: khối trên trang tài sản hoặc "Thu nhập": "Chào bán lại cho Issuer" (nhập số lượng, ký), "Đổi token lấy tiền thanh lý".
- "Sổ cái", VI + EN.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_corporate_actions.py`
- `backend/app/api/corporate_actions.py` (mới), `backend/app/services/corporate_actions.py` (mới), `backend/app/main.py`
- `backend/app/services/workflow.py` (thêm cạnh SYSTEM cho liquidating; không đổi cạnh cũ)
- `frontend/src/app/dashboard/corporate-actions/**` (mới), `frontend/src/components/AppShell.tsx`, trang tài sản NĐT, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_corporate_actions_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- Sổ lệnh (trừ gọi halt có sẵn), sổ vận hành
- Test có sẵn

## Tiêu chí xong
- [ ] Migration mới tạo `corporate_actions`, `corporate_action_positions`; lên/xuống được.
- [ ] API mua lại và thanh lý nối với `RedemptionVault`; đồng bộ sự kiện qua cursor.
- [ ] Tài sản chuyển `operating → liquidating` khi PropertyRecord ForSale (SYSTEM) và giao dịch thứ cấp của tài sản bị dừng; `closed` khi tất toán, có lý do + nhật ký.
- [ ] Giá bán thấp hơn định giá quá ngưỡng → cần biểu quyết lần hai (kiểm tra có đề xuất đã thông qua).
- [ ] Màn Issuer "Mua lại / thanh lý" và khối NĐT chào bán lại / redeem; VI + EN; "Sổ cái".
- [ ] `make check-backend` 0 failed; `tsc`/`eslint` 0 lỗi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make migrate    # cần lab
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-02-corporate-actions (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-02-corporate-actions-backend-ui.md fully first.
Also read contracts/src/RedemptionVault.sol (P3-01) for exact functions and events.

Task (spec flow F8): connect RedemptionVault to the app.
- New tables corporate_actions and corporate_action_positions (new migration after the latest, reversible).
- New router backend/app/api/corporate_actions.py: issuer buyback create/fund, investor tender/claim, liquidation
  open/fund/redeem/sweep, sale contract hash upload, list/detail/mine, sync vault events via ChainSyncCursor.
- State machine (backend/app/services/workflow.py): add SYSTEM transitions: PropertyRecord ForSale -> asset
  operating -> liquidating, and halt secondary trading for that asset (existing halt from P2-02); liquidating -> closed
  after settlement with admin confirmation and reason. Keep existing admin edges.
- If the sale price is below valuation beyond the threshold, require a passed second governance vote before opening liquidation.
- UI: issuer/admin "Mua lại / thanh lý" screen; investor block to tender tokens to a buyback or redeem in liquidation.

Rules:
- Follow TDD: failing tests first in backend/tests/test_corporate_actions_unit.py.
- Do not touch contracts/** or existing tests.
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
