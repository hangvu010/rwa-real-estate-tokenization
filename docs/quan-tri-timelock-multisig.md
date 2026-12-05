# Quản trị bằng phiếu bầu, timelock và multisig

Cải tiến #2 của đề tài. Có ba phần:

1. **Biểu quyết theo token** cho từng tài sản. Người giữ token đề xuất và bỏ phiếu cho các việc của tòa nhà, ví dụ chi quỹ sửa thang máy, rao bán hay đổi đơn vị quản lý.
2. **Timelock** chạy đề xuất đã thông qua sau một thời gian khóa.
3. **Multisig 2-of-3 cộng timelock** thay cho ví admin một khóa.

Code: hợp đồng ở `contracts/src`, backend ở `backend/app/api/governance.py` và `backend/app/services/governance.py`, giao diện ở `/dashboard/governance`, demo ở `scripts/governance-demo.sh`.

## 1. Giải thích bằng lời thường

**Trước đây** ví admin là một khóa duy nhất. Ai lấy được khóa đó thì tạm dừng được mọi token, cấp quyền phát hành cho chính mình, và đổi luật. Còn người góp vốn vào tòa nhà thì không có tiếng nói nào về tiền thuê hay việc sửa chữa.

**Bây giờ** hai việc này tách riêng:

- **Việc của tòa nhà do người giữ token quyết.**
  - Mỗi token là một phiếu.
  - Số phiếu là số dư tại một khối "chụp ảnh" (snapshot), chốt ngay khi đề xuất mở.
  - Mua thêm sau snapshot không tăng phiếu. Bán đi sau snapshot cũng không mất phiếu.
  - Chỉ ví đã KYC và không bị đóng băng mới được đề xuất hoặc bỏ phiếu. Luật ERC-3643 vẫn giữ nguyên.
  - Đơn vị phát hành không có phiếu cho phần token chưa bán. Như vậy họ không tự quyết thay nhà đầu tư được.
  - Đề xuất thông qua (đủ ngưỡng 20% và phiếu tán thành nhiều hơn phản đối) phải nằm trong timelock 60 giây trên lab rồi mới chạy. Thực tế nên để vài ngày.
  - Tiền quỹ nằm trong chính timelock đó. Chỉ một đề xuất đã thông qua mới chi được.
- **Quyền quản trị nền tảng do multisig 2-of-3 giữ, có trễ.** Ba người ký là admin và 2 thành viên HĐQT. Mọi việc cần 2 chữ ký. Nguyên tắc là "thu hồi nhanh, cấp chậm":
  - **Chạy ngay khi đủ 2 chữ ký:** tạm dừng khẩn cấp, thu hồi khẩn cấp vai trò, phủ quyết đề xuất đang chờ.
  - **Đi qua AdminTimelock và chờ thêm 120 giây trên lab:** cấp vai trò, gỡ tạm dừng, đổi cấu hình. Khoảng chờ này cho mọi người kịp thấy và phản ứng.

## 2. Kiến trúc

```
AssetToken (IERC5805: getVotes / getPastVotes / getPastTotalSupply)
   │ checkpoint số dư mỗi lần chuyển, tự ủy quyền cho chính mình
   ▼
AssetGovernor (OZ Governor + Settings + CountingSimple + Votes + QuorumFraction + TimelockControl)
   │ chặn ví chưa KYC / bị đóng băng
   ▼ queue / execute
TimelockController (của tài sản; giữ quỹ mUSDC; proposer = governor; canceller = governor + multisig)
   ├─► MockUSDC.transfer(nhà thầu, …)        chi quỹ
   └─► PropertyRecord.setStatus / setManager / recordDecision   sổ vận hành on-chain

AdminMultisig (2-of-3, EIP-712) ──schedule──► AdminTimelock (120 s) ──► DEFAULT_ADMIN_ROLE mọi hợp đồng
        └── PAUSER_ROLE + GUARDIAN_ROLE (chạy ngay): pause, emergencyRevoke, hủy đề xuất
```

`AssetGovernanceFactory.createGovernance(asset)` tạo cả bộ Governor, Timelock và PropertyRecord trong một giao dịch. Sau đó nó tự từ bỏ quyền admin của timelock, nên không còn ai đi tắt qua được Governor.

Governor nặng khoảng 21,5 KB, gần chạm giới hạn EIP-170 (24.576 byte). Vì vậy factory triển khai nó qua `GovernorDeployer` và `TimelockDeployer` (`contracts/src/GovernanceDeployers.sol`).

## 3. Quyết định thiết kế (và lý do)

| Quyết định | Lý do |
|---|---|
| **Phiếu nằm trong AssetToken** (IERC5805 tự viết, `AssetToken.sol:315-409`), không thêm ERC20Votes | `ERC20Votes` cho phép `delegate`: người bị đóng băng có thể ủy quyền phiếu cho ví sạch. Ở đây mỗi ví tự ủy quyền cố định. `delegate()` revert `SelfDelegationOnly` (`:350`). Người giữ token không cần gửi giao dịch kích hoạt phiếu. |
| **Ví giữ `ISSUER_ROLE` không có phiếu**, và `getPastTotalSupply` trả về *tổng phiếu bầu được* (`:337`, `:387-409`) | Kho token chưa bán không được quyết thay nhà đầu tư. Ngưỡng 20% cũng tính trên phần đã bán, không phải tổng phát hành. Cấp hoặc thu hồi `ISSUER_ROLE` sẽ chuyển phiếu tương ứng. |
| **Đồng hồ là số khối** (`clock()` `:319`) | Cùng mốc với snapshot của cổ tức Merkle (PR #18). Không phụ thuộc giờ của validator. |
| **Kiểm KYC và đóng băng ngay lúc đề xuất hoặc bỏ phiếu** (`AssetGovernor.sol:64-116`) | Ví bị đóng băng vì nghi rửa tiền phải mất tiếng nói ngay. Lỗi rõ ràng: `VoterNotVerified`, `VoterFrozen`, `NoVotingPower`. |
| **Issuer được đề xuất không cần ngưỡng** (`:75`), nhưng vẫn phải KYC và không có phiếu | Đơn vị vận hành cần đưa việc ra bàn (sửa chữa, báo giá). Quyết định vẫn thuộc về người giữ token. |
| **Timelock riêng cho từng tài sản, giữ luôn quỹ** | Tiền của tòa A không chi được bằng phiếu của tòa B. Ai cũng thấy số dư quỹ trên chain. |
| **Multisig tự viết** (`AdminMultisig.sol`, 247 dòng), không dùng Safe | Không phụ thuộc mạng lúc chạy, chạy được trên Anvil và Besu không cần cài thêm. Đọc hết được trong buổi bảo vệ. Hỗ trợ ký EIP-712 (`confirmBySig`, `:131`) nên người ký không cần ETH để trả gas. |
| **PAUSER và GUARDIAN của token mới giao cho multisig ngay khi tạo** (`AssetToken.sol` constructor, `DeployGovernance.s.sol`) | Tạm dừng khẩn cấp dùng được cả trước khi bàn giao. Tài sản tạo sau khi bàn giao cũng thu hồi khẩn cấp được. Lỗi này lộ ra khi chạy thật, mục 5. |
| **Bàn giao là bước riêng, chủ động** (`POST /governance/admin/handover`, `governance.py:813`) | Các luồng admin cũ và test cũ vẫn chạy trước khi bàn giao. Sau bàn giao, API admin trả 409 kèm hướng dẫn (`admin.py`, `_require_admin_eoa`). |
| **Thông số lab:** delay 1 khối, kỳ bỏ phiếu 20 khối, ngưỡng đề xuất 1 token, quorum 20%, timelock tài sản 60 s (factory chặn trong khoảng 60 s đến 30 ngày), AdminTimelock 120 s | Demo trọn vẹn trong vài phút trên Besu (2 giây mỗi khối). Đổi qua biến môi trường `GOV_*` khi deploy, hoặc qua multisig với hành động `set_governance_config`. |

### Ma trận vai trò (entry point theo mức truy cập)

Đã liệt kê theo cách của tob-entry-point-analyzer: mọi hàm thay đổi trạng thái, nhóm theo ai được gọi.

| Hợp đồng | Ai cũng gọi được | Người giữ token (KYC, không đóng băng) | Issuer | Compliance | Multisig 2-of-3 (chạy ngay) | AdminTimelock (multisig + 120 s) | Chỉ hợp đồng |
|---|---|---|---|---|---|---|---|
| AssetToken | `transfer` (có luật ERC-3643) | phiếu tự động | `mint`, metadata, định giá | `setFrozen`, `forcedTransfer`, luật | `pause`, `emergencyRevoke` | `unpause`, `grantRole`, `revokeRole` | — |
| AssetGovernor | `queue`, `execute` (khi đủ điều kiện) | `propose` (≥ ngưỡng), `castVote*` | `propose` (miễn ngưỡng) | — | — | — | `relay`, `updateQuorumNumerator`, `setVotingPeriod` (chỉ qua timelock tài sản, tức qua biểu quyết) |
| Timelock tài sản | `execute` (executor = mọi người) | — | — | — | `cancel` (canceller) | — | `schedule` (proposer = governor) |
| PropertyRecord | — | — | — | — | — | — | `setStatus`, `setManager`, `recordDecision` (chỉ timelock tài sản) |
| AdminMultisig | — | — | — | — | `submit`, `confirm`, `revoke`, `execute` (owner); `confirmBySig` (ai cũng relay được) | — | `batch`, `addOwner`, `removeOwner`, `changeThreshold` (onlySelf) |
| AdminTimelock | `execute` khi tới hạn | — | — | — | `schedule`, `cancel` (proposer = multisig) | — | — |
| AssetGovernanceFactory | — | — | `createGovernance` (tài sản của mình) | — | — | `setConfig`, `setGuardian`, `createGovernance` | — |
| AssetFactory / IdentityRegistry / PrimarySale | — | — | `createAsset` | KYC | `emergencyRevoke` | quyền admin, `setAssetRoles` | — |

Tách quyền vẫn giữ sau bàn giao. Timelock không thể cùng lúc là issuer (`RoleConflict`, test `test_timelockCannotTakeOperationalRole`). Guardian không thu hồi được `DEFAULT_ADMIN_ROLE` hay `GUARDIAN_ROLE` (`SeparatedAccessControl.sol:25`).

## 4. Phân tích an toàn

Mỗi ca tấn công có một test forge bằng đúng tên đó trong `contracts/test/AssetGovernor.t.sol` và `AdminMultisig.t.sol`.

| Ca tấn công | Kết quả | Test |
|---|---|---|
| Bỏ phiếu xong chuyển token cho ví khác, ví đó bỏ phiếu tiếp | Ví nhận có 0 phiếu tại snapshot | `test_attack_voteAfterTransfer_usesSnapshot` |
| Mua gom sau snapshot | Không có phiếu | `test_attack_buyAfterSnapshot_hasNoVotes` |
| Flash loan trong cùng một khối | Checkpoint cuối khối bằng 0 | `test_attack_flashLoanInsideOneBlock_netsToZero` |
| Bỏ phiếu 2 lần | `GovernorAlreadyCastVote` | `test_attack_doubleVote` |
| Ví chưa KYC, hoặc bị đóng băng, đề xuất hay bỏ phiếu | `VoterNotVerified`, `VoterFrozen` | `test_attack_unverifiedVoter`, `test_attack_frozenVoter`, `test_attack_unverifiedOrFrozenCannotPropose` |
| Thực thi trước hạn timelock, không qua queue, hoặc gọi thẳng timelock | revert | `test_attack_executeBeforeTimelockDelay`, `test_attack_executeWithoutQueue`, `test_attack_bypassGovernorDirectlyOnTimelock` |
| Phát lại chữ ký `castVoteBySig` | revert (nonce) | `test_attack_castVoteBySigReplay` |
| Multisig dưới ngưỡng, người ngoài ký, xác nhận 2 lần, thực thi 2 lần | revert | `test_attack_belowThreshold`, `test_attack_nonOwner`, `test_attack_doubleConfirmDoesNotCountTwice`, `test_attack_executeTwice` |
| Phát lại chữ ký EIP-712 multisig: cùng giao dịch, giao dịch khác, multisig khác | revert | `test_attack_replaySameSignature`, `…OnAnotherTransaction`, `…OnAnotherMultisig` |
| Một chủ ký tự tạm dừng; lên lịch ngắn hơn minDelay; người ngoài lên lịch | revert | `test_attack_singleOwnerCannotPause`, `test_attack_scheduleShorterThanMinDelay`, `test_attack_onlyMultisigCanSchedule` |

**Fuzz và invariant** (tob-property-based-testing, dùng sẵn forge, không cài thêm echidna hay medusa):

- `testFuzz_votesTrackBalances`: phiếu luôn khớp số dư.
- `testFuzz_cannotExecuteWithFewerThanThreshold`: duyệt mọi tập con người ký.
- `GovernanceInvariant.t.sol`: handler ngẫu nhiên gồm chuyển, mint, cấp và thu hồi issuer, đóng băng, cưỡng chế. Bất biến luôn đúng: tổng phiếu = tổng số dư của ví không phải issuer = `votableSupply`. Cấu hình 64 lần chạy × độ sâu 200.

### Rà soát bảo mật (pashov-solidity-auditor, áp dụng thủ công) và cách xử lý

| # | Phát hiện | Mức | Xử lý |
|---|---|---|---|
| 1 | Tạm dừng token không chặn được `forcedTransfer` của một khóa compliance bị lộ | Cao | **Đã sửa.** Thêm `GUARDIAN_ROLE.emergencyRevoke` (`SeparatedAccessControl.sol:25`) để multisig rút khóa ngay; test `test_leakedComplianceKey_revokedImmediately`. |
| 2 | Timelock tài sản có thể đặt delay bằng 0 | Trung bình | **Đã sửa.** Factory chặn trong khoảng 60 s đến 30 ngày (`InvalidConfig`). |
| 3 | Thu hồi khẩn cấp trên nhiều hợp đồng mất nhiều giao dịch, có độ trễ giữa chúng | Trung bình | **Đã sửa.** Thêm `AdminMultisig.batch`, nguyên khối: hoặc chạy hết, hoặc không chạy gì. |
| 4 | Tài sản tạo sau bàn giao không có GUARDIAN, nên `emergencyRevoke` revert và kéo hỏng cả lô | Trung bình | **Đã sửa** (lộ ra ở live test). Constructor cấp cả GUARDIAN cho multisig. Backend giải mã lỗi bên trong `CallFailed`. |
| 5 | Chiếm quyền sớm: khi mới bán 5% thì một người giữ nhỏ cũng đạt ngưỡng 20% | Trung bình | **Chấp nhận, có giảm thiểu.** Multisig phủ quyết được trong thời gian khóa (`cancel_proposal`). Quỹ chỉ có tiền khi issuer nạp vào. Khuyến nghị: chỉ bật biểu quyết sau khi bán đủ. |
| 6 | Ví bị đóng băng hoặc mất KYC vẫn nằm trong mẫu số của quorum | Thấp | Chấp nhận. Ngưỡng nhìn chung dễ đạt hơn một chút, nhưng người bị chặn không bỏ phiếu được. |
| 7 | Bán tài sản chỉ cần đa số đơn giản | Thiết kế | **Cần chủ repo quyết.** Có thể thêm một Governor riêng với quorum 50% hoặc đa số 2/3 cho lệnh `set_status(Sold)`. |
| 8 | Đổi guardian ở factory không cập nhật timelock của tài sản đã tạo | Thấp | Ghi nhận. Cấp lại `CANCELLER_ROLE` thì cần biểu quyết của chính tài sản đó. |
| 9 | Chủ ký bị gỡ rồi thêm lại thì xác nhận cũ được tính lại | Thấp | Ghi nhận. Hàm đếm lại theo danh sách chủ ký hiện tại; chủ ký có thể `revoke` trước. |
| 10 | Giao dịch multisig không có hạn | Thấp | Ghi nhận. Giao dịch cũ chưa chạy vẫn chờ, chủ ký thu hồi được. |
| 11 | Issuer spam đề xuất | Thấp | Không thông qua được nếu không có phiếu, chỉ tốn gas của chính issuer. |
| 12 | `getPastTotalSupply` trả về tổng phiếu bầu được, không phải tổng phát hành (khác chuẩn) | Ghi chú | Đã ghi rõ trong NatSpec. Công cụ ngoài đọc "total supply" cần biết điều này. |
| 13 | Thu hồi `ISSUER_ROLE` làm kho token chưa bán của ví đó có phiếu | Ghi chú | Do thiết kế (test `test_emergencyRevokeIssuerRestoresItsVotes`). Chỉ multisig 2-of-3 làm được, và chỉ ảnh hưởng các snapshot về sau. |
| 14 | Lab cũ (deploy trước PR này): token và registry thiếu hàm mới | Vận hành | `demo-up` tự triển khai AssetFactory mới và giữ factory cũ dưới tên `AssetFactoryLegacy`. Tài sản cũ không bật biểu quyết được (API trả 409). Thu hồi khẩn cấp bỏ qua hợp đồng không có hàm. |

## 5. Gas đo thật (`scripts/governance-demo.sh`, ngày 06/12/2026)

| Thao tác | Anvil | Besu QBFT |
|---|---:|---:|
| `createGovernance` (Governor + Timelock + PropertyRecord) | 6.039.293 | 6.056.393 |
| `propose` (2 lệnh) | 99.265 | 99.265 |
| `castVoteWithReason` (qua API) | 104.664 | 104.664 |
| `castVote` (cast, gọi thẳng) | 103.069 | 103.069 |
| `queue` | 157.542 | 157.542 |
| `execute` (chi quỹ + đổi trạng thái) | 155.592 | 155.592 |
| multisig `submit` (kèm tự xác nhận) | 196.482 | 213.582 |
| multisig `confirmBySig` (EIP-712, relay) | 65.999 | 65.975 |
| multisig `execute` (pause) | 89.297 | 89.285 |
| multisig `execute` (lên lịch trên AdminTimelock) | 116.394 | 116.394 |
| AdminTimelock `execute` (unpause) | 42.144 | 42.132 |
| `transfer` issuer → holder lần đầu | 189.172 | 189.172 |

**Chi phí của checkpoint phiếu:** chuyển token giữa hai người đã có số dư tốn 139.566 gas, trên token cũ không có phiếu là 69.305 gas, tức thêm khoảng 70k gas. Phần thêm này là 2 checkpoint mới (người gửi và người nhận), thêm việc kiểm vai trò và 2 event `DelegateVotesChanged`.

Trên Besu (lab dùng `zeroBaseFee`) phí này bằng 0. Trên mạng công khai thì đây là cái giá của snapshot không cần tin backend. Hai lần chuyển trong cùng một khối chỉ ghi đè checkpoint, nên rẻ hơn.

Chênh lệch nhỏ giữa Anvil và Besu ở `submit` đến từ độ dài mô tả (ghi chú khác nhau) và trạng thái slot lạnh hay nóng.

## 6. Kiểm thử

| Bộ test | Kết quả |
|---|---|
| `forge test` | 196 test, 16 suite, tất cả pass (trước PR là 128). Thêm 68 test mới: `AssetVotes` 12, `AssetGovernor` 24, `AdminMultisig` + `AdminHandover` + `EmergencyRevoke`, cộng invariant. |
| `pytest` trên lab Anvil mới (`demo-reset` rồi `demo-up`) | 153 pass, 3 skip. Hai skip là OCR do thiếu `tesseract-vie` (có sẵn từ trước). Một skip là test bàn giao, chỉ chạy khi đặt `RWA_LIVE_HANDOVER=1`. |
| Test bàn giao (`RWA_LIVE_HANDOVER=1`) | 6/6 pass. Sau bàn giao, các test của luồng admin trực tiếp tự skip, vì quyền đó đã không còn. |
| `tests/test_governance_unit.py` | Thông điệp lỗi tiếng Việt cho mọi custom error mới, phân quyền API, mã hóa calldata, digest EIP-712 đúng từng byte, migration 0008 lên và xuống, giải mã lỗi bọc trong `CallFailed`. |
| `tests/test_governance_live.py` | Tạo tài sản, bật biểu quyết, nạp quỹ, đề xuất. Chạy các ca: không có phiếu, chưa KYC, bị đóng băng, bỏ phiếu 2 lần, chuyển token sau snapshot. Sau đó bỏ phiếu, queue, thử thực thi sớm (bị chặn), thực thi (tiền và trạng thái đổi trên chain), thử phát lại (bị chặn). Cuối cùng multisig pause 2-of-3, phát lại chữ ký EIP-712. Trên Besu chạy 4 pass, 2 skip (đợi theo giờ thật). |
| Frontend | `tsc --noEmit` và `eslint .` sạch. |

## 7. Demo

```bash
bash scripts/demo-up.sh                       # Anvil; lab cũ được bổ sung hợp đồng quản trị
bash scripts/governance-demo.sh               # tua thời gian qua kỳ bỏ phiếu và timelock
HANDOVER=1 bash scripts/governance-demo.sh    # thêm bàn giao + gỡ tạm dừng qua AdminTimelock (không hoàn tác được trên lab đó)

# Besu QBFT 4 validator, 2 giây/khối (máy không có Docker: chạy native, cần Java 25+)
BESU_MODE=native BESU_BIN=/path/to/besu CHAIN=besu bash scripts/demo-up.sh
HANDOVER=1 bash scripts/governance-demo.sh    # chờ theo giờ thật, khoảng 5 phút
```

Script in ra từng bước kèm lệnh `cast`. Một vài lệnh tiêu biểu:

```bash
cast call $TOKEN "getPastVotes(address,uint256)(uint256)" $A $SNAPSHOT --rpc-url $RPC
cast call $GOV "castVote(uint256,uint8)" $PID 1 --from $ADMIN --rpc-url $RPC   # -> VoterNotVerified
cast send $GOV "castVote(uint256,uint8)" $PID 0 --private-key $KEY_B --rpc-url $RPC
cast call $GOV "proposalVotes(uint256)(uint256,uint256,uint256)" $PID --rpc-url $RPC
curl -X POST $API/governance/multisig/transactions/$ID/confirm -d '{"signer":"board1"}' …  # ký EIP-712, admin relay
```

Trên giao diện, trang **Biểu quyết** (nhà đầu tư, issuer) có danh sách đề xuất, thanh phiếu có vạch ngưỡng, nút bỏ phiếu, queue, thực thi, và nút "tua (lab)" trên Anvil.

Trang **Multisig & biểu quyết** (admin) có:

- giao dịch chờ ký,
- nút "Ký: Thành viên HĐQT 1/2" (ký EIP-712),
- thực thi, thực thi timelock,
- bảng bàn giao.

## 8. Năm câu hỏi thầy có thể hỏi

**1. Sao không cho bỏ phiếu theo số dư hiện tại cho đơn giản?**

Vì một token sẽ bỏ phiếu được nhiều lần: bỏ phiếu, chuyển sang ví khác, rồi bỏ tiếp. Người khác cũng có thể vay token trong một khối (flash loan) để lật kết quả.

Snapshot tại khối `proposal + votingDelay` khóa phiếu lại. `getPastVotes` đọc checkpoint đã ghi on-chain, không phải số do backend báo. Test `test_attack_voteAfterTransfer_usesSnapshot` và `test_attack_flashLoanInsideOneBlock_netsToZero` chứng minh điều này. Trên lab, A chuyển 100 token sau snapshot mà phiếu vẫn là 600.

**2. Đơn vị phát hành giữ token chưa bán, sao không có phiếu? Họ có lách được không?**

Họ là bên vận hành. Nếu kho chưa bán được tính phiếu thì họ luôn thắng, và biểu quyết chỉ còn là hình thức.

Ví có `ISSUER_ROLE` có 0 phiếu và nằm ngoài mẫu số của quorum (`AssetToken.sol:387-409`). Muốn có phiếu, họ phải bán token cho một ví đã KYC. Ví đó là người thật, chịu luật ERC-3643, và có thể bị compliance đóng băng.

Họ vẫn đề xuất được, nhưng chỉ người giữ token mới làm đề xuất thông qua.

**3. Multisig 2-of-3 thì khác gì một ví admin, nếu cả 3 khóa vẫn nằm trên server?**

Trên lab, khóa của 2 thành viên HĐQT nằm ở backend để demo được trên một máy. Điều này đã ghi rõ trên giao diện.

Nhưng cơ chế thì thật:

- hợp đồng chỉ chạy khi có 2 chữ ký khác nhau của chủ ký hợp lệ;
- chữ ký EIP-712 gắn với chainId, địa chỉ multisig, txId và hash dữ liệu, nên không phát lại được (3 test replay);
- người ký không cần ETH.

Khi triển khai thật, mỗi thành viên ký trên ví riêng (MetaMask, ví cứng), chỉ gửi chữ ký về. Code hợp đồng giữ nguyên.

Thêm nữa, việc cấp quyền đi qua AdminTimelock 120 s. Kể cả khi 2 khóa bị lộ, mọi người vẫn có thời gian thấy và phản ứng.

**4. Sao tạm dừng thì chạy ngay, mà gỡ tạm dừng hay cấp quyền lại phải chờ?**

Nguyên tắc là "thu hồi nhanh, cấp chậm":

- Hành động phòng thủ chạy ngay khi đủ 2 chữ ký: dừng giao dịch, rút khóa bị lộ (`emergencyRevoke`), phủ quyết đề xuất xấu. Kẻ tấn công không lợi gì khi ta dừng sớm.
- Hành động trao quyền phải chờ, vì đó là thứ kẻ tấn công muốn: gỡ dừng, cấp `ISSUER_ROLE`, đổi luật biểu quyết.

Guardian không thể thu hồi quyền admin hay guardian (`NotRevocableByGuardian`), nên đường nhanh không dùng để chiếm quyền được.

**5. Nếu ít người bỏ phiếu, hoặc có người mua gom ngay khi mới mở bán thì sao?**

- **Thiếu người bỏ phiếu:** cần tối thiểu 20% số phiếu bầu được (tán thành cộng phiếu trắng). Không đủ thì đề xuất ở trạng thái Defeated (test live `test_3_defeated_without_quorum`).
- **Mua gom sớm:** đây là rủi ro thật, đã ghi ở mục 4, phát hiện số 5. Giảm thiểu bằng ba cách:
  - phải KYC mới mua được;
  - quỹ chỉ có tiền khi issuer nạp;
  - multisig phủ quyết được trong 60 s khóa.

Với việc lớn như bán tài sản, nên đặt ngưỡng cao hơn hoặc đòi đa số 2/3. Phần này để chủ repo quyết.

## 9. Tham chiếu file

- **Hợp đồng**
  - `contracts/src/AssetToken.sol`
    - pause: 224
    - `_update` kèm checkpoint: 257-313
    - phiếu: 315-409
  - `contracts/src/AssetGovernor.sol`
    - điều kiện bỏ phiếu: 64-116
  - `contracts/src/AdminMultisig.sol`
    - submit, confirm, confirmBySig, execute: 110-166
    - batch: 205
  - `contracts/src/AssetGovernanceFactory.sol`
    - createGovernance: 112
  - `contracts/src/PropertyRecord.sol`
  - `contracts/src/SeparatedAccessControl.sol`
    - emergencyRevoke: 25
  - `contracts/src/GovernanceDeployers.sol`
  - `contracts/script/DeployGovernance.s.sol`
- **Backend**
  - `backend/app/api/governance.py`
    - enable: 164
    - propose: 270
    - vote: 380
    - queue: 414
    - execute: 432
    - lab advance: 470
    - multisig: 653-811
    - handover: 813
  - `backend/app/services/governance.py`
    - build_actions: 182
    - sync_governance: 389
    - proposal_live: 468
  - `backend/alembic/versions/0008_governance.py`
  - `backend/app/api/admin.py`: `_require_admin_eoa`
  - `backend/app/services/chain.py`: `REVERT_MESSAGES`, `friendly_revert`
- **Giao diện**
  - `frontend/src/app/dashboard/governance/page.tsx`
  - `frontend/src/components/governance/Proposals.tsx`
  - `frontend/src/components/governance/Multisig.tsx`
- **Test**
  - `contracts/test/AssetVotes.t.sol`
  - `contracts/test/AssetGovernor.t.sol`
  - `contracts/test/AdminMultisig.t.sol`
  - `contracts/test/GovernanceInvariant.t.sol`
  - `backend/tests/test_governance_unit.py`
  - `backend/tests/test_governance_live.py`
- **Demo**
  - `scripts/governance-demo.sh`
  - `scripts/demo-up.sh`: khối "governance"
