# P2-06 — Báo cáo kỳ ký xác nhận + phân phối Merkle có thuế khấu trừ

- **Nhánh:** `p2-06-period-report-distribution`
- **Agent chính:** Cursor · **Dự phòng:** Codex
- **Lớp:** backend (migration mới) + frontend + pytest (hợp đồng chỉ khi thật cần)
- **Phụ thuộc:** **P2-05** (sổ thu chi, tổng hợp kỳ, quỹ dự phòng). P1-08 (vai trò auditor ký báo cáo).

## Mục tiêu
Đặc tả F6, bước 4–6:
- **Duyệt báo cáo kỳ**: báo cáo lãi lỗ kỳ (từ tổng hợp P2-05) được **Issuer và Kiểm toán ký EIP-712**, hash báo cáo ghi vào `DocumentRegistry`.
- **Phân phối**: Issuer tạo kỳ phân phối **từ báo cáo đã duyệt** (không nhập tay tổng tiền), dùng `DividendDistributor` Merkle có sẵn với snapshot block.
- **Thuế khấu trừ trên cổ tức**: lưu và hiện trường "thuế khấu trừ" theo từng NĐT; **mức thuế chưa chốt** (đặc tả ghi "cần xác minh") → để **cấu hình được, mặc định 0 bps**, không ghi cứng.
- Nhận và tất toán: NĐT claim bằng proof; hết hạn reclaim về quỹ dự phòng (có sẵn).
- Màn NĐT "Thu nhập": kỳ, số tiền gộp (mUSDC), thuế khấu trừ, thực nhận, báo cáo kỳ, nút nhận.

## Bối cảnh
- `backend/app/api/dividends.py`: `/preview`, `/distribute`, `/merkle/preview`, `/merkle`, `/{id}/proof`, `/{id}/claim`, `/{id}/reclaim`, `/sync`, `/mine`.
- `backend/app/services/dividends_merkle.py` + `backend/app/services/holders.py` (`with_escrow_owners`: token escrow tính cho người bán).
- `DividendDistributor.sol`: `createDistribution`, `claim`, `reclaim`. Đặc tả: "Giữ, thêm trường thuế khấu trừ và hash báo cáo kỳ" → **ưu tiên lưu off-chain** (bảng DB) và ghi hash báo cáo qua `DocumentRegistry.attest` nếu làm được mà không sửa hợp đồng. Chỉ sửa hợp đồng nếu bắt buộc, và ghi lý do.
- Ký EIP-712 mẫu: thẩm định viên ký báo cáo định giá (`backend/app/api/valuation.py`: `POST /valuation/appraisals/prepare` → ký typed-data → `POST /valuation/appraisals/{id}/signature`). Làm theo mẫu này.
- `DocumentRegistry`: `DocumentAttestation(assetToken, documentHash, cid, docType, purpose, nonce, deadline)`; đã có các hằng purpose `ISSUER_ATTEST`, `COMPLIANCE_REVIEW`. `attest` chỉ nhận 2 purpose này (khác thì revert `InvalidPurpose`) → **không thêm purpose**, dùng purpose `ISSUER_ATTEST` với `docType = keccak256("PERIOD_REPORT")`.
- P2-05: `GET /operations/assets/{asset_id}/periods/{period}/summary`.

## Thiết kế bắt buộc
**Bảng mới** (migration số kế tiếp):
- `period_reports`: id, asset_id, period (YYYY-MM hoặc YYYY-Qn), income_raw, expense_raw, reserve_raw, distributable_raw, report_sha256, report_uri, status (`draft → pending_signatures → approved → distributed`), issuer_signature, issuer_signed_at, auditor_signature, auditor_signed_at, registry_tx, created_at.
- Cột mới trên `dividend_distributions`: `period_report_id` (nullable), `tax_bps` (mặc định 0).
- Cột mới trên `dividend_payouts`: `gross_raw`, `tax_raw`, `net_raw`.

**Luồng:**
1. Issuer tạo báo cáo kỳ từ tổng hợp P2-05 (số liệu lấy từ sổ, không sửa tay; nếu cần điều chỉnh thì phải thêm dòng sổ ở P2-05).
2. Sinh file báo cáo (PDF hoặc DOCX — repo có `docx_service.py`), tính sha256.
3. `GET /operations/period-reports/{id}/typed-data` → Issuer ký, rồi Auditor ký (`PeriodReport(address assetToken, string period, uint256 distributable, bytes32 reportHash)`), domain của backend (giống mẫu valuation).
4. Đủ 2 chữ ký → `approved`; ghi hash vào `DocumentRegistry` (purpose `ISSUER_ATTEST`, `docType = keccak256("PERIOD_REPORT")`).
5. Issuer tạo phân phối Merkle từ báo cáo đã duyệt: `total = distributable_raw`; mỗi NĐT: `gross = theo tỷ lệ token tại snapshot`, `tax = gross * tax_bps / 10000`, `net = gross - tax`. **Phân phối on-chain theo `net`**; phần thuế giữ lại ở ví thuế (`taxWallet`, cùng ví với P2-01/P2-04). Nếu `tax_bps = 0` thì như cũ.
   - Nếu không chuyển được phần thuế on-chain mà không sửa `DividendDistributor`: ghi nhận off-chain và nêu rõ trong báo cáo gói.
6. Kỳ phân phối 0 đồng (tài sản trống): vẫn phải công bố, kèm lý do; không tạo phân phối on-chain.
7. NĐT bị đóng băng: phần của họ giữ lại, không mất (hành vi có sẵn — xác nhận bằng test).

**API:**
- `POST /operations/assets/{asset_id}/period-reports` {period}
- `GET /operations/period-reports/{id}`, `GET /operations/period-reports/{id}/typed-data`, `POST /operations/period-reports/{id}/sign` {signature}
- `POST /dividends/merkle` nhận thêm `period_report_id`; từ chối nếu báo cáo chưa `approved` (409 `period_report_not_approved`). Giữ cách gọi cũ cho tài sản không có sổ vận hành? → **Không**: với tài sản đi theo hồ sơ (có dossier) bắt buộc có báo cáo; tài sản cũ (legacy) giữ cách cũ. Ghi rõ.
- `GET /dividends/mine` trả thêm `gross_raw`, `tax_raw`, `net_raw`, liên kết báo cáo kỳ.

**Frontend:**
- Issuer: "Phân phối" — danh sách báo cáo kỳ, trạng thái chữ ký, nút ký, nút tạo phân phối từ báo cáo đã duyệt.
- Auditor: "Báo cáo kỳ" — xem chứng từ của sổ thu chi, ký EIP-712.
- NĐT: "Thu nhập" — bảng kỳ: gộp, thuế khấu trừ, thực nhận, báo cáo kỳ, nút nhận.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_period_reports.py`
- `backend/app/api/operations.py` (báo cáo kỳ), `backend/app/api/dividends.py`, `backend/app/services/dividends_merkle.py`, `backend/app/services/eip712.py`
- `frontend/src/app/dashboard/dividends/page.tsx`, trang auditor (xem `frontend/src/components/roles/`), `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_period_report_unit.py`

## File KHÔNG được đụng
- `contracts/**` (trừ khi bắt buộc — ghi lý do)
- Sổ thu chi P2-05 (chỉ đọc)
- Test có sẵn

## Tiêu chí xong
- [ ] Migration mới tạo `period_reports` và thêm cột liên kết/thuế; lên/xuống được.
- [ ] Báo cáo kỳ lấy số từ sổ P2-05; cần chữ ký EIP-712 của **cả** Issuer và Auditor mới `approved`; hash vào DocumentRegistry.
- [ ] Phân phối Merkle cho tài sản theo hồ sơ chỉ tạo được từ báo cáo `approved`.
- [ ] Có `gross_raw`, `tax_raw`, `net_raw` theo từng NĐT; `tax_bps` cấu hình được, mặc định 0; không ghi cứng mức thuế cổ tức.
- [ ] Kỳ 0 đồng vẫn công bố kèm lý do.
- [ ] Màn NĐT "Thu nhập" hiện gộp / thuế / thực nhận / báo cáo kỳ / nút nhận; VI + EN; "Sổ cái".
- [ ] `make check-backend` 0 failed; test cũ không đổi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make migrate    # cần lab
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-06-period-report-distribution (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-06-period-report-distribution-tax.md fully first.

Task (spec flow F6, steps 4-6):
- Period reports built from the P2-05 ledger summary (no manual totals). Generate a report file (PDF/DOCX) and its sha256.
- Issuer and auditor both sign the report with EIP-712 (follow the appraisal signing pattern in backend/app/api/valuation.py:
  prepare typed data -> wallet signs -> submit signature). When both signed: status approved; anchor the report hash in
  DocumentRegistry (purpose ISSUER_ATTEST, docType keccak256("PERIOD_REPORT"); do not add purposes).
- Merkle distribution (backend/app/api/dividends.py, dividends_merkle.py) for dossier assets must be created from an approved
  period report (409 period_report_not_approved otherwise). Legacy assets keep the old way.
- Store per-investor gross_raw, tax_raw, net_raw; withholding tax_bps configurable, default 0 (the dividend tax rate is not
  decided yet - do not hard-code it). On-chain distribution uses net; keep the tax part in the tax wallet if possible
  without changing DividendDistributor; otherwise record it off-chain and say so.
- Zero-amount periods are still published with a reason. Frozen investors' share is held, not lost.
- UI: issuer "Phân phối", auditor "Báo cáo kỳ", investor "Thu nhập" (gross / tax / net / report / claim).

Rules:
- Follow TDD: failing tests first in backend/tests/test_period_report_unit.py.
- Avoid changing contracts/**; if unavoidable, explain why.
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN. Do not weaken existing tests.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
