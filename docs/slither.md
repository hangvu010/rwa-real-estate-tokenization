# Phân tích tĩnh hợp đồng bằng Slither

Chạy: `pip install slither-analyzer`, rồi `make slither` (tương đương `cd contracts && slither . --config-file slither.config.json`). CI chạy job `slither` trong `.github/workflows/check.yml` và báo đỏ nếu có phát hiện mới.

Lần quét đầu (Slither 0.11, solc 0.8.24, 16 hợp đồng trong `contracts/src`, bỏ `lib/`, `test/`, `script/`): **47 kết quả**, không có lỗ hổng thật cần sửa code. Từng nhóm được xử lý như sau.

## Đánh dấu tại chỗ (`// slither-disable-next-line`, kèm lý do)

| Detector | Mức | Vị trí | Vì sao không phải lỗi |
|---|---|---|---|
| `arbitrary-send-erc20` | High | `PrimarySale.buy` | `from` không do người gọi chọn: là `sale.seller` (ví có `ISSUER_ROLE` đã gọi `openSale`). Mỗi lần chỉ chuyển đúng số token người mua trả tiền, trong cùng giao dịch (DvP). Marketplace không còn phát hiện này: từ khi có escrow, token đi từ chính hợp đồng (`safeTransfer`), `transferFrom` chỉ lấy từ `msg.sender`. |
| `weak-prng`, `incorrect-equality` | High / Medium | `ValuationOracle._median` (`n % 2 == 1`) | Đây là kiểm tra chẵn lẻ của độ dài mảng để lấy trung vị, không phải sinh số ngẫu nhiên. |
| `incorrect-equality` | Medium | `ValuationOracle._accept` (`lastSignedIndex == index - 1`), `deviationBps` (`v == 0`) | So sánh bằng là cố ý: số thứ tự lần định giá phải liên tiếp; `0` nghĩa là chưa có định giá. Không phụ thuộc số dư có thể bị đẩy lệch. |
| `reentrancy-no-eth`, `reentrancy-benign`, `reentrancy-events` | Medium / Low | `AssetGovernanceFactory.createGovernance` | Các lời gọi ra ngoài chỉ tới `GovernorDeployer`/`TimelockDeployer` (immutable, gán lúc deploy) và token do `AssetFactory` tạo (`isAsset`). Kiểm tra `GovernanceExists` đứng trước; không có ETH. |
| `missing-zero-check` | Low | `AssetFactory.setAssetRoles(pauser)`, `AssetGovernanceFactory` (`guardian_`) | `address(0)` là giá trị hợp lệ có chủ đích: tắt quyền dừng khẩn cấp / không thêm canceller. |
| `missing-zero-check` | Low | `AssetFactory.setOfferingMinter` | `address(0)` có chủ đích: tạm ngừng tạo tài sản chào bán mới. |
| `divide-before-multiply` | Medium | `OfferingEscrow.subscribe` (`(accepted / UNIT) * price`) | `accepted` luôn là số token nguyên (đã kiểm tra `% UNIT == 0`), phép chia chính xác. |
| `reentrancy-no-eth` | Medium | `OfferingEscrow.settle` / `_allocate` | Lời gọi ra ngoài duy nhất là `mint` của chính `AssetToken` do factory tạo; `settle` có `nonReentrant`, con trỏ lô được tăng trước lời gọi. |
| `reentrancy-events` | Low | `Identity._approve` | Sự kiện `Executed`/`ExecutionFailed` báo kết quả lời gọi nên chỉ phát được sau lời gọi; trạng thái `executed` đã được ghi trước. |
| `reentrancy-no-eth` | Medium | `RedemptionVault.redeem` / `claimBuyback` (`burnFromVault` / `settlementTransfer`) | `nonReentrant`; `paidOut`/`claimed` ghi trước lời gọi; callee là `AssetToken.burnFromVault` / `settlementTransfer` chỉ gọi được với `BURNER_ROLE` đã cấp cho vault. |
| `divide-before-multiply` | Medium | `RedemptionVault.claimBuyback` (`accepted / ASSET_UNIT * ASSET_UNIT`) | Cố ý làm tròn xuống nguyên token để phần trả lại luôn tender/redeem được sau này. |

## Loại trừ trong `contracts/slither.config.json` (thông tin, phong cách)

| Detector | Lý do |
|---|---|
| `timestamp` | Khóa chuyển nhượng, hạn chữ ký, hạn cổ tức, hạn giấy phép thẩm định tính bằng ngày; lệch vài giây của validator không ảnh hưởng. |
| `low-level-calls`, `calls-loop`, `costly-loop`, `cache-array-length` | `AdminMultisig.execute/batch` cố ý gọi `call` tới đích đã được đa chữ ký duyệt (kiểm tra `ok`, revert nếu lỗi); danh sách chủ sở hữu tối đa `MAX_OWNERS`. |
| `unused-return` | `Checkpoints.push` trả về giá trị cũ/mới, không cần dùng (giống `ERC20Votes` của OpenZeppelin). |
| `dead-code`, `unimplemented-functions` | Báo nhầm: `AssetToken._operationalRoles()` là override của hàm ảo trong `SeparatedAccessControl`, được gọi qua dispatch ảo. |
| `missing-inheritance` | `IFreezableAsset` là interface tối thiểu do `DividendDistributor` tự khai báo; `AssetToken` khớp chữ ký hàm. |
| `unindexed-event-address` | Đổi sang `indexed` làm đổi topic sự kiện (ABI) mà backend đang đọc; giữ nguyên. |
| `naming-convention`, `cyclomatic-complexity` | `CLOCK_MODE()` là tên chuẩn ERC-6372; `_update` gom mọi luật ERC-3643 vào một chỗ có chủ đích. |
| `solc-version`, `pragma`, `assembly` | Phong cách, phiên bản trình biên dịch cố định `0.8.24` trong `foundry.toml`. |

Sau khi đánh dấu: `slither . --config-file slither.config.json` → **0 kết quả** (quét lại ở P0 với OfferingEscrow và ONCHAINID: 82 hợp đồng, 0 kết quả).
