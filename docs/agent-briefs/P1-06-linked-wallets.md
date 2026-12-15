# P1-06 — Liên kết nhiều ví vào một ONCHAINID

- **Nhánh:** `p1-06-linked-wallets`
- **Agent chính:** **Claude** · **Dự phòng:** Codex
- **Lớp:** backend (+ migration), pytest; chỉ đọc hợp đồng

## Mục tiêu
Một nhà đầu tư có thể gắn nhiều ví vào **cùng một ONCHAINID**. Mọi kiểm tra tuân thủ và hạn mức theo bậc phải tính theo **danh tính**, không theo từng ví.

## Bối cảnh (trên `develop`)
- `ClaimIdentityRegistry.registerIdentity(wallet, identity, country)` (chỉ COMPLIANCE_ROLE) cho phép nhiều ví trỏ tới cùng một Identity (`_identity[wallet]`); ví đã đăng ký thì revert `AlreadyRegistered`.
- `OfferingEscrow` đã tính hạn mức theo danh tính (`identitySubscribed[id][ident]`).
- Bậc và cư trú đọc từ claim TIER / RESIDENCY trên Identity.
- Tài khoản đăng nhập (`User`) hiện gắn một địa chỉ ví.
- P1-04 đã làm wizard KYC 5 bước, bước 5 "liên kết ví" đang là chỗ giữ chỗ.

## Hướng xử lý
- Bảng mới `linked_wallets` (user_id, address, identity, trạng thái pending/approved/rejected, chữ ký chứng minh sở hữu ví, thời điểm). Migration số kế tiếp sau migration mới nhất.
- Luồng: NĐT thêm ví mới → ký thông điệp (EIP-191 hoặc EIP-712) bằng ví mới để chứng minh sở hữu → Compliance duyệt → backend (khóa compliance) gọi `registerIdentity(ví mới, identity hiện có, country)`.
- Gỡ liên kết: chỉ Compliance, ghi nhật ký kiểm toán.
- Hạn mức: kiểm tra backend khi mua/chuyển phải cộng theo danh tính.

## File được sửa
- `backend/app/models/db.py`, migration mới
- `backend/app/api/kyc.py` (hoặc router mới cho ví liên kết), `backend/app/services/onchainid.py` (thêm hàm đăng ký ví phụ)
- `frontend`: bước 5 của wizard KYC (P1-04) + mục "Ví liên kết" trong hồ sơ NĐT; hàng đợi Compliance duyệt ví
- `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới: `backend/tests/test_linked_wallets_unit.py`

## File KHÔNG được đụng
- `contracts/src/**`
- Máy trạng thái KYC
- Test có sẵn

## Các bước
1. Test đỏ: thêm ví cần chữ ký hợp lệ của ví đó; ví đã thuộc danh tính khác → từ chối; chỉ compliance duyệt.
2. Bảng + API yêu cầu/duyệt/gỡ liên kết, ghi nhật ký.
3. Frontend bước liên kết ví + duyệt.
4. Kiểm tra hạn mức theo danh tính cho ví phụ.

## Tiêu chí xong
- [ ] NĐT yêu cầu liên kết ví phụ kèm chữ ký; Compliance duyệt thì ví được đăng ký vào cùng Identity on-chain.
- [ ] Không liên kết được ví đã thuộc ONCHAINID khác.
- [ ] Hạn mức bậc tính gộp theo danh tính.
- [ ] Mọi thao tác ghi nhật ký kiểm toán.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-06-linked-wallets (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-06-linked-wallets.md fully first.

Task: allow one investor to link several wallets to the same ONCHAINID. ClaimIdentityRegistry.registerIdentity(wallet,
identity, country) (COMPLIANCE_ROLE) already lets several wallets point to one Identity. Build:
- a linked_wallets table (new migration numbered after the latest in backend/alembic/versions/),
- investor request to add a wallet, proven by a signature from the NEW wallet (EIP-191 or EIP-712),
- compliance approval that registers the new wallet on chain with the investor's existing Identity (compliance key),
- compliance unlink, all written to the hash-chained audit log,
- tier limits checked per identity across all linked wallets,
- UI: step 5 "Liên kết ví" of the KYC wizard and a "Ví liên kết" section in the investor profile, plus the compliance queue.

Rules:
- Follow TDD: failing backend tests first (new file backend/tests/test_linked_wallets_unit.py), then code.
- Security: never link a wallet without a valid signature from that wallet; reject wallets already bound to another identity.
- Only change files listed under "Files allowed to change". Do not touch contracts/src/**.
- Do not modify, delete, skip or weaken existing tests.
- UI: "Sổ cái" design tokens (--ds-*), light sidebar. Every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0; make check. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
