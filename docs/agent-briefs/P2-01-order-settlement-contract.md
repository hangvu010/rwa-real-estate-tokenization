# P2-01 — Hợp đồng `OrderSettlement` (thanh toán DvP cho sổ lệnh)

- **Nhánh:** `p2-01-order-settlement`
- **Agent chính:** Cursor · **Dự phòng:** Claude
- **Lớp:** hợp đồng (Foundry) + script deploy + Slither
- **Phụ thuộc:** toàn bộ P1 đã merge vào `develop`, nhất là **P1-05** (cờ `foreignOnly` trên `AssetToken`) và **P1-06** (nhiều ví một ONCHAINID). Nếu `develop` chưa có cờ `foreignOnly` trên `AssetToken` thì dừng và báo, không tự thêm.

## Mục tiêu
Đặc tả F5 (giao dịch thứ cấp), bước 4–5: kênh chính của thị trường thứ cấp là **sổ lệnh ngoài chuỗi**. NĐT ký lệnh bằng EIP-712, backend khớp, rồi hợp đồng **`OrderSettlement`** kiểm chữ ký và tuân thủ, sau đó đổi token ↔ mUSDC **trong cùng một giao dịch** (DvP = giao hàng đồng thời với thanh toán), trừ phí sàn và thuế TNCN 0,1%.

Gói này **chỉ làm hợp đồng**. Sổ lệnh, khớp lệnh và giao diện nằm ở P2-02, P2-03.

## Bối cảnh (trên `develop`)
- `contracts/src/Marketplace.sol`: kênh phụ, niêm yết giá cố định có escrow. Dòng 26: `pricePerToken` là đơn vị raw mUSDC (6 chữ số thập phân) cho **1 token nguyên** (1e18 raw). Giữ nguyên quy ước này.
- `contracts/src/AssetToken.sol`: `_update` đã kiểm tra đóng băng, `isVerified`, lockup, đếm nước ngoài; `valuationPerToken()` trả định giá mỗi token (raw mUSDC); cờ `foreignOnly` (P1-05).
- `contracts/src/IIdentityRegistry.sol`: `isVerified`, `isForeign`.
- EIP-712 mẫu: `contracts/src/DocumentRegistry.sol` (`import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol"`, domain `"TTCS-RWA-DocumentRegistry", "1"`). Dùng cùng kiểu.
- Phân quyền: `SeparatedAccessControl`. Solidity 0.8.24.
- Deploy: `contracts/script/Deploy.s.sol`; địa chỉ ghi vào `deployments/*.json` (file này sinh khi chạy lab, không commit).

## Thiết kế bắt buộc
1. **Struct lệnh** (ký EIP-712):
   `Order(address maker, address assetToken, uint8 side, uint256 amount, uint256 pricePerToken, uint64 expiry, uint256 nonce, uint256 salt)`
   - `side`: 0 = mua, 1 = bán. `amount`: số token (raw 1e18). `pricePerToken`: raw mUSDC cho 1 token nguyên.
   - `nonce`: nonce theo người ký, kiểu "tăng nonce để hủy hàng loạt". `salt`: phân biệt các lệnh cùng nội dung.
   - `orderHash = keccak256(abi.encode(ORDER_TYPEHASH, ...))`, domain `EIP712("TTCS-RWA-OrderSettlement", "1")`.
2. **`settle(Order buy, bytes buySig, Order sell, bytes sellSig, uint256 fillAmount)`** — chỉ gọi được bởi **operator** (khóa backend khớp lệnh). Kiểm tra theo thứ tự:
   - Hợp đồng không bị dừng; tài sản không bị tạm dừng giao dịch (`tradingPaused[asset]`).
   - Hai lệnh cùng `assetToken`, `buy.side == 0`, `sell.side == 1`, `buy.maker != sell.maker`.
   - Chữ ký hợp lệ của `maker` tương ứng (ECDSA của OZ, từ chối s ở nửa trên).
   - Chưa hết hạn; nonce của lệnh = nonce hiện tại của maker.
   - Lệnh chưa bị hủy riêng lẻ (`cancelled[orderHash]`).
   - `filled[orderHash] + fillAmount <= amount` cho cả hai lệnh (khớp một phần, chống phát lại).
   - Giá: `buy.pricePerToken >= sell.pricePerToken` (khớp được). Hợp đồng không biết lệnh nào đặt trước, nên dùng quy tắc cố định **giá khớp = giá lệnh bán**; backend (P2-02) chịu trách nhiệm chọn cặp lệnh đúng thứ tự giá–thời gian. Ghi lựa chọn này vào báo cáo.
   - Biên độ giá: giá khớp nằm trong ±`priceBandBps[asset]` so với định giá mỗi token. Định giá lấy từ `AssetToken.valuationPerToken()`; nếu = 0 thì dùng `ValuationOracle.latestValuation` nếu có, nếu vẫn 0 thì bỏ qua kiểm tra biên độ và phát sự kiện `PriceBandSkipped`. Biên độ mặc định **2000 bps (20%)**, admin đổi được theo tài sản (tối đa 10000).
   - Tuân thủ: cả hai maker (và người nhận, là chính maker) `isVerified`, không bị đóng băng; không vi phạm lockup (dựa vào kiểm tra sẵn có trong `AssetToken._update`); % sở hữu tối đa, `maxHolders`, foreign cap do `AssetToken._update` kiểm tra khi chuyển. Nếu `AssetToken.foreignOnly()` bật (NQ05) thì `AssetToken._update` chặn người nhận trong nước; không cần lặp lại nhưng phải có test.
   - Số dư và allowance: người mua phải `approve` mUSDC cho `OrderSettlement`; người bán phải `approve` token cho `OrderSettlement`. Thiếu thì revert (backend giữ lệnh trên sổ).
3. **Dòng tiền** (một giao dịch, dùng `SafeERC20`):
   - `cost = fillAmount * price / 1e18` (làm tròn xuống).
   - Phí sàn = `cost * feeBps / 10000`, mặc định **50 bps (0,5%)**, tối đa **500 bps (5%)**, thu từ **người bán**.
   - Thuế TNCN = `cost * taxBps / 10000`, mặc định **10 bps (0,1%)**, thu từ **người bán** (người chuyển nhượng), về `taxWallet`.
   - Người bán nhận `cost - phí - thuế`; người mua nhận `fillAmount` token.
   - Hoán đổi token ↔ mUSDC cùng giao dịch: không có trạng thái trung gian giữ tiền.
4. **Hủy và nonce:** `cancelOrder(Order o)` (chỉ maker của lệnh, on-chain) đánh dấu `cancelled[orderHash]`; `incrementNonce()` tăng nonce của `msg.sender` làm mọi lệnh cũ của người đó vô hiệu. Sự kiện `OrderCancelled`, `NonceIncremented`.
5. **Dừng giao dịch (Compliance):** `pause()`/`unpause()` toàn hợp đồng và `setTradingPaused(asset, bool)` theo tài sản, chỉ Compliance. Sự kiện tương ứng.
6. **Admin:** đặt `operator`, `feeBps`, `feeRecipient`, `taxBps`, `taxWallet`, `priceBandBps`.
7. **Sự kiện:** `OrderSettled(bytes32 indexed buyHash, bytes32 indexed sellHash, address indexed assetToken, address buyer, address seller, uint256 fillAmount, uint256 price, uint256 cost, uint256 fee, uint256 tax)` — backend P2-02 đọc sự kiện này để cập nhật sổ lệnh.
8. Hợp đồng **không giữ tiền** sau mỗi lần settle (kiểm tra bất biến số dư = 0).

## File được sửa
- `contracts/src/OrderSettlement.sol` (mới)
- `contracts/test/OrderSettlement.t.sol` (mới); fuzz/invariant nếu viết được (`contracts/test/OrderSettlementInvariant.t.sol`)
- `contracts/script/Deploy.s.sol` hoặc script mới `contracts/script/DeployOrderSettlement.s.sol`
- `backend/app/services/chain.py` và ABI backend/frontend: chỉ thêm địa chỉ/ABI của `OrderSettlement`, không đổi logic

## File KHÔNG được đụng
- `contracts/src/AssetToken.sol`, `Marketplace.sol`, `OfferingEscrow.sol` (Marketplace sửa ở P2-04)
- Migration, backend API nghiệp vụ, frontend
- Test hợp đồng có sẵn

## Các bước
1. Test forge đỏ: settle thành công một phần rồi hết; phát lại cùng số lượng vượt `amount` → revert; hết hạn → revert; nonce cũ → revert; hủy riêng → revert; hai chữ ký sai → revert; giá mua < giá bán → revert; ngoài biên độ → revert; NQ05 bật + người nhận trong nước → revert; thiếu allowance → revert; dừng giao dịch → revert; chỉ operator gọi settle.
2. Viết `OrderSettlement`.
3. Kiểm tra phí/thuế làm tròn và bất biến "hợp đồng không giữ tiền".
4. Script deploy + ghi địa chỉ.
5. `make check-contracts` + `make slither`.

## Tiêu chí xong
- [ ] Có `contracts/src/OrderSettlement.sol` với `settle`, `cancelOrder`, `incrementNonce`, dừng toàn bộ và dừng theo tài sản.
- [ ] Lệnh ký EIP-712 đúng struct `Order(... nonce, salt)`; domain `TTCS-RWA-OrderSettlement`.
- [ ] Khớp một phần được ghi theo `orderHash`; không settle vượt `amount`; không phát lại.
- [ ] Token ↔ mUSDC đổi trong cùng giao dịch; hợp đồng không giữ tiền sau settle (có test/invariant).
- [ ] Phí sàn mặc định 0,5% (tối đa 5%), thuế TNCN mặc định 0,1%, cả hai thu từ người bán, có sự kiện `OrderSettled` ghi `fee` và `tax`.
- [ ] Biên độ giá mặc định ±20% so với định giá mỗi token; admin đổi được theo tài sản.
- [ ] NQ05 bật trên token: settle cho người nhận trong nước bị chặn (test).
- [ ] Chỉ operator gọi `settle`; chỉ Compliance dừng/mở giao dịch; chỉ admin đổi phí/thuế/biên độ.
- [ ] Có script deploy; `forge test` xanh; Slither 0 lỗi mới; test cũ không đổi.

## Lệnh test phải pass
```bash
make check-contracts
make slither
make check-backend      # nếu thêm ABI/địa chỉ backend
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-01-order-settlement (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-01-order-settlement-contract.md fully first.

Precondition: all P1 packages are merged into develop, including the AssetToken `foreignOnly` flag (P1-05).
If contracts/src/AssetToken.sol has no `foreignOnly`, stop and report instead of adding it.

Task: write a new contract contracts/src/OrderSettlement.sol for the secondary-market order book (spec flow F5, steps 4-5).
Investors sign EIP-712 orders off-chain; the backend matches them; an operator key calls settle to swap asset tokens
and mUSDC atomically (DvP) after checking signatures and compliance.
- Order struct: Order(address maker, address assetToken, uint8 side, uint256 amount, uint256 pricePerToken,
  uint64 expiry, uint256 nonce, uint256 salt); side 0 = buy, 1 = sell; domain EIP712("TTCS-RWA-OrderSettlement", "1").
- settle(buy, buySig, sell, sellSig, fillAmount), operator only: not paused (global or per asset), same asset,
  correct sides, valid maker signatures, not expired, nonce current, not cancelled, partial fills tracked per orderHash,
  buy price >= sell price, execution price = sell price, price within +-priceBandBps of AssetToken.valuationPerToken()
  (default 2000 bps), both makers verified and not frozen, buyer approved mUSDC and seller approved tokens to this contract.
- Money flow from the seller: platform fee default 50 bps (max 500) to feeRecipient, TNCN tax default 10 bps to taxWallet.
- cancelOrder(order) by the maker; incrementNonce() invalidates all of the caller's old orders.
- Compliance: pause/unpause, setTradingPaused(asset, bool). Admin: operator, fees, tax wallet, price band.
- Event OrderSettled(buyHash, sellHash, assetToken, buyer, seller, fillAmount, price, cost, fee, tax).
- The contract must hold no tokens or mUSDC after each settle.
- Add a deploy script and register the address/ABI where the other contracts are registered.

Rules:
- Follow TDD: failing Foundry tests first in contracts/test/OrderSettlement.t.sol (list in the package), then implement.
- Do not modify AssetToken.sol, Marketplace.sol, OfferingEscrow.sol, migrations, backend business logic or frontend.
- Do not modify, delete, skip or weaken existing tests.
- Run: make check-contracts; make slither. Report exact pass/fail counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, design choices, open issues.
```
