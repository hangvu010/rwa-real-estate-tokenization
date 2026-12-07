# P1-09 — Faucet mUSDC chỉ trong lab

- **Nhánh:** `p1-09-faucet-lab`
- **Agent chính:** Codex · **Dự phòng:** Gemini
- **Lớp:** backend + pytest (+ ẩn nút frontend)

## Mục tiêu
Giữ mUSDC (MockUSDC). Faucet chỉ hoạt động trong lab (`LAB_MODE=true`). Ngoài lab, `POST /usdc/faucet` trả 404/403 và giao diện không hiện nút faucet. Đặc tả cũng muốn bỏ faucet khỏi menu nghiệp vụ.

## Bối cảnh
- `backend/app/api/usdc.py`: `POST /faucet`, giới hạn 1.000.000 mUSDC mỗi lần, cho issuer/investor. Chưa thấy kiểm tra `lab_mode`.
- Cấu hình: `backend/app/core/config.py` có `lab_mode`.

## File được sửa
- `backend/app/api/usdc.py`
- Endpoint cấu hình công khai nếu có (để frontend biết lab hay không)
- Frontend: nút faucet trong `frontend/src/components/AppShell.tsx`, `frontend/src/components/roles/InvestorHome.tsx`, gọi API trong `frontend/src/lib/api.ts`
- Test mới: `backend/tests/test_faucet_lab_unit.py`

## File KHÔNG được đụng
- `contracts/**`, migration, test có sẵn

## Các bước
1. Test đỏ: `LAB_MODE=false` → faucet bị từ chối; `LAB_MODE=true` → như cũ.
2. Thêm kiểm tra; ẩn nút ngoài lab.

## Tiêu chí xong
- [ ] Faucet chỉ chạy khi `LAB_MODE=true`.
- [ ] Nút faucet ẩn ngoài lab.
- [ ] Test có sẵn vẫn pass (chạy với `LAB_MODE=true`).

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-09-faucet-lab (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-09-faucet-lab-only.md fully first.

Task: make the mUSDC faucet (POST /usdc/faucet in backend/app/api/usdc.py) lab-only: when LAB_MODE is false it must
return 404 and the frontend must hide faucet buttons. Keep MockUSDC as the payment token.

Rules:
- Follow TDD: failing tests first (new file backend/tests/test_faucet_lab_unit.py), then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/**.
- Do not modify, delete, skip or weaken existing tests.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
