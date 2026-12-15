# P1-01 — Chặn API tạo tài sản kiểu cũ (chỉ admin/lab)

- **Nhánh:** `p1-01-legacy-gate` (tách từ `develop`)
- **Agent chính:** Codex · **Dự phòng:** Gemini
- **Lớp:** backend + pytest

## Mục tiêu
Từ P0, tài sản mới chỉ được tạo qua hồ sơ (`/workflow/dossiers` → duyệt → `/workflow/dossiers/{id}/tokenize`). Ba API cũ vẫn cho issuer tạo/token hóa thẳng, bỏ qua hồ sơ và duyệt:
`POST /assets`, `POST /assets/drafts`, `POST /assets/{id}/tokenize` (trong `backend/app/api/assets.py`). Gói này chặn đường tắt đó.

## Bối cảnh
- Giao diện đã bỏ form tạo nhanh (P0, PR #34). Chỉ còn API.
- Nhiều test unit đang dùng API cũ để tạo tài sản (`test_forced_transfer.py`, `test_teammate_port_unit.py`…).

## Cách làm (đã chọn)
Giữ endpoint nhưng chỉ cho **admin** hoặc khi **`LAB_MODE=true`** (lab/test). Ngoài lab, issuer gọi thì nhận **403** với mã lỗi rõ ràng, ví dụ `{"code": "use_dossier_flow", "message": "Tạo tài sản qua hồ sơ phát hành (/workflow/dossiers)"}`. Không xoá endpoint để dữ liệu lab cũ và test live vẫn chạy được.

## File được sửa
- `backend/app/api/assets.py` (chỉ 3 handler trên)
- `backend/tests/test_legacy_asset_gate_unit.py` (mới)

## File KHÔNG được đụng
- `contracts/**`, `frontend/**`
- `/workflow/**` (`backend/app/api/workflow.py`, `backend/app/services/workflow.py`)
- Test có sẵn: không sửa, không xoá, không skip (chúng chạy với `LAB_MODE=true` nên vẫn qua)
- Migration (không cần)

## Các bước
1. Viết test mới (đỏ): với `LAB_MODE=false`, issuer gọi 3 API → 403 + `use_dossier_flow`; admin gọi → không bị 403 vì lý do này. Với `LAB_MODE=true`, issuer vẫn dùng được như cũ.
2. Thêm kiểm tra vào 3 handler (dùng `get_settings().lab_mode` và vai trò người gọi).
3. Chạy test, sửa code đến khi xanh.

## Tiêu chí xong
- [ ] 3 API trả 403 `use_dossier_flow` cho issuer khi không ở lab; admin và lab vẫn dùng được.
- [ ] Có test unit mới cho cả hai chế độ.
- [ ] Không đổi hành vi nào khác; không sửa test có sẵn.

## Lệnh test phải pass
```bash
make check-backend
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-01-legacy-gate (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-01-legacy-asset-gate.md fully before changing anything.

Task: gate the legacy asset-creation endpoints POST /assets, POST /assets/drafts and POST /assets/{id}/tokenize
(backend/app/api/assets.py) so that, outside LAB_MODE, only the admin role may call them. Issuers must get HTTP 403
with code "use_dossier_flow". In LAB_MODE=true keep the current behaviour so lab fixtures and existing tests work.

Rules:
- Follow TDD: write failing tests first in a new file backend/tests/test_legacy_asset_gate_unit.py, then implement.
- Only change files listed under "Files allowed to change". Do not touch contracts/ or frontend/.
- Do not modify, delete, skip or weaken existing tests.
- Keep changes minimal; no refactors.
- Run: make check-backend  and  make check . Report exact pass/fail counts.
- Commit on this branch with a clear message. Do NOT push to develop or main, never force-push.
Finish with: summary of changes, files changed, test output, anything left open.
```
