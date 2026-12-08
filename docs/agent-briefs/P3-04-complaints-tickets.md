# P3-04 — Khiếu nại: phiếu, SLA, hàng đợi Compliance

- **Nhánh:** `p3-04-complaints`
- **Agent chính:** Codex · **Dự phòng:** Gemini
- **Lớp:** backend (migration mới) + frontend + pytest
- **Phụ thuộc:** toàn bộ P1 (vai trò, nhất là **P1-08**). Không phụ thuộc gói P2/P3 khác; xếp sau P3-03 để tránh trùng số migration.

## Mục tiêu
Đặc tả F9 bước 3 và màn "Khiếu nại":
- NĐT gửi **phiếu khiếu nại** có loại, nội dung, chứng cứ (tệp), theo dõi trạng thái và **SLA phản hồi**, xem lịch sử trao đổi.
- Compliance: **hàng đợi** khiếu nại, SLA, lịch sử.
- Trạng thái: **Mới → Đang xử lý → Chờ bên kia → Đã giải quyết / Chuyển cơ quan có thẩm quyền**.

## Bối cảnh
- Máy trạng thái có sẵn trong `backend/app/services/workflow.py` (`Machine`, `Rule`, `transition`, `append_audit`) → thêm máy `TICKET` dùng cùng cơ chế để mọi chuyển trạng thái có nhật ký băm.
- Thông báo: bảng `notifications`, `backend/app/services/notify.py`.
- Tệp: `backend/app/services/documents.py` (sha256).
- Hàng đợi duyệt có sẵn cho Compliance: `frontend/src/app/dashboard/review/` (tham khảo bố cục).

## Thiết kế bắt buộc
**Bảng mới** (migration số kế tiếp): 
- `tickets`: id, public_code (ví dụ `KN-2026-0001`), user_id, asset_id (nullable), category (`transaction`, `dividend`, `kyc`, `disclosure`, `governance`, `other`), subject, body, state (`new/in_progress/waiting_other/resolved/escalated`), priority, sla_due_at, first_response_at, assignee_id, created_at, updated_at.
- `ticket_messages`: ticket_id, author_id, body, attachment_sha256, attachment_uri, internal (bool: ghi chú nội bộ Compliance), created_at.

**SLA:** phản hồi lần đầu trong **48 giờ** (cấu hình `TICKET_SLA_HOURS`, mặc định 48); `overdue = now > sla_due_at && first_response_at is null`. Hiện "Quá hạn" trong hàng đợi.

**Máy trạng thái `TICKET`:** new → in_progress (compliance), in_progress → waiting_other (compliance), waiting_other → in_progress (người gửi trả lời hoặc compliance), in_progress → resolved (compliance, bắt buộc lý do), in_progress → escalated (compliance, bắt buộc lý do), resolved → in_progress (người gửi mở lại trong 7 ngày).

**API** (router mới `backend/app/api/tickets.py`, prefix `/tickets`):
- NĐT: `POST /tickets`, `GET /tickets/mine`, `GET /tickets/{id}` (chỉ của mình), `POST /tickets/{id}/messages`, `POST /tickets/{id}/reopen`.
- Compliance: `GET /tickets/queue?state=&overdue=`, `POST /tickets/{id}/assign`, `POST /tickets/{id}/transition` {to, reason}, tin nhắn nội bộ.
- Auditor: đọc tất cả, không ghi.
- NĐT không thấy tin nhắn `internal`.

**Frontend:**
- NĐT: "Khiếu nại": danh sách phiếu (mã, loại, trạng thái, SLA), form gửi (loại, tài sản, nội dung, tệp), trang chi tiết dạng luồng trao đổi.
- Compliance: "Khiếu nại" trong menu: hàng đợi có lọc trạng thái/quá hạn, gán người xử lý, chuyển trạng thái có lý do, ghi chú nội bộ.
- "Sổ cái", VI + EN.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_tickets.py`
- `backend/app/services/workflow.py` (chỉ **thêm** máy `TICKET`, không đổi máy cũ)
- `backend/app/api/tickets.py` (mới), `backend/app/main.py`
- `frontend/src/app/dashboard/tickets/**` (mới), `frontend/src/components/AppShell.tsx`, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_tickets_unit.py`

## File KHÔNG được đụng
- `contracts/**`; các máy trạng thái có sẵn; test có sẵn

## Tiêu chí xong
- [ ] Migration mới tạo `tickets`, `ticket_messages`; lên/xuống được.
- [ ] Máy `TICKET` đúng các trạng thái của đặc tả; resolved/escalated bắt buộc lý do; mọi chuyển có nhật ký băm.
- [ ] SLA 48h mặc định (cấu hình được); hàng đợi lọc được "Quá hạn".
- [ ] NĐT chỉ thấy phiếu của mình và không thấy ghi chú nội bộ; auditor chỉ đọc.
- [ ] Màn NĐT và hàng đợi Compliance; VI + EN; "Sổ cái".
- [ ] `make check-backend` 0 failed; `tsc`/`eslint` 0 lỗi.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-04-complaints (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-04-complaints-tickets.md fully first.

Task (spec flow F9, step 3): complaint tickets with SLA.
- New tables tickets and ticket_messages (new migration after the latest, reversible).
- Add a TICKET state machine in backend/app/services/workflow.py using the existing Machine/Rule/transition so every
  change is in the hash-chained audit log: new -> in_progress -> waiting_other <-> in_progress -> resolved | escalated
  (reason required); resolved -> in_progress when the investor reopens within 7 days. Do not change existing machines.
- SLA: first response within TICKET_SLA_HOURS (default 48); overdue filter in the compliance queue.
- New router backend/app/api/tickets.py: investor create/list/detail/message/reopen (own tickets only, never internal
  notes); compliance queue/assign/transition/internal notes; auditor read-only.
- UI: investor "Khiếu nại" list/form/thread; compliance queue.

Rules:
- Follow TDD: failing tests first in backend/tests/test_tickets_unit.py.
- Do not touch contracts/** or existing tests.
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
