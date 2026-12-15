# P1-04 — KYC nhiều cấp: wizard onboarding nhà đầu tư

- **Nhánh:** `p1-04-kyc-onboarding`
- **Agent chính:** Gemini · **Dự phòng:** Codex
- **Lớp:** backend (+ migration nếu cần) + frontend + pytest

## Mục tiêu
Nhà đầu tư tự làm KYC theo **wizard 5 bước**: hồ sơ → giấy tờ (OCR CCCD) → selfie → bảng hỏi → liên kết ví; có thanh tiến độ cấp KYC và claim ONCHAINID. Compliance duyệt và chọn bậc (1 phổ thông / 2 chuyên nghiệp), cư trú; hệ thống phát claim.

## Bối cảnh (trên `develop`)
- Backend đã có: `POST /kyc/submit`, `POST /kyc/{id}/approve?tier=1|2&foreign=&country=`, `reject`, `unwhitelist`; claim ONCHAINID KYC/TIER/RESIDENCY qua `backend/app/services/onchainid.py`.
- Máy trạng thái KYC (`docs/may-trang-thai-nhat-ky.md`): none/rejected/expired/revoked → pending → approved/rejected; lần từ chối thứ 3 khóa 30 ngày; hạn 365 ngày; đổi bậc `POST /workflow/kyc/{id}/tier`.
- OCR CCCD: `backend/app/api/ocr.py` (`POST /kyc/ocr`). AML: `backend/app/api/aml.py`.
- `KycApplication` và `InvestorProfile` trong `backend/app/models/db.py`.
- **Chưa có:** selfie, bảng hỏi nhà đầu tư, màn wizard 5 bước, thanh tiến độ claim.
- Bước "liên kết ví" (nhiều ví / một ONCHAINID) làm ở **P1-06**; ở đây chỉ hiện ví hiện tại và chỗ giữ chỗ "Sắp có" nếu P1-06 chưa xong.

## File được sửa
- `backend/app/api/kyc.py` (thêm lưu selfie + bảng hỏi, trả tiến độ onboarding)
- `backend/app/models/db.py` + migration mới (nếu cần; số kế tiếp sau migration mới nhất)
- `frontend/src/app/dashboard/profile/page.tsx` hoặc trang mới `frontend/src/app/dashboard/kyc/`
- Hàng đợi KYC của Compliance: `frontend/src/app/dashboard/review/page.tsx` (hiện selfie, bảng hỏi)
- `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới: `backend/tests/test_kyc_onboarding_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- Máy trạng thái KYC và quy tắc khóa 30 ngày
- Logic phát/thu hồi claim (`onchainid.py`) trừ khi chỉ đọc
- Test có sẵn

## Các bước
1. Backend: lưu selfie (ảnh, hash) và câu trả lời bảng hỏi vào hồ sơ KYC; API `GET /kyc/me/onboarding` trả tiến độ từng bước + claim đã có (KYC, TIER, RESIDENCY, hạn).
2. Test đỏ → xanh: nộp đủ 5 bước → pending; thiếu bước → không cho nộp; compliance xem được selfie/bảng hỏi.
3. Frontend NĐT: wizard 5 bước + thanh tiến độ cấp KYC/claim.
4. Frontend Compliance: hàng đợi hiện ảnh giấy tờ, OCR, selfie, bảng hỏi, chọn bậc + cư trú.

## Tiêu chí xong
- [ ] NĐT đi hết wizard 5 bước và nộp được hồ sơ.
- [ ] Thanh tiến độ hiện trạng thái KYC, bậc, cư trú, hạn claim.
- [ ] Compliance thấy selfie + bảng hỏi khi duyệt, chọn bậc 1/2.
- [ ] Không đổi máy trạng thái KYC; claim vẫn do compliance phát.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-04-kyc-onboarding (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-04-kyc-tiered-onboarding.md fully first.

Task: build the investor KYC onboarding wizard with 5 steps: profile, ID documents (existing CCCD OCR), selfie,
investor questionnaire, wallet link. Add a progress bar for KYC level and ONCHAINID claims (KYC, TIER, RESIDENCY,
expiry). Compliance's KYC queue must show the selfie and questionnaire and let compliance pick tier 1 (phổ thông) or
tier 2 (chuyên nghiệp) and residency when approving. The wallet-link step for multiple wallets is package P1-06; here
only show the current wallet (placeholder allowed).

Backend already has /kyc/submit, /kyc/{id}/approve?tier=&foreign=&country=, the KYC state machine and ONCHAINID claim
issuing. Store selfie (file + sha256) and questionnaire answers with the KYC application (new migration numbered after
the latest one in backend/alembic/versions/). Add GET /kyc/me/onboarding returning step progress and claims.

Rules:
- Follow TDD: failing backend tests first (new file backend/tests/test_kyc_onboarding_unit.py), then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/**.
- Do not change the KYC state machine or the 30-day lock rule.
- Do not modify, delete, skip or weaken existing tests.
- UI: "Sổ cái" design tokens (--ds-*), light sidebar, app name from APP_NAME. Every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0; make check. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
