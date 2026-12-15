# P0 hợp đồng: đợt chào bán có ký quỹ (OfferingEscrow) và ONCHAINID

Bản P0 thêm luồng chào bán mới **song song** với luồng cũ. `IdentityRegistry`, `AssetFactory` cũ, `PrimarySale` và mọi màn hình hiện tại vẫn chạy như trước; backend chuyển sang luồng mới ở bước "sales v2".

## ONCHAINID (ERC-734/735, theo ERC-3643/T-REX)

| Hợp đồng | Vai trò |
|---|---|
| `onchainid/Identity` | Danh tính của một nhà đầu tư. Khóa (ERC-734): 1 = quản lý (ví của nhà đầu tư), 2 = hành động, 3 = claim (Compliance được thêm làm *claim agent*). Claim (ERC-735): `claimId = keccak256(issuer, topic)`, thêm lại cùng issuer + topic sẽ thay claim cũ. |
| `onchainid/ClaimIssuer` | Danh tính của bên cấp claim (nền tảng). Chữ ký claim là `personal_sign(keccak256(abi.encode(identity, topic, data)))` của một khóa purpose 3; thu hồi được từng chữ ký. |
| `onchainid/ClaimTopicsRegistry` | Các topic bắt buộc để được coi là "đã KYC" (lab: chỉ `KYC = 1`). |
| `onchainid/TrustedIssuersRegistry` | Bên cấp claim tin cậy và topic họ được cấp. |
| `onchainid/ClaimIdentityRegistry` | Ánh xạ ví → Identity + quốc gia. `isVerified` = mọi topic bắt buộc có claim hợp lệ (đúng issuer tin cậy, chữ ký chưa bị thu hồi, chưa hết hạn). Thêm `investorTier` (topic `TIER = 2`) và `isForeign` (topic `RESIDENCY = 3`, mã ISO số, 704 = Việt Nam). |

Dữ liệu claim: `abi.encode(uint256 value, uint64 validUntil)`. Claim hết hạn thì ví mất trạng thái đã KYC, không cần giao dịch thu hồi.

`IIdentityRegistry` là giao diện chung (`isVerified`, `isCompliance`, `isForeign`) mà `AssetToken` và `AssetGovernor` dùng, nên một token có thể gắn với registry cũ hoặc registry ONCHAINID.

### Chuyển dữ liệu từ registry cũ

`script/MigrateIdentity.s.sol`: với mỗi ví trong `MIGRATE_WALLETS` đang được whitelist ở registry cũ, tạo Identity, ký 3 claim (KYC; TIER = 1 vì registry cũ không có bậc; RESIDENCY = 704, hoặc 0 nếu ví có cờ nước ngoài) và đăng ký vào `ClaimIdentityRegistry`. Ví đã chuyển hoặc chưa KYC được bỏ qua, nên chạy lại an toàn.

```
LEGACY_REGISTRY=... CLAIM_REGISTRY=... CLAIM_ISSUER=... MIGRATE_WALLETS=0x..,0x.. \
COMPLIANCE_PRIVATE_KEY=... forge script script/MigrateIdentity.s.sol --rpc-url $RPC --broadcast
```

## Tài sản chào bán: nguồn cung cố định, chỉ escrow được mint

- `AssetFactory.createOfferingAsset(..., maxSupply)` tạo token có `maxSupply` cố định và trao `MINTER_ROLE` duy nhất cho `offeringMinter` (= `OfferingEscrow`, admin đặt bằng `setOfferingMinter`). Issuer **không** mint được token loại này.
- `AssetToken.mint` vượt `maxSupply` thì revert `MaxSupplyExceeded`. `mintWithLock` mint phần giữ lại của chủ sở hữu kèm khóa chuyển nhượng đến một thời điểm.
- Tài sản cũ (`createAsset`) vẫn do issuer mint như trước cho đến khi backend chuyển sang sales v2.

## OfferingEscrow (thay PrimarySale cho tài sản chào bán)

- Giá mặc định 50 mUSDC/token (truyền `price = 0`), issuer đổi được theo từng tài sản. Chỉ mua token nguyên, nên tiền ký quỹ luôn bằng đúng số token × giá.
- Cửa sổ bán `[opensAt, closesAt)`, phải công bố trước ít nhất `noticePeriod` (mặc định 15 ngày theo NQ05; admin đổi được; script lab đặt 0 qua `OFFERING_NOTICE_SECONDS`).
- Soft cap / hard cap, mua tối thiểu, hạn mức theo bậc (bậc 1, bậc 2; bậc không có hạn mức thì không được mua), tính theo **danh tính** chứ không theo ví.
- Bật/tắt "chỉ nhà đầu tư nước ngoài" (NQ05) theo từng đợt, mặc định tắt; khi bật, người mua cần claim cư trú khác 704.
- Trần sở hữu nước ngoài và số người nắm giữ tối đa của token được kiểm tra ngay lúc đăng ký mua.
- Nhà đầu tư hủy được đến 48 giờ trước khi đóng, và bất cứ lúc nào khi Compliance tạm dừng đợt.
- Đóng đợt: đạt soft cap thì `Succeeded`, phần giữ lại của chủ sở hữu được mint kèm khóa; `settle` mint cho từng nhà đầu tư theo lô (trong nước trước, nước ngoài sau) và chuyển tiền (trừ phí phát hành `feeBps`, tối đa 10 %) cho SPV. Ví không nhận được token (bị đóng băng, hết hạn KYC) chuyển sang `Held`; Compliance hoàn tiền hoặc mint lại bằng `resolveHeld`. Không đạt soft cap thì `Failed`, mọi người tự `claimRefund` toàn bộ.
- Kiểm thử: `test/OfferingEscrow.t.sol` (39 ca) và bất biến `test/OfferingEscrowInvariant.t.sol` (số dư escrow = tiền của các vị thế còn mở, `sold ≤ hardCap`, chỉ mint khi thành công, tổng tiền bảo toàn).

## Địa chỉ trong deployments JSON

`Deploy.s.sol` ghi thêm: `ClaimTopicsRegistry`, `TrustedIssuersRegistry`, `ClaimIssuer`, `ClaimIdentityRegistry`, `OfferingAssetFactory`, `OfferingEscrow`. Các khóa cũ giữ nguyên địa chỉ (hợp đồng mới được triển khai sau cùng).

## KYC phát và thu hồi claim (backend `kyc.py`)

`app/services/onchainid.py` (dùng `IdentityFactory`, ví Compliance là claim agent và là khóa ký của ClaimIssuer):

| Thao tác | Registry cũ | ONCHAINID | Hồ sơ KYC (máy trạng thái) |
|---|---|---|---|
| `POST /kyc/submit` | | | → `pending` |
| `POST /kyc/{id}/approve?tier=1\|2&foreign=&country=` | whitelist (+ cờ nước ngoài) | tạo Identity nếu chưa có; claim KYC, TIER, RESIDENCY (704, mã nước khác, hoặc 0 = nước ngoài chưa rõ); `registerIdentity` / `updateCountry` | → `approved` (bậc, cư trú, hạn 365 ngày) |
| `POST /kyc/{id}/reject {reason, reason_code}` | | | → `rejected` (lần 3 khóa 30 ngày) |
| `POST /kyc/whitelist/{user}` (lab) | whitelist | như approve | → `approved` (ghi lý do "onboard trực tiếp") |
| `POST /kyc/nationality` | `setForeign` | claim RESIDENCY mới (trước khi đồng bộ token) | cập nhật cư trú |
| `POST /kyc/unwhitelist/{user}` | gỡ | thu hồi chữ ký 3 claim tại ClaimIssuer | → `revoked` |

**Thu hồi KYC khi xử lý vi phạm (tuỳ chọn).** `POST /kyc/freeze` và `POST /compliance/aml/alerts/{id}/freeze` nhận thêm `revoke_kyc: true` (chỉ khi đóng băng, không áp dụng khi mở băng; giao diện có ô tick «Thu hồi KYC (ONCHAINID)» kèm bước xác nhận). Khi bật, sau khi đóng băng thành công backend thu hồi chữ ký 3 claim trên ClaimIssuer, gỡ ví khỏi whitelist IdentityRegistry cũ (để tài sản cũ, Marketplace và cổ tức cũng bị chặn), chuyển hồ sơ KYC sang `revoked` và ghi `enforcement_actions` loại `claim_revoke`. Thao tác lặp lại được an toàn; nếu đóng băng xong mà thu hồi lỗi, API vẫn trả 200 kèm `kyc_revocation.partial = true` và thông báo song ngữ thay vì lỗi 500. Người bị thu hồi KYC vẫn rút vốn được qua thanh lý hoặc mua lại, vì `burnFromVault` bỏ qua các kiểm tra tuân thủ; mở băng không khôi phục KYC, nhà đầu tư phải làm lại KYC. Chuyển giao cưỡng chế không tự thu hồi KYC, nhưng ví nhận giờ phải được xác minh cả trên `ClaimIdentityRegistry` (khi ONCHAINID đã triển khai) lẫn registry cũ.

`GET /kyc/status` trả thêm `onchainid` (identity, verified, tier, country, foreign) đúng như OfferingEscrow nhìn thấy. Marketplace cũng được cấp ONCHAINID trong `Deploy.s.sol` để giữ token của tài sản chào bán khi niêm yết.

## Luồng bán v2 trong backend (PR p0-sales-v2)

Sự kiện và trạng thái của `OfferingEscrow` quyết định các bước "system" của máy trạng thái đợt chào bán; backend chỉ gửi giao dịch rồi đồng bộ.

| Bước | API | Giao dịch on-chain | Ai ký |
|---|---|---|---|
| Token hóa hồ sơ đã duyệt | `POST /workflow/dossiers/{id}/tokenize` | `AssetFactory.createOfferingAsset` (tổng cung cố định) | issuer |
| Lên lịch (draft → scheduled), hồ sơ → offering | `POST /workflow/offerings/{id}/transitions {to: scheduled}` | `createOffering(terms)` | issuer |
| Tạm dừng / mở lại | `... {to: paused \| open}` | `pause` / `resume` | compliance |
| Hủy đợt | `... {to: cancelled}` | `cancelOffering` | issuer (compliance → khóa admin) |
| Đăng ký mua | `POST /offerings/{id}/subscribe {amount, otp_id?, otp_code?}` | `approve` + `subscribe` | ví nhà đầu tư |
| Hủy đăng ký / nhận hoàn tiền | `POST /offerings/{id}/cancel-subscription`, `/claim-refund` | `cancelSubscription` / `claimRefund` | ví nhà đầu tư |
| Chốt đợt | `POST /offerings/{id}/finalize` | `finalize` | issuer / compliance |
| Phân bổ | `POST /offerings/{id}/settle {max_count}` | `settle` | issuer / compliance |
| Xử lý vị thế tạm giữ | `POST /offerings/{id}/resolve-held` | `resolveHeld` | compliance |

Đồng bộ (`app/services/offerings.py::sync`, chạy ở mọi GET `/offerings…`, sau mỗi giao dịch và `POST /offerings/sync`): đọc log `OfferingFinalized`, `OfferingCancelled`, `ProceedsReleased`, `Allocated` từ con trỏ `offering-escrow`, so trạng thái chain (`status`, `isSettled`) với DB rồi áp dụng: scheduled → open khi tới `opensAt`; `Succeeded` → succeeded (hồ sơ → operating); `Failed` → failed (hồ sơ → offering_failed); `Cancelled` → cancelled (hồ sơ → approved); đã settle → settled. Mỗi bước ghi vào nhật ký băm chuỗi kèm tx hash của sự kiện.

API mint tự do (`POST /assets/{id}/mint`) và màn hình Mint đã bỏ: token chỉ được phát hành qua đợt chào bán. Dữ liệu mẫu cho tài sản legacy dùng `scripts/lab_mint.py` (khóa issuer lab, chỉ lab); dữ liệu mẫu theo luồng mới dùng `scripts/lab_offering.py`.
