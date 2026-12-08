# P2-07 — Mẫu đề xuất biểu quyết nghiệp vụ: ủng hộ, thảo luận, ngưỡng theo loại

- **Nhánh:** `p2-07-governance-templates`
- **Agent chính:** Gemini · **Dự phòng:** Cursor
- **Lớp:** hợp đồng (ngưỡng theo loại) + backend (migration mới) + frontend (wizard đề xuất)
- **Phụ thuộc:** toàn bộ P1, nhất là **P1-02** (biểu quyết cho tài sản chào bán). Không phụ thuộc P2-01..P2-06.

## Mục tiêu
Đặc tả F7: các quyết định lớn về tài sản do người nắm token quyết, theo **mẫu đề xuất có sẵn**.
Trạng thái đề xuất: **Nháp → Chờ ủng hộ → Thảo luận (48h) → Đang bỏ phiếu → Thông qua / Bác bỏ → Chờ timelock → Đã thực thi**.
1. Chọn mẫu: **Bán tài sản**, **Cải tạo lớn** (ngân sách, báo giá), **Đổi đơn vị quản lý**, **Đổi giá thuê**, **Chấp nhận buyback**, **Phát hành thêm**.
2. **Ủng hộ (second)**: cần ít nhất 1 người nắm token khác ủng hộ trong **7 ngày**, không thì hết hạn.
3. **Thảo luận** 48 giờ, bình luận công khai, Issuer phản hồi.
4. Bỏ phiếu on-chain bằng `AssetGovernor`; **ngưỡng theo loại**: bán tài sản **≥ 66,7%**, cải tạo **> 50%**, các loại khác > 50%.
5. Thực thi qua Timelock: `PropertyRecord.setStatus/setManager/recordDecision`. **Đề xuất tương tự chờ 90 ngày mới được nộp lại.**
Cạnh: Issuer giữ nhiều token → **giới hạn quyền biểu quyết của Issuer** ở đề xuất có xung đột lợi ích (ví dụ buyback của chính Issuer). Không đủ quorum → bác bỏ, ghi vào lịch sử tài sản.

## Bối cảnh
- `contracts/src/AssetGovernor.sol`: `propose`, `_getVotes` (ví không đủ điều kiện có 0 phiếu), `_castVote`, `quorum`. OZ `GovernorCountingSimple._voteSucceeded` = `forVotes > againstVotes`.
- Backend: `backend/app/api/governance.py` (`POST /proposals`, vote, queue, execute, sync); `backend/app/services/governance.py` dựng calldata cho 4 loại action kỹ thuật: `treasury_payout`, `set_status`, `set_manager`, `record_decision`.
- Bảng: `GovernanceProposal` (có `actions_json`, `state`, `for_votes`...), `GovernanceVote`, `GovernanceAsset` (`record_address`).
- `PropertyRecord.Status`: Active, ForSale, UnderRenovation, Sold.
- P2-05 có `incidents` với nút "Chuyển thành đề xuất biểu quyết" (giữ chỗ) → nối vào wizard này với mẫu "Cải tạo lớn".

## Thiết kế bắt buộc
**Hợp đồng (ngưỡng theo loại, on-chain):**
- Thêm hàm `proposeTyped(uint8 template, address[] targets, uint256[] values, bytes[] calldatas, string description)`; `propose` cũ giữ nguyên, coi như template "khác".
- Lưu `proposalTemplate[proposalId]`. Override `_voteSucceeded`: với `SELL_ASSET` cần `forVotes * 3 >= (forVotes + againstVotes) * 2` (tức ≥ 66,7% số phiếu thuận + chống; làm tròn để 66,6% không qua); các loại khác giữ `forVotes > againstVotes`.
- **Phát hành thêm**: nếu `AssetToken` chưa có hàm tăng maxSupply cho timelock thì mẫu này chỉ ghi quyết định bằng `recordDecision` (hash biên bản), ghi rõ trong báo cáo.
- Test forge cho ngưỡng.

**Backend** (migration số kế tiếp):
- Cột mới trên `governance_proposals`: `template`, `stage` (`draft/awaiting_second/discussion/voting/passed/rejected/queued/executed/expired`), `seconded_by`, `seconded_at`, `second_deadline`, `discussion_ends_at`, `payload_json` (trường riêng của mẫu: ngân sách, báo giá, đơn vị quản lý mới, giá thuê mới, giá buyback...), `similarity_key`.
- Bảng `proposal_comments`: proposal_row_id, author_id, body, created_at (Issuer trả lời được).
- Bảng `proposal_seconds` nếu cho nhiều người ủng hộ (tối thiểu lưu người ủng hộ đầu tiên).
- API:
  - `POST /governance/motions` (tạo nháp theo mẫu, chỉ người nắm token của tài sản hoặc Issuer)
  - `POST /governance/motions/{id}/submit` (→ awaiting_second)
  - `POST /governance/motions/{id}/second` (người nắm token khác người đề xuất; → discussion, đặt `discussion_ends_at = now + 48h`)
  - `GET/POST /governance/motions/{id}/comments`
  - `POST /governance/motions/{id}/open-voting` (sau 48h; gọi `proposeTyped` on-chain qua luồng ký ví hiện có)
  - Hết 7 ngày không ai ủng hộ → `expired` (tính khi đọc + khi sync).
  - Chặn đề xuất tương tự (cùng tài sản + cùng template + cùng đối tượng chính) trong **90 ngày** sau khi bị bác bỏ/hết hạn → 409 `similar_proposal_cooldown`.
- Xung đột lợi ích: với template `ACCEPT_BUYBACK` do Issuer đề nghị, phiếu của ví Issuer (ví có `ISSUER_ROLE` trên token) **không được tính**. Ưu tiên làm on-chain trong `_castVote`/`_getVotes` nếu xác định được ví Issuer; nếu không, backend hiển thị và tính lại kết quả, ghi rõ giới hạn.
- Mọi đổi `stage` qua `workflow.append_audit`.

**Frontend:**
- **Wizard đề xuất** trong `frontend/src/app/dashboard/governance/`: bước 1 chọn mẫu (thẻ mẫu có mô tả ngắn), bước 2 điền trường theo mẫu, bước 3 xem lại + ký.
- Trang chi tiết đề xuất: thanh giai đoạn (Nháp → Chờ ủng hộ → Thảo luận → Bỏ phiếu → Kết quả → Timelock → Thực thi), đếm ngược 7 ngày ủng hộ / 48 giờ thảo luận, nút "Ủng hộ", khung bình luận, kết quả bỏ phiếu kèm **ngưỡng áp dụng** (ví dụ "Cần ≥ 66,7%").
- "Sổ cái", VI + EN.

## File được sửa
- `contracts/src/AssetGovernor.sol`, `contracts/test/GovernorTypedThreshold.t.sol` (mới)
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_governance_motions.py`
- `backend/app/api/governance.py`, `backend/app/services/governance.py`
- `frontend/src/app/dashboard/governance/**`, `frontend/src/components/governance/**`, `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới `backend/tests/test_governance_motions_unit.py`

## File KHÔNG được đụng
- `propose` cũ và test hợp đồng có sẵn
- OrderSettlement, Marketplace, sổ vận hành (chỉ liên kết từ sự cố P2-05)

## Tiêu chí xong
- [ ] Có 6 mẫu đề xuất; wizard đề xuất 3 bước.
- [ ] Giai đoạn: Nháp → Chờ ủng hộ (7 ngày) → Thảo luận (48h) → Bỏ phiếu → Thông qua/Bác bỏ → Timelock → Thực thi; hết hạn nếu không ai ủng hộ.
- [ ] Người ủng hộ phải là người nắm token khác người đề xuất.
- [ ] Có bình luận công khai, Issuer phản hồi được.
- [ ] On-chain: `proposeTyped`; bán tài sản cần ≥ 66,7%; các loại khác > 50%; `propose` cũ không đổi.
- [ ] Đề xuất tương tự bị chặn 90 ngày (409).
- [ ] Phiếu Issuer không tính ở đề xuất buyback có xung đột lợi ích (hoặc ghi rõ giới hạn).
- [ ] `forge test`, `make check-backend` xanh; `tsc`/`eslint` 0 lỗi; test cũ không đổi.

## Lệnh test phải pass
```bash
make check-contracts
make slither
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-07-governance-templates (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-07-governance-business-templates.md fully first.

Task (spec flow F7): business proposal templates for token-holder governance.
- Templates: sell asset, major renovation (budget, quotes), change property manager, change rent, accept buyback, new issuance.
- Stages: draft -> awaiting second (needs >= 1 other token holder within 7 days, else expired) -> discussion (48h, public
  comments, issuer replies) -> voting -> passed/rejected -> timelock -> executed.
- On-chain: add AssetGovernor.proposeTyped(uint8 template, ...) storing the template; override _voteSucceeded so SELL_ASSET
  needs forVotes * 3 >= (forVotes + againstVotes) * 2 (>= 66.7%), others keep forVotes > againstVotes. Keep propose unchanged.
- Backend: new columns on governance_proposals (template, stage, seconded_by, deadlines, payload_json, similarity_key),
  proposal_comments; new motion endpoints; block similar proposals for 90 days after rejection/expiry (409).
  Conflict of interest: issuer votes do not count on issuer-proposed buyback (prefer on-chain; otherwise document).
  New issuance: if AssetToken cannot raise maxSupply via timelock, record the decision with PropertyRecord.recordDecision.
  Every stage change goes to the hash-chained audit log.
- Frontend: 3-step proposal wizard, proposal detail with stage bar, countdowns, second button, comments, result with the
  applicable threshold. Link the P2-05 incident "turn into proposal" placeholder to the renovation template.

Rules:
- Follow TDD: failing tests first (contracts/test/GovernorTypedThreshold.t.sol, backend/tests/test_governance_motions_unit.py).
- UI: "Sổ cái" tokens, light sidebar, APP_NAME; every new string in VI and EN. Do not weaken existing tests.
- Run: make check-contracts; make slither; make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, design choices, open issues.
```
