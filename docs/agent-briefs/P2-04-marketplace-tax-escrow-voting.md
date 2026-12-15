# P2-04 — Kênh phụ Marketplace: thuế 0,1% + token trong escrow vẫn được biểu quyết; tắt chuyển P2P

- **Nhánh:** `p2-04-marketplace-tax-voting`
- **Agent chính:** Cursor · **Dự phòng:** Claude
- **Lớp:** hợp đồng (Foundry) + backend nhỏ + Slither
- **Phụ thuộc:** **P2-01** (dùng cùng quy ước thuế/ví thuế). Không phụ thuộc P2-02, P2-03 nên có thể làm song song với hai gói đó **trên nhánh riêng**, nhưng vẫn merge tuần tự vào `develop`.

## Mục tiêu
Đặc tả F5 bước 6 và bảng "Thuế":
- Giữ `Marketplace` (niêm yết giá cố định có escrow) làm **kênh phụ**.
- **Khấu trừ thuế TNCN 0,1%** trên mỗi giao dịch thứ cấp, cả sổ lệnh (P2-01) và escrow.
- **Token đang nằm trong escrow vẫn nhận cổ tức và vẫn bỏ phiếu được** (sửa giới hạn hiện tại).
- Cạnh F5: **chuyển token P2P ngoài sàn tắt mặc định**; nếu bật thì vẫn qua kiểm tra tuân thủ ONCHAINID.

## Bối cảnh
- `contracts/src/Marketplace.sol`: `list`, `buy`, `cancel`; phí sàn `feeBps` (mặc định 50 = 0,5%, tối đa `MAX_FEE_BPS = 500`), chốt vào lệnh lúc niêm yết; `cost = ceil(amount × price / 1e18)`, `fee = floor(cost × feeBps / 10000)`; người bán nhận `cost - fee`. Xem `docs/marketplace-escrow.md`.
- Cổ tức: backend đã cộng token escrow cho người bán: `backend/app/services/holders.py` (`with_escrow_owners`), dùng trong `backend/app/services/dividends_merkle.py` và `backend/app/api/dividends.py`. → **Cổ tức đã đúng, chỉ cần test xác nhận.**
- Biểu quyết: `contracts/src/AssetGovernor.sol` lấy phiếu on-chain từ checkpoint của `AssetToken` (`_getVotes` → `super._getVotes`). Token escrow nằm ở địa chỉ Marketplace nên **người bán mất phiếu** → cần sửa.
- Chuyển P2P: `POST /assets/{asset_id}/transfer` (`backend/app/api/assets.py` ~dòng 790), trang `frontend/src/app/dashboard/transfer/page.tsx`, menu "Chuyển token" trong `frontend/src/components/AppShell.tsx`.

## Thiết kế bắt buộc
1. **Thuế trên Marketplace:** thêm `taxBps` (mặc định **10 = 0,1%**) và `taxWallet`; chốt `taxBps` vào lệnh lúc niêm yết như phí. Trong `buy`: người bán nhận `cost - fee - tax`, `taxWallet` nhận `tax`. Sự kiện `TaxWithheld(listingId, seller, amount)` (hoặc thêm trường `tax` vào sự kiện `Purchased` nếu đã có, không đổi thứ tự tham số cũ). Admin đặt `taxBps` (tối đa 100 bps).
2. **Phiếu cho token escrow:** Marketplace ghi checkpoint số token escrow theo **người bán** (dùng `Checkpoints` của OZ, khóa theo mốc thời gian giống `AssetToken.clock()`). `AssetGovernor._getVotes(account)` = phiếu từ token + token escrow của account tại snapshot. Quorum (`votableSupply`) không đổi (tổng cung không đổi). Marketplace phải cho governor đọc: thêm view `escrowedVotesOf(asset, seller, timepoint)`.
   - Lưu ý: mỗi tài sản có governor riêng (`AssetGovernanceFactory`). Governor cần biết địa chỉ Marketplace → đặt qua setter chỉ admin trên governor hoặc factory; tài sản cũ không có thì hành vi như cũ.
3. **Chuyển P2P:** thêm cấu hình `P2P_TRANSFER_ENABLED` (mặc định `false`) trong `backend/app/core/config.py`. Khi tắt: `POST /assets/{id}/transfer` trả 403 `p2p_disabled`; menu "Chuyển token" ẩn (frontend đọc cờ qua API cấu hình công khai có sẵn, hoặc thêm `GET /system/features`). Khi bật: như cũ (vẫn qua `_update` của AssetToken).

## File được sửa
- `contracts/src/Marketplace.sol`, `contracts/src/AssetGovernor.sol` (và `AssetGovernanceFactory.sol`/`GovernanceDeployers.sol` nếu cần truyền địa chỉ Marketplace)
- `contracts/test/MarketplaceTax.t.sol`, `contracts/test/GovernorEscrowVotes.t.sol` (mới)
- Script deploy
- `backend/app/core/config.py`, `backend/app/api/assets.py` (cờ P2P), `backend/app/api/market.py` (đọc thuế), API cấu hình công khai
- `frontend/src/components/AppShell.tsx` (ẩn menu Chuyển token khi tắt)
- Test backend mới `backend/tests/test_p2p_flag_unit.py`, test xác nhận cổ tức escrow

## File KHÔNG được đụng
- `contracts/src/OrderSettlement.sol`, `AssetToken.sol` (trừ khi bắt buộc; nếu cần thì ghi rõ lý do)
- Migration
- Test có sẵn

## Tiêu chí xong
- [ ] `Marketplace.buy` khấu trừ thuế 0,1% (mặc định) từ tiền người bán về `taxWallet`; thuế chốt lúc niêm yết; có sự kiện.
- [ ] Người bán có token trong escrow vẫn có phiếu bằng số token đó tại snapshot (test forge: niêm yết → tạo đề xuất → bỏ phiếu).
- [ ] Cổ tức: token escrow vẫn tính cho người bán (test xác nhận, không đổi hành vi).
- [ ] Chuyển P2P tắt mặc định: API trả 403 `p2p_disabled`, menu ẩn; bật thì như cũ.
- [ ] `forge test` xanh, Slither 0 lỗi mới, `make check-backend` 0 failed, test cũ không đổi.

## Lệnh test phải pass
```bash
make check-contracts
make slither
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-04-marketplace-tax-voting (created from develop).
Read docs/agent-briefs/README.md, docs/agent-briefs/P2-04-marketplace-tax-escrow-voting.md and docs/marketplace-escrow.md fully first.

Task (spec flow F5 step 6 and the "Thuế" row):
1. Marketplace (escrow fixed-price channel): withhold TNCN tax, default 10 bps (0.1%), from the seller's proceeds to a
   taxWallet; lock taxBps per listing at listing time like feeBps; emit an event carrying the tax. Admin sets taxBps (max 100).
2. Voting: tokens escrowed in the Marketplace must still count for the seller in AssetGovernor. Keep per-seller escrow
   checkpoints in Marketplace (OpenZeppelin Checkpoints, same clock as AssetToken) and add them in AssetGovernor._getVotes.
   Governors without a Marketplace configured behave as before. Do not change quorum.
3. Dividends already credit escrowed tokens to sellers (backend/app/services/holders.py with_escrow_owners): add a test
   confirming it, do not change it.
4. P2P transfers off-market are disabled by default: add P2P_TRANSFER_ENABLED=false; POST /assets/{id}/transfer returns
   403 p2p_disabled when off; hide the "Chuyển token" sidebar item when off.

Rules:
- Follow TDD: failing tests first (contracts/test/MarketplaceTax.t.sol, contracts/test/GovernorEscrowVotes.t.sol,
  backend/tests/test_p2p_flag_unit.py).
- Do not modify OrderSettlement.sol or existing tests.
- Run: make check-contracts; make slither; make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, design choices, open issues.
```
