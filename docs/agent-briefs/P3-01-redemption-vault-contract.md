# P3-01 — Hợp đồng `RedemptionVault` (mua lại, thanh lý, redeem và burn)

- **Nhánh:** `p3-01-redemption-vault`
- **Agent chính:** Cursor · **Dự phòng:** Claude
- **Lớp:** hợp đồng (Foundry) + script deploy + Slither
- **Phụ thuộc:** toàn bộ P1 và P2 đã merge, nhất là **P2-07** (mẫu biểu quyết "Bán tài sản", "Chấp nhận buyback").

## Mục tiêu
Đặc tả F8: có **đường ra rõ ràng cho NĐT ngoài thị trường thứ cấp**.
- **Mua lại (buyback):** Đề nghị → Biểu quyết → Mở cửa sổ chào mua → Phân bổ → Burn. Issuer đề nghị giá mỗi token (mUSDC), số lượng tối đa, cửa sổ chào mua; mUSDC nạp trước vào vault. NĐT gửi token vào vault; nếu tổng gửi vượt số lượng tối đa thì **phân bổ theo tỷ lệ**; NĐT nhận mUSDC, token bị **burn**.
- **Thanh lý:** Thông qua bán → `PropertyRecord` ForSale → Đã ký HĐ mua bán → Sold → Tiền vào vault → NĐT đổi token lấy tiền → Đóng SPV. mUSDC thuần nạp vào vault; NĐT redeem: burn token, nhận tiền **theo tỷ lệ nắm giữ**; hết hạn thì phần còn lại do SPV giữ hộ.
- F3 bước 5: **chỉ RedemptionVault burn**, khi NĐT nhận tiền mua lại hoặc tiền thanh lý. Không có burn thủ công.

## Bối cảnh
- `contracts/src/AssetToken.sol`: ERC20 + `Pausable`; `_update` chặn khi pause, kiểm tra đóng băng/lockup/tuân thủ. **Chưa có hàm burn công khai.** Thêm quyền burn giới hạn cho vault (ví dụ `BURNER_ROLE` chỉ cấp cho `RedemptionVault`), burn đi qua `_update(from, address(0))` nhưng phải bỏ qua kiểm tra tuân thủ của người nhận 0 và không bị pause chặn nếu tài sản đang thanh lý (quyết định và ghi rõ).
- `contracts/src/PropertyRecord.sol`: `Status { Active, ForSale, UnderRenovation, Sold }`, `recordDecision(documentHash, note)`.
- `contracts/src/MockUSDC.sol`: mUSDC 6 chữ số thập phân.
- Mẫu hợp đồng có phân quyền: `SeparatedAccessControl`; chống reentrancy: `ReentrancyGuard`.

## Thiết kế bắt buộc
1. **Đợt mua lại** `createBuyback(assetToken, pricePerToken, maxAmount, start, end)` — Issuer của tài sản. `fundBuyback(id, amount)` nạp mUSDC (phải đủ `maxAmount * price` trước khi mở).
2. `tender(id, amount)` — NĐT chuyển token vào vault (cần approve), ghi `tendered[id][holder]`.
3. `finalizeBuyback(id)` sau `end`: `acceptedRatio = min(1, maxAmount / totalTendered)`; mỗi NĐT được chấp nhận `tendered * acceptedRatio`.
4. `claimBuyback(id)` — NĐT nhận `accepted * price`, token được chấp nhận **burn**, phần token không được chấp nhận **trả lại** NĐT.
5. **Thanh lý** `openLiquidation(assetToken, deadline)` — chỉ khi `PropertyRecord.status == Sold` (đọc từ record của tài sản). `fundLiquidation(asset, amount)` nạp mUSDC thuần. `redeem(asset, amount)` — NĐT gửi token, burn, nhận `amount / totalSupplyAtOpen * proceeds`. Chụp `totalSupplyAtOpen` lúc mở để burn không làm đổi tỷ lệ.
6. `sweepLiquidation(asset)` sau deadline: phần mUSDC chưa ai redeem chuyển cho **ví SPV** giữ hộ; ghi sự kiện.
7. Sự kiện: `BuybackCreated`, `BuybackFunded`, `Tendered`, `BuybackFinalized`, `BuybackClaimed`, `LiquidationOpened`, `LiquidationFunded`, `Redeemed`, `LiquidationSwept`, `TokensBurned`.
8. Bất biến: tổng mUSDC trả ra ≤ mUSDC nạp; tổng token burn = token được chấp nhận/redeem; không ai rút tiền NĐT ngoài NĐT.

## File được sửa
- `contracts/src/RedemptionVault.sol` (mới)
- `contracts/src/AssetToken.sol` (chỉ thêm burn giới hạn cho vault: `BURNER_ROLE` + `burnFromVault`)
- `contracts/test/RedemptionVault.t.sol`, `contracts/test/RedemptionVaultInvariant.t.sol` (mới)
- Script deploy mới `contracts/script/DeployRedemptionVault.s.sol`

## File KHÔNG được đụng
- `OrderSettlement`, `Marketplace`, `OfferingEscrow`, `DividendDistributor`
- Backend, frontend, migration
- Test có sẵn

## Tiêu chí xong
- [ ] Có `RedemptionVault` với mua lại (cửa sổ, phân bổ tỷ lệ, claim) và thanh lý (redeem theo tỷ lệ, sweep về SPV sau hạn).
- [ ] Token chỉ bị burn bởi `RedemptionVault` (AssetToken có `BURNER_ROLE` chỉ cấp cho vault); không có burn thủ công.
- [ ] Mua lại chưa nạp đủ mUSDC thì không mở được.
- [ ] Thanh lý chỉ mở khi `PropertyRecord` = Sold.
- [ ] Tỷ lệ thanh lý dùng `totalSupply` chụp lúc mở.
- [ ] Bất biến tiền/burn có test invariant.
- [ ] Có script deploy; `forge test` xanh; Slither 0 lỗi mới; test cũ không đổi.

## Lệnh test phải pass
```bash
make check-contracts
make slither
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-01-redemption-vault (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-01-redemption-vault-contract.md fully first.

Task (spec flows F8 and F3 step 5): new contract contracts/src/RedemptionVault.sol.
- Buyback: createBuyback(assetToken, pricePerToken, maxAmount, start, end) by the asset issuer; fundBuyback with mUSDC
  (must cover maxAmount * price before opening); tender(id, amount) moves investor tokens into the vault; finalizeBuyback
  computes acceptedRatio = min(1, maxAmount / totalTendered); claimBuyback pays accepted * price in mUSDC, burns accepted
  tokens and returns the unaccepted tokens.
- Liquidation: openLiquidation(assetToken, deadline) only if PropertyRecord.status == Sold; snapshot totalSupply at open;
  fundLiquidation deposits net mUSDC; redeem(asset, amount) burns tokens and pays amount / supplyAtOpen * proceeds;
  sweepLiquidation after the deadline sends unclaimed mUSDC to the SPV wallet.
- Only RedemptionVault may burn: add BURNER_ROLE + burnFromVault on AssetToken, granted only to the vault. Decide and
  document how burn interacts with pause/compliance checks in _update.
- Invariants: paid mUSDC <= deposited; burned == accepted/redeemed; nobody but investors can withdraw investor funds.
- Deploy script.

Rules:
- Follow TDD: failing Foundry tests first (contracts/test/RedemptionVault.t.sol, invariant suite).
- Do not modify OrderSettlement, Marketplace, OfferingEscrow, DividendDistributor, backend, frontend or existing tests.
- Run: make check-contracts; make slither. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, design choices, open issues.
```
