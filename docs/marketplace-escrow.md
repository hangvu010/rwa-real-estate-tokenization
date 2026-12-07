# Sàn thứ cấp có ký quỹ (escrow) và phí sàn

Hợp đồng: `contracts/src/Marketplace.sol` · ABI: `contracts/abi/Marketplace.json` · test: `contracts/test/Marketplace.t.sol`, `contracts/test/MarketplaceInvariant.t.sol`, `contracts/test/ComplianceRules.t.sol`.

## Luồng

| Bước | Hàm | Token | mUSDC |
|---|---|---|---|
| Niêm yết | `list(asset, amount, price)` (cần `approve(marketplace, amount)`) | người bán → Marketplace | — |
| Khớp lệnh (một phần hoặc toàn bộ) | `buy(id, amount)` (cần `approve` mUSDC) | Marketplace → người mua | người mua → người bán `cost - fee`, người mua → ví nhận phí `fee` |
| Hủy | `cancel(id)` (chỉ người bán) | Marketplace → người bán (phần còn lại) | — |

`cost = ceil(amount × price / 1e18)`, `fee = floor(cost × feeBps / 10000)`. Người mua luôn trả đúng `quote()`; phí trừ vào tiền người bán nhận.

## Phí sàn

- `feeBps` ≤ `MAX_FEE_BPS = 500` (5 %), `feeRecipient ≠ 0`; chỉ `DEFAULT_ADMIN_ROLE` gọi `setFee(bps, recipient)`.
- Mức phí được **chốt vào lệnh lúc niêm yết** (`listings(id).feeBps`): Admin đổi phí không ảnh hưởng lệnh đang mở.
- Deploy: `MARKET_FEE_BPS` (mặc định 50 = 0,5 %), `MARKET_FEE_RECIPIENT` (mặc định ví admin).
- API: `GET /market/fee`, `PUT /market/fee` (admin). Giao diện: trang Vai trò của Admin có ô "Phí sàn thứ cấp".

## Tuân thủ

- Marketplace phải nằm trên whitelist (script deploy để Compliance gọi `registerInvestor(marketplace, false)`); `list` báo `MarketplaceNotVerified` nếu chưa.
- Mỗi lần `buy`: người mua và người bán đều phải còn KYC và không bị đóng băng; không tự mua lệnh của mình (`SelfTrade`).
- AssetToken vẫn kiểm tra mọi chặng: tạm dừng, đóng băng (kể cả chính Marketplace), lock-up (token đang khóa không niêm yết được: chặng người bán → sàn revert `TokensLocked`), giới hạn số người nắm giữ, trần sở hữu nước ngoài.
- DvP nguyên tử: một chặng revert thì cả giao dịch revert, không có tiền mà không có token.

## Giới hạn đã biết (không đổi AssetToken)

1. **Marketplace là một "người nắm giữ"** khi đang giữ ký quỹ của một tài sản: tính vào `holderCount` (với `maxHolders` rất nhỏ, niêm yết có thể bị `MaxHoldersReached`).
2. **Token đang niêm yết không có phiếu biểu quyết** (giống token nằm trên sàn) và vẫn nằm trong `votableSupply`.
3. **Trần nước ngoài**: Marketplace được đăng ký là nhà đầu tư trong nước, nên khi người nước ngoài niêm yết, phần đó tạm rời `foreignHeld`. Nếu trong lúc đó người nước ngoài khác mua kín trần, lệnh `cancel` (chặng trả về) sẽ chờ (`ForeignCapExceeded`) cho đến khi còn chỗ; người mua trong nước vẫn khớp được. Có test `test_foreignSellerEscrowFreesCapUntilCancel`.
4. Người bán bị đóng băng / mất KYC không hủy được (chặng trả về bị token từ chối) cho tới khi Compliance gỡ, hoặc Compliance dùng `forcedTransfer`.

## Backend

- `market.py`: bỏ kiểm tra "đã hứa ở lệnh khác" (token đã rời ví); kiểm tra Marketplace đã whitelist; trả `fee_bps`, `escrow`, và `fee` / `seller_proceeds` khi khớp.
- Snapshot cổ tức và file CSV người nắm giữ **ghi có token ký quỹ cho người bán** (`services/holders.py: with_escrow_owners`, dựng lại từ sự kiện `Listed/Purchased/Cancelled`, đối chiếu với số dư của Marketplace; lệch thì từ chối).
- AML: chặng ký quỹ (người bán → sàn khi niêm yết, sàn → người bán khi hủy) không bị tính là chuyển P2P.
- Chain cũ (Marketplace không có escrow) phải `make demo-reset && make demo-up`; `demo-up` tự phát hiện qua `MAX_FEE_BPS()`.
