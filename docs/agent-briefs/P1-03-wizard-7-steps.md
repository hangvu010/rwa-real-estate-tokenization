# P1-03 — Wizard hồ sơ 7 bước đúng đặc tả

- **Nhánh:** `p1-03-wizard`
- **Agent chính:** Gemini · **Dự phòng:** Codex
- **Lớp:** backend (migration 0015) + frontend + pytest + e2e

## Mục tiêu
Wizard hồ sơ của bên phát hành hiện có 7 bước nhưng là: Thông tin → GCN → Token và SPV → **Nộp và xét duyệt** → **Token hóa** → Điều khoản chào bán → **Lên lịch**. Đặc tả yêu cầu 7 bước đều là **thu thập hồ sơ**, còn nộp/duyệt/token hóa/lên lịch là hành động sau đó.

7 bước theo đặc tả (trang "Đặc tả nghiệp vụ"):
1. **Thông tin cơ bản**: tên, loại (căn hộ, nhà phố, đất, tòa văn phòng), địa chỉ tỉnh/xã, tọa độ, diện tích đất và sàn, năm xây, số tầng, hiện trạng.
2. **Giấy chứng nhận**: ảnh/PDF GCN, số phát hành, số vào sổ, thửa, tờ bản đồ, mục đích, thời hạn, hình thức sở hữu, tên chủ sở hữu (OCR gợi ý, người dùng xác nhận).
3. **Pháp lý và giấy tờ chủ sở hữu**: CCCD/ĐKKD, đồng ý của đồng sở hữu, không tranh chấp, không kê biên, thế chấp, quy hoạch, giấy phép xây dựng, hợp đồng thuê hiện hữu.
4. **Ảnh và kiểm định**: ảnh ngoài/trong/giấy tờ, báo cáo kiểm định kỹ thuật. Tối thiểu **6 ảnh + 1 báo cáo kiểm định**.
5. **Định giá độc lập**: ≥ 2 thẩm định viên, mỗi người báo cáo + giá trị (mUSDC) + hiệu lực + ký EIP-712; so với ước tính AI.
6. **SPV**: tên, mã số doanh nghiệp, vốn điều lệ, người đại diện, điều lệ, hợp đồng chuyển nhượng, GCN mới đứng tên SPV.
7. **Điều khoản chào bán**: % chào bán, giá token (**mặc định 50 mUSDC**), tổng cung tối đa, soft/hard cap, min/max mỗi NĐT, thời gian mở/đóng, % giữ lại + lockup, phí, lợi suất dự kiến, **công tắc NQ05 (mặc định tắt)**.

Cột phải luôn hiện **"Tóm tắt hồ sơ"**: phần đã đủ, phần còn thiếu, giá token, trạng thái NQ05, nút **Nộp duyệt** chỉ sáng khi đủ.

## Bối cảnh
- Trang wizard: `frontend/src/app/dashboard/dossiers/[id]/page.tsx` (các component `StepInfo`, `StepCertificate`, `StepSpv`, `StepSubmit`, `StepTokenize`, `StepTerms`, `StepSchedule`).
- Dữ liệu hồ sơ: `AssetDossier` trong `backend/app/models/db.py` (hiện có title, subtype, address, area_m2, certificate_no, certificate_sha256, legal_checklist, valuation_raw, max_supply_tokens…), `Spv`, `Offering` (có `price_raw` mặc định `50000000`, `foreign_only` = NQ05).
- Tài liệu gắn với `PropertyDocument.real_estate_id`, mà RealEstate chỉ có sau khi token hóa → cần chỗ lưu tài liệu/ảnh của hồ sơ **trước** token hóa.
- Checklist pháp lý của Compliance: `workflow.LEGAL_CHECKLIST` (6 mục).

## File được sửa
- `backend/app/models/db.py` (thêm cột/bảng cho hồ sơ: chi tiết GCN, tài liệu/ảnh hồ sơ, lợi suất dự kiến…)
- `backend/alembic/versions/0015_*.py` (mới, `down_revision = "0014"`)
- `backend/app/api/workflow.py` (API hồ sơ: đọc/ghi trường mới, tải tài liệu hồ sơ, tính "đủ/thiếu")
- `frontend/src/app/dashboard/dossiers/[id]/page.tsx` và component con nếu tách ra
- `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới: `backend/tests/test_dossier_wizard_unit.py`; e2e `frontend/e2e/rwa.spec.ts` chỉ thêm, không xoá ca cũ

## File KHÔNG được đụng
- `contracts/**`
- Máy trạng thái (các cạnh chuyển trạng thái) và nhật ký kiểm toán
- `OfferingEscrow`, logic đăng ký mua
- Trang Tài sản danh sách của issuer (`frontend/src/app/dashboard/page.tsx`) trừ khi bắt buộc để liên kết

## Các bước
1. Backend: migration 0015 + API lưu trường/tài liệu mới của hồ sơ; endpoint trả danh sách mục "đủ/thiếu" của 7 bước.
2. Test backend đỏ → xanh cho: lưu trường mới, đếm ảnh ≥ 6, có báo cáo kiểm định, chặn nộp khi thiếu.
3. Frontend: sắp lại 7 bước theo đặc tả; chuyển Nộp/Token hóa/Lên lịch thành thanh hành động theo trạng thái (không còn là "bước" trong wizard).
4. Cột phải "Tóm tắt hồ sơ".
5. Song ngữ VI/EN, dùng token `--ds-*`.

## Tiêu chí xong
- [ ] Wizard hiện đúng 7 bước của đặc tả; nộp duyệt/token hóa/lên lịch là hành động theo trạng thái.
- [ ] Có cột "Tóm tắt hồ sơ"; nút Nộp duyệt chỉ bật khi đủ.
- [ ] Bước 4 kiểm tra tối thiểu 6 ảnh + 1 báo cáo kiểm định.
- [ ] Giá mặc định 50 mUSDC, NQ05 mặc định tắt.
- [ ] Migration 0015 chạy lên/xuống được.
- [ ] Không đổi máy trạng thái.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
make e2e        # cần lab
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-03-wizard (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-03-wizard-7-steps.md fully first.

Task: reshape the issuer dossier wizard (frontend/src/app/dashboard/dossiers/[id]/page.tsx) into the 7 data-collection
steps from the spec: 1 basic info, 2 land-use certificate (GCN), 3 legal papers of the owner, 4 photos + technical
inspection (>= 6 photos and 1 inspection report), 5 independent valuation (>= 2 appraisers), 6 SPV, 7 offering terms
(default price 50 mUSDC, NQ05 foreign-only toggle default off). Submit-for-review, tokenize and schedule must become
state-dependent actions, not wizard steps. Add a right-hand "Tóm tắt hồ sơ" (dossier summary) panel listing complete /
missing parts, token price, NQ05 state, and a Submit button enabled only when complete.
Backend: add the missing dossier fields and a place to store dossier documents/photos before tokenization
(PropertyDocument is tied to RealEstate, which exists only after tokenization). New migration must be 0015 with
down_revision "0014". Add an API that returns per-step completeness.

Rules:
- Follow TDD: failing backend tests first (new file backend/tests/test_dossier_wizard_unit.py), then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/**.
- Do not change the state machines or the audit log.
- Do not modify, delete, skip or weaken existing tests; you may only add e2e cases.
- UI: "Sổ cái" design tokens (--ds-*), light sidebar, app name from APP_NAME. Every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0; make check. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
