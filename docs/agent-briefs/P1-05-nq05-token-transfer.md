# P1-05 — NQ05 khi chuyển token (AssetToken)

- **Nhánh:** `p1-05-nq05-transfer`
- **Agent chính:** **Claude** · **Dự phòng:** Codex
- **Lớp:** hợp đồng (Foundry) + backend nhỏ

## Mục tiêu
Quyết định đã chốt: công tắc NQ05 "chỉ NĐT nước ngoài" theo từng đợt, mặc định tắt. **Khi bật, mọi mua sơ cấp và mọi chuyển token (sổ lệnh, escrow, P2P) đều phải kiểm tra claim cư trú** của người nhận.

## Bối cảnh (trên `develop`)
- `OfferingEscrow` đã kiểm tra khi đăng ký mua: `if (t.foreignOnly && !foreign) revert NotForeignResident(who);` và yêu cầu `foreignCapBps == 100%` khi tạo đợt NQ05.
- `AssetToken._update` (`contracts/src/AssetToken.sol` ~dòng 312) kiểm tra đóng băng, `isVerified`, khóa lockup, đếm nước ngoài (`_syncForeign`, `identityRegistry.isForeign`) nhưng **chưa có chế độ "chỉ nước ngoài"** → sau khi đợt kết thúc, NĐT trong nước vẫn nhận được token qua chuyển P2P / Marketplace.
- Cư trú là claim RESIDENCY (topic 3) trên ONCHAINID; 704 = Việt Nam; `isForeign` = cư trú khác 704.

## Hướng xử lý
- Thêm cờ `foreignOnly` trên `AssetToken`, chỉ Compliance đặt được (hoặc OfferingEscrow khi tạo đợt NQ05), mặc định `false`. Có sự kiện khi đổi.
- Trong `_update`: nếu `foreignOnly` và người nhận không phải nước ngoài (và không phải mint/burn) → revert. `forcedTransfer` của compliance vẫn đi qua được? → **Không**: cưỡng chế cũng không được đưa token cho người trong nước khi NQ05 bật, trừ khi có lý do; ghi rõ lựa chọn trong báo cáo.
- Backend: đọc/ghi cờ này qua API luật tuân thủ theo tài sản (`backend/app/api/rules.py`) và hiện trên giao diện nếu đã có màn luật tuân thủ (chỉ đọc là đủ).

## File được sửa
- `contracts/src/AssetToken.sol`
- `contracts/src/OfferingEscrow.sol` (chỉ nếu để escrow tự bật cờ khi tạo đợt NQ05)
- `contracts/test/AssetTokenNq05.t.sol` (mới)
- `backend/app/api/rules.py` (đọc/đặt cờ) + test mới `backend/tests/test_nq05_transfer_unit.py`
- ABI trong backend/frontend nếu có bản chép

## File KHÔNG được đụng
- Migration, máy trạng thái, wizard
- Test hợp đồng có sẵn (không sửa kỳ vọng cũ)

## Các bước
1. Viết test forge đỏ: bật `foreignOnly` → chuyển cho ví trong nước revert; cho ví nước ngoài thành công; tắt cờ → như cũ; chỉ compliance đặt được.
2. Thêm cờ + kiểm tra trong `_update`.
3. Bất biến: `foreignHeld` vẫn đúng.
4. Backend đọc/đặt cờ.
5. `forge test` + `make slither`.

## Tiêu chí xong
- [ ] NQ05 bật: mọi chuyển token tới ví trong nước bị chặn on-chain (P2P, Marketplace escrow).
- [ ] NQ05 tắt (mặc định): hành vi cũ không đổi, test cũ pass.
- [ ] Chỉ compliance đổi được cờ; có sự kiện.
- [ ] forge xanh, Slither 0 lỗi mới.

## Lệnh test phải pass
```bash
make check-contracts
make slither
make check-backend
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-05-nq05-transfer (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-05-nq05-token-transfer.md fully first.

Task: enforce the NQ05 "foreign investors only" mode on token transfers. OfferingEscrow already checks it at primary
subscription (foreignOnly -> NotForeignResident). AssetToken._update does not: after the offering, a domestic investor
can still receive tokens via P2P transfer or the Marketplace escrow.
Add a per-token `foreignOnly` flag on AssetToken (default false), settable only by compliance (or by OfferingEscrow when
a NQ05 offering is created). In _update, when foreignOnly is set and the receiver is not foreign
(identityRegistry.isForeign), revert with a clear custom error. Mint and burn must keep working. Emit an event on change.
Decide and document whether compliance forcedTransfer is also blocked (recommended: blocked).
Backend: expose read (and compliance set) of this flag in backend/app/api/rules.py.

Rules:
- Follow TDD: write failing Foundry tests first in contracts/test/AssetTokenNq05.t.sol, then implement.
- Only change files listed under "Files allowed to change".
- Do not modify, delete, skip or weaken existing tests; existing behaviour with foreignOnly=false must be unchanged.
- Run: make check-contracts; make slither; make check-backend. Report exact pass/fail counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, design choices, open issues.
```
