# P1-08 — Vai trò mới: Thẩm định viên, Quản lý vận hành, Kiểm toán

- **Nhánh:** `p1-08-roles`
- **Agent chính:** Gemini · **Dự phòng:** Codex
- **Lớp:** backend + frontend (menu theo vai trò) + pytest

## Mục tiêu
Đặc tả: từ 4 vai trò lên các vai trò nghiệp vụ. Thêm vai trò ứng dụng:
- **Thẩm định viên (appraiser)**: lập và ký báo cáo định giá (on-chain đã có `APPRAISER_ROLE` trong ValuationOracle; chưa có menu riêng).
- **Quản lý vận hành (property_manager)**: P1 chỉ tạo vai trò + menu trống/giữ chỗ (hợp đồng thuê, sổ thu chi = P2).
- **Kiểm toán (auditor)**: **chỉ đọc**, xem nhật ký kiểm toán, đối chiếu chain–DB, xuất báo cáo; không có quyền ghi.

## Bối cảnh
- `User.role_label` (admin|issuer|compliance|investor). `require_role(...)` trong `backend/app/services/auth.py`.
- Admin cấp/thu hồi vai trò: `backend/app/api/admin.py` (`ManagedRole = Literal["issuer", "compliance"]`).
- Menu: `frontend/src/components/AppShell.tsx`.

## File được sửa
- `backend/app/services/auth.py`, `backend/app/api/admin.py` (cho phép cấp 3 vai trò mới)
- Các router chỉ-đọc để cho auditor xem (thêm auditor vào `require_role` của GET)
- `frontend/src/components/AppShell.tsx` (menu theo vai trò), trang chủ theo vai trò mới trong `frontend/src/components/roles/`
- `frontend/src/i18n/*`
- Test mới: `backend/tests/test_roles_p1_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- Máy trạng thái, nhật ký kiểm toán (chỉ đọc)
- Test có sẵn

## Các bước
1. Test đỏ: admin cấp được appraiser/property_manager/auditor; auditor gọi API ghi bất kỳ → 403; auditor đọc nhật ký/đối chiếu → 200.
2. Backend vai trò + phân quyền chỉ-đọc cho auditor.
3. Menu và trang chủ theo vai trò (thẩm định viên: danh sách hồ sơ cần định giá — dùng màn định giá có sẵn).

## Tiêu chí xong
- [ ] 3 vai trò mới cấp/thu hồi được từ trang Admin.
- [ ] Auditor không ghi được gì (có test cho các API ghi chính).
- [ ] Menu đúng theo vai trò, song ngữ.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-08-roles (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-08-roles.md fully first.

Task: add three application roles: appraiser (Thẩm định viên), property_manager (Quản lý vận hành) and auditor
(Kiểm toán, READ-ONLY). Admin must be able to grant/revoke them (backend/app/api/admin.py, ManagedRole). Auditors can
read the audit log, chain-DB sync and export reports, but every write endpoint must reject them with 403. Add role-based
menu entries in frontend/src/components/AppShell.tsx and simple role home pages; property_manager gets a placeholder
(leasing/ledger are P2).

Rules:
- Follow TDD: failing backend tests first (new file backend/tests/test_roles_p1_unit.py), then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/**.
- Do not modify, delete, skip or weaken existing tests.
- UI: "Sổ cái" design tokens (--ds-*), light sidebar. Every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0; make check. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
