# Chia cổ tức bằng Merkle proof (kiểu pull)

Tài liệu cho cải tiến số 1: thay cách chia cổ tức cũ, trong đó backend chuyển mUSDC tới từng ví, bằng hợp đồng `DividendDistributor`. Issuer nạp tiền một lần kèm **Merkle root** của bảng phân bổ, sau đó mỗi nhà đầu tư **tự nhận** (claim) phần của mình bằng **Merkle proof**.

Số dòng trong tài liệu ứng với nhánh `feat/dividend-merkle`. Nếu code đổi, tìm theo tên hàm.

## 0. Bản đồ file

| Phần | File | Chỗ cần xem |
|---|---|---|
| Hợp đồng | `contracts/src/DividendDistributor.sol` | struct `Distribution` dòng 39–48; `createDistribution` 91–119; `claim` 123–140; `reclaim` 143–156; `verifyClaim` 169–176 |
| Test Foundry | `contracts/test/DividendDistributor.t.sol` | 22 test, dùng proof sinh từ Python (`test/fixtures/dividend_merkle.json`) |
| Deploy | `contracts/script/Deploy.s.sol` dòng 42, 81–83; `contracts/script/DeployDividendDistributor.s.sol`; `scripts/demo-up.sh` dòng 321–352 (lab cũ được bổ sung hợp đồng, không phải deploy lại) | |
| ABI | `contracts/abi/DividendDistributor.json` | |
| Cây Merkle (Python) | `backend/app/services/merkle.py` | `leaf_hash` 25; `hash_pair` 30; `build_tree` 70; `verify` 90; `allocate` 98 |
| Snapshot số dư | `backend/app/services/holders.py` | `replay_transfers` 34; `balances_from_events` 64; `snapshot_balances` 77 |
| Lập kế hoạch + ghi nhận claim | `backend/app/services/dividends_merkle.py` | `merkle_plan` 33; `apply_dividend_events` 118; `sync_dividends` 181 |
| API | `backend/app/api/dividends.py` | `/merkle/preview` 274; `POST /merkle` 286; `/{id}/proof` 440; `/{id}/claim` 447; `/{id}/reclaim` 508; `/sync` 540; `/{id}/tree` 682 |
| Indexer | `backend/app/services/aml/indexer.py` dòng 250–292 (3 sự kiện `Dividend*` vào bảng `chain_events`) | |
| CSDL | `backend/alembic/versions/0007_dividend_merkle.py` (thêm cột vào `dividend_distributions` và `dividend_payouts`) | |
| Giao diện | `frontend/src/app/dashboard/dividends/page.tsx` (issuer chọn "Merkle", nút "Nhận cổ tức" dòng 476–484, nút "Thu hồi phần dư" dòng 93–98) | |
| Demo | `scripts/dividend-merkle-demo.sh` | |
| Test Python | `backend/tests/test_dividend_merkle_unit.py` (21 test), `backend/tests/test_dividend_merkle_live.py` (2 test, cần lab) | |

Cách chia cũ vẫn giữ lại để so sánh: `POST /dividends/distribute`, hàm `distribute` trong `backend/app/api/dividends.py` dòng 141–229. Các đợt chia cũ trong CSDL có `mode = 'push'`.

## 1. Vì sao chuyển từ push sang pull

**Cách cũ (push)** nằm ở `backend/app/api/dividends.py`:

1. `plan()` (dòng 79–128) lấy khối mới nhất làm snapshot, gọi `holders_at` để dựng danh sách holder, rồi chia `floor(total * balance / supply)`.
2. `distribute()` lặp từng nhà đầu tư (dòng 184), và mỗi người là **một giao dịch `MockUSDC.transfer` do ví issuer ký** (dòng 203).

Cách này có các vấn đề sau:

| Vấn đề | Push (cũ) | Pull + Merkle (mới) |
|---|---|---|
| Số giao dịch issuer phải ký | N (mỗi holder một giao dịch) | 1 `createDistribution` (cộng 1 `approve` cho lần đầu) |
| Gas phía issuer | Tăng tuyến tính theo N | Gần như cố định (~188 nghìn) |
| Lỗi giữa chừng | Có thể "partial": người nhận rồi, người chưa | Tiền đã khóa trong hợp đồng, ai cũng tự nhận được |
| Ai đảm bảo số tiền đúng | Phải tin backend | Root lưu on-chain; hợp đồng kiểm proof; cây được công khai (`GET /dividends/{id}/tree`) để ai cũng tính lại được |
| Ví bị đóng băng / mất KYC | Bị loại vĩnh viễn, phần của họ chia cho người khác | Vẫn có lá trong cây; hợp đồng chặn claim cho tới khi Compliance gỡ chặn; hết hạn thì issuer thu hồi |
| Bằng chứng on-chain | Chỉ có các lệnh transfer rời rạc | Sự kiện `DistributionCreated` (root, total, snapshotBlock, deadline) và `Claimed` cho từng người |
| Lưu trữ on-chain | Không có | 1 root 32 byte cho mỗi đợt, không lưu danh sách |

Mẫu thiết kế này gọi là **pull payment**: hợp đồng không chủ động đẩy tiền mà để người nhận tự rút. OpenZeppelin khuyến nghị mẫu này vì một người nhận lỗi không làm hỏng cả đợt chia. Uniswap (airdrop UNI) và nhiều nền tảng RWA cũng phân phối theo kiểu "Merkle distributor" như vậy.

## 2. Merkle proof, giải thích đơn giản

**Lá (leaf).** Mỗi người được chia là một cặp `(ví, số tiền)`. Băm cặp này **hai lần**:

```
leaf = keccak256( bytes.concat( keccak256( abi.encode(account, amount) ) ) )
```

Code ở Solidity `DividendDistributor.sol` dòng 131 và Python `merkle.py` dòng 25–27. Lý do băm hai lần: nút trong của cây là hash của 64 byte (hai hash con). Nếu lá chỉ băm một lần từ 64 byte `abi.encode(address, uint256)`, kẻ gian có thể đưa một nút trong ra làm "lá" giả (tấn công second-preimage). Băm hai lần làm lá và nút trong không bao giờ trùng dạng nhau.

**Cây.** Ghép từng cặp hash rồi băm tiếp cho tới khi còn một hash duy nhất, đó là **root**. Hai con được **sắp xếp trước khi ghép** (`hash_pair`, `merkle.py` dòng 30–31), nên proof không cần ghi "trái" hay "phải". Đây đúng là quy ước của `MerkleProof.verify` trong OpenZeppelin.

Ví dụ 4 người, lấy từ `contracts/test/fixtures/dividend_merkle.json`:

```
                   root 0x80d9…2cef
                 /                  \
           H(L_A, L_?)            H(L_?, L_?)        <- nút trong
           /       \              /        \
        L_A      0x7305…       …          …           <- 4 lá
```

Proof của A chỉ gồm **các hash anh em trên đường từ lá A lên root**: `[0x7305…b116, 0xd51b…22f1]` (2 phần tử). Hợp đồng tính:

```
x = leaf(A, 270270271)
x = hash_pair(x, 0x7305…)     // lên tầng 1
x = hash_pair(x, 0xd51b…)     // lên root
x == root ?  -> hợp lệ
```

**Kích thước proof là log2(N).** 4 người cần 2 hash, 128 người cần 7 (test `test_gas_claimLargeTree`), 1 triệu người chỉ cần 20. Hợp đồng chỉ lưu 32 byte root, dù có bao nhiêu người.

**Vì sao không làm giả được?**
- Muốn nhận nhiều hơn thì phải tìm `amount'` sao cho hash vẫn ra đúng root. Điều đó tương đương phá keccak256, bất khả thi.
- Muốn dùng proof của người khác thì cũng không được, vì `account` nằm ngay trong lá. Đổi ví thì lá đổi, root tính ra sai. Test `test_badProofReverts` thử cả 4 kiểu gian lận: tăng số tiền, dùng proof của người khác, đổi ví, proof rỗng.
- Ai gọi `claim` cũng được, kể cả backend hay một "relayer" trả gas hộ, nhưng tiền **luôn về đúng `account` trong lá** (`DividendDistributor.sol` dòng 138, test `test_relayerClaimStillPaysAccount`).

**Bố cục cây chuẩn OpenZeppelin.** `build_tree` (`merkle.py` dòng 70–87) dựng cây giống hệt `StandardMerkleTree` của thư viện JS `@openzeppelin/merkle-tree`: sắp lá theo hash, lưu thành mảng phẳng, nút `i` có con `2i+1` và `2i+2`. Test `test_matches_openzeppelin_js` so root và proof với kết quả chạy thật bằng thư viện JS. `GET /dividends/{id}/tree` trả về đúng định dạng `standard-v1` đó, nên có thể nạp lại bằng `StandardMerkleTree.load(...)` để tự kiểm.

**Chống nhận hai lần.** `mapping(uint256 => mapping(address => bool)) _claimed` (dòng 53). Hàm `claim` kiểm tra ở dòng 127, rồi đặt cờ **trước khi chuyển tiền** ở dòng 136, theo mẫu checks–effects–interactions, cộng thêm `nonReentrant`. Test `test_doubleClaimReverts`.

## 3. Snapshot và tấn công "mua ngay trước khi chia"

### 3.1 Tấn công

1. **Dividend capture (mua chụp cổ tức).** Nếu số tiền được tính theo số dư *lúc chia*, kẻ biết trước lịch chia (người trong nội bộ, hoặc người canh mempool) sẽ mua ngay trước khi chia, nhận cổ tức, rồi bán ngay sau đó. Họ hưởng lợi nhuận của cả kỳ dù chỉ giữ token vài giây. Cách cũ lấy snapshot ở khối mới nhất ngay lúc bấm chia (`dividends.py` dòng 85–86), nên vẫn bị lộ khe hở này.
2. **Double-dipping (nhận hai lần bằng cùng một token).** Nếu làm pull "ngây thơ", tức tính theo `balanceOf` tại lúc claim: A claim xong chuyển token sang ví B, B claim tiếp. Cùng một token được trả cổ tức hai lần, và tiền của người claim sau sẽ bị rút cạn.

### 3.2 Snapshot giải quyết thế nào

Mỗi đợt chia gắn với **một khối snapshot S cố định** (`Distribution.snapshotBlock`, dòng 45; được phát trong sự kiện `DistributionCreated`). Quyền nhận được tính **một lần** từ số dư tại S, rồi đóng băng vào cây Merkle. Đây chính là khái niệm **"ngày đăng ký cuối cùng"** (record date) khi doanh nghiệp Việt Nam chốt danh sách cổ đông để trả cổ tức.

- Mua sau S thì không có lá trong cây, nên không nhận được gì. Bán sau S vẫn giữ nguyên quyền nhận.
- Mỗi ví chỉ có **đúng một lá**, nên chuyển token sau S cũng không tạo thêm quyền nhận. Double-dipping là không thể.
- Hợp đồng bắt buộc `snapshotBlock < block.number` (dòng 101): snapshot phải là khối đã chốt xong, không thể là khối tương lai.
- API nhận tham số `snapshot_block` (`GET /dividends/merkle/preview?...&snapshot_block=N`, và trường `snapshot_block` khi `POST /dividends/merkle`). Issuer có thể công bố trước "chốt quyền tại khối N", rồi tạo đợt chia sau đó.

Test live `test_1_create_claim_sync_double_claim` (`backend/tests/test_dividend_merkle_live.py` dòng 68) chuyển thêm 200 token cho investorB **sau** khi tạo đợt chia, rồi kiểm tra B vẫn chỉ nhận phần của 100 token tại snapshot.

Ví dụ chạy thật trên lab: tài sản 1 có B giữ 100 token tại khối 10, sau đó nhận thêm 200.

```
snapshot_block=10   -> B: 100 token -> 250 mUSDC ; A: 300 token -> 750 mUSDC
snapshot_block=234  -> B: 300 token -> 500 mUSDC ; A: 300 token -> 500 mUSDC
```

### 3.3 Lấy số dư tại khối S cho chắc chắn

Hàm `snapshot_balances` (`holders.py` dòng 77–98) làm hai bước:

1. **Nguồn sự thật là log `Transfer`.** `balances_from_events` (dòng 64–74) đọc toàn bộ sự kiện `Transfer` của token, từ khối deploy (lấy từ `create_tx_hash`) tới S, chia thành đoạn 2.000 khối vì Besu giới hạn khoảng `eth_getLogs`. Sau đó `replay_transfers` (dòng 34–51) cộng trừ theo thứ tự (khối, logIndex): mint là `from = 0x0`, burn là `to = 0x0`. `forcedTransfer` cũng đi qua `ERC20._update`, nên cũng phát `Transfer` và được tính.
2. **Đối chiếu bằng `eth_call` tại khối S**, nếu node còn trạng thái của khối đó. Gọi `balanceOf(addr)` và `totalSupply()` với `block_identifier=S`. Chỉ cần lệch một con số là **từ chối** (`SnapshotError`). Nếu node đã xóa trạng thái cũ thì giữ kết quả replay. API trả về `snapshot_check` = `"events+eth_call"` hoặc `"events"`.

Vì sao không dùng thẳng `eth_call` tại khối cũ? Log thì node nào cũng giữ mãi mãi, còn trạng thái lịch sử thì không. Besu dùng kho Bonsai mặc định, chỉ giữ trạng thái khoảng 512 khối gần nhất (trừ khi chạy chế độ archive). Anvil khởi động lại từ `--state` cũng mất lịch sử. Replay từ log luôn chạy được; `eth_call` chỉ là lớp kiểm tra thêm khi có thể. Test `SnapshotTest` (`test_dividend_merkle_unit.py` dòng 157–191) kiểm cả ba trường hợp: khớp, node đã xóa trạng thái, và lệch.

### 3.4 Ai được chia

`merkle_plan` (`dividends_merkle.py` dòng 48–69):
- **Loại** ví đang giữ `ISSUER_ROLE` (kho token chưa bán, như cách cũ) và **địa chỉ hợp đồng** (hợp đồng không tự claim được).
- **Không loại** ví bị đóng băng hoặc mất KYC. Lá của họ vẫn có trong cây, kèm ghi chú `claim_blocked`. Hợp đồng chặn claim (dòng 128–129) cho tới khi Compliance gỡ chặn. Quyền nhận được **tạm giữ, không bị tịch thu** (test `test_frozenCannotClaimUntilUnfrozen`, `test_unverifiedCannotClaimUntilReKyc`). Hết hạn mà vẫn chưa nhận thì issuer thu hồi.

## 4. Chia tiền và làm tròn

mUSDC có 6 chữ số thập phân, nên chia tỉ lệ sẽ có số lẻ. `allocate` (`merkle.py` dòng 98–122) dùng **phương pháp số dư lớn nhất** (Hamilton):

1. Mỗi người nhận `floor(total * balance / supply)`.
2. Phần còn thiếu (tối đa N−1 đơn vị raw) chia cho những người có **phần lẻ lớn nhất**, mỗi người thêm 1. Nếu bằng nhau thì xét theo địa chỉ, để kết quả luôn giống nhau.

Kết quả là tổng các lá **đúng bằng** `total`: không còn "bụi" kẹt trong hợp đồng, mỗi người lệch so với tỉ lệ chính xác dưới 1 đơn vị raw (0,000001 mUSDC). Ví dụ trong fixture: 1.000.000.001 raw chia cho số dư 10:10:10:7 thành 270.270.271 + 270.270.271 + 270.270.270 + 189.189.189 = 1.000.000.001.

Các test liên quan:
- `test_roundingSumEqualsTotal` (Foundry): 4 người claim hết thì `claimed == total` và hợp đồng còn 0.
- `AllocationTest` (pytest): 300 bộ số ngẫu nhiên, tổng luôn bằng `total`.

Ngoài ra hợp đồng còn một lớp phòng thủ ở dòng 134: `claimed + amount > total` thì revert `ExceedsDistribution`. Kể cả khi root bị dựng sai, một đợt chia cũng không thể rút tiền đã nạp cho đợt khác (test `test_rootCannotDrainOtherDistributions`).

## 5. Luồng chạy đầy đủ

```
Issuer (UI / API)                     Backend                                   Chain
-----------------                     -------                                   -----
Xem trước  ---- GET /dividends/merkle/preview ---> merkle_plan: snapshot S, allocate, build_tree
Tạo đợt    ---- POST /dividends/merkle ---------> approve mUSDC (lần đầu) ------> MockUSDC.approve
                                                  createDistribution(token, root, total, S, deadline)
                                                                                  -> kéo total mUSDC vào hợp đồng
                                                                                  -> DistributionCreated
                                                  lưu dividend_distributions (mode=merkle, onchain_id,
                                                  merkle_root, deadline, tree_json) + 1 dividend_payouts/người
                                                  (status=claimable, proof_json), gửi thông báo
Nhà đầu tư ---- GET /dividends/mine -------------> sync + danh sách "Chờ nhận"
           ---- POST /dividends/{id}/claim ------> kiểm trước (đã nhận? quá hạn? KYC? đóng băng?)
                                                  claim(id, ví, amount, proof) ----> Claimed
                                                  đánh dấu claimed từ sự kiện Claimed trong receipt
Ai cũng được: cast send claim(...) trực tiếp -----------------------------------> Claimed
           ---- POST /dividends/sync ------------> indexer lấy Dividend* vào chain_events
                                                  apply_dividend_events -> claimed
Sau hạn    ---- POST /dividends/{id}/reclaim ----> reclaim(id) ----------------------> Reclaimed
```

Một số chi tiết:
- **Hạn nhận**: tính theo **giờ của chain** (timestamp khối mới nhất, vì Anvil có thể đã được tua giờ), cộng thêm 5 phút đệm (`DEADLINE_PAD`, `dividends.py` dòng 46 và 315). Lý do: giao dịch vào khối sau, mà hợp đồng yêu cầu hạn tối thiểu 1 giờ (`MIN_CLAIM_PERIOD`, dòng 33).
- **Snapshot là khối mới nhất** thì phải chờ chain có khối mới trước khi gửi giao dịch (`_wait_past_block`, `dividends.py` dòng 248–261). Besu tự ra khối mỗi khoảng 2 giây; Anvil chỉ ra khối khi có giao dịch, nên backend gọi `evm_mine`.
- **Ghi nhận claim không phụ thuộc người gửi**: indexer có 3 spec `DividendCreated`, `DividendClaimed`, `DividendReclaimed` (`indexer.py` dòng 250–292, cho hợp đồng hiện tại và mọi hợp đồng cũ còn đợt chia trong CSDL: `dividend_distributor_addresses` dòng 133). `sync_dividends` chỉ chạy các cursor có tiền tố `Dividend`, bắt đầu từ khối của đợt chia đầu tiên, nên không phải quét lại toàn bộ AML. Các sự kiện này không phải giao dịch token, nên `events_to_trades` của AML bỏ qua chúng.
- **Phân quyền**: chỉ ví giữ `ISSUER_ROLE` trên **chính AssetToken đó** mới tạo được đợt chia (dòng 98, cùng cách kiểm như DocumentRegistry). Admin không thể là issuer vì `SeparatedAccessControl` cấm gộp hai vai trò (test `test_adminCannotCreate`). Hợp đồng không có admin, nên không ai đổi được root hay rút tiền của một đợt đã tạo.
- **Thu hồi**: ví đã nạp tiền, hoặc một ví đang giữ `ISSUER_ROLE`, được gọi `reclaim`, nhưng tiền **luôn về ví đã nạp** (test `test_reclaimByNewIssuerPaysFunder`).

## 6. So sánh gas: cũ và mới

Số liệu đo thật. Cột "receipt" là `gasUsed` của giao dịch trên Anvil, đã gồm 21.000 gas cơ bản, đo ngày 01/12/2026 bằng test live và `scripts/dividend-merkle-demo.sh`. Cột "forge" là gas thực thi trong `forge test --gas-report` / `-vvvv`, chưa gồm 21.000.

| Thao tác | Ai trả | receipt | forge |
|---|---|---|---|
| Cũ: `MockUSDC.transfer` cho 1 holder (ví đã có mUSDC) | issuer | 34.490 | — |
| Cũ: `MockUSDC.transfer` cho 1 holder (ví chưa có mUSDC) | issuer | 51.362 | 51.590 |
| Mới: `approve` (chỉ lần đầu) | issuer | 46.679 | 46.679 |
| Mới: `createDistribution` | issuer | 188.374 | 191.174 |
| Mới: `claim` đầu tiên của một đợt (`claimed` từ 0 lên khác 0) | nhà đầu tư | 125.681 | 129.190 |
| Mới: `claim` các lần sau, proof 1–2 tầng | nhà đầu tư | 108.545–108.581 | 112.114 |
| Mới: `claim` với cây 128 người, proof 7 tầng (claim đầu) | nhà đầu tư | — | 132.627 |
| Mới: `reclaim` | issuer | 51.059 | 64.489 (max) |
| Deploy `DividendDistributor` | deployer | — | 1.073.844 |

Đọc bảng:

- **Phía issuer**: cũ tốn N × (34–51 nghìn) và N giao dịch; mới tốn khoảng 188 nghìn và 1 giao dịch, **không phụ thuộc N**. Điểm hòa vốn khoảng 4–6 holder. Với 50 holder (mức `maxHolders` mặc định của AssetToken), issuer trả 1,72–2,57 triệu gas theo cách cũ, so với 0,19 triệu theo cách mới, tức ít hơn khoảng 9–13 lần.
- **Tổng toàn hệ thống thì pull tốn hơn**: 50 người claim mất khoảng 50 × 108,6 nghìn = 5,4 triệu gas. Mỗi lần claim phải gọi sang IdentityRegistry, AssetToken, kiểm proof và ghi cờ `_claimed` (một lần ghi từ 0 lên 1 tốn khoảng 22.100 gas). Cái lợi của pull không nằm ở tổng gas, mà ở chỗ: chi phí của issuer không tăng theo số holder, không có trạng thái chia dở dang, không phải tin backend, và người nhận tự chịu phí phần của mình. Trên lab Besu, giá gas bằng 0, nên ý nghĩa thực tế là số giao dịch và dung lượng khối.
- **Độ sâu proof gần như không ảnh hưởng**: thêm 5 tầng (từ 2 lên 7) chỉ tăng khoảng 3.400 gas, tức khoảng 700 gas mỗi tầng (32 byte calldata cộng một lần keccak256).

Có thể tự đo lại:

```bash
cd contracts && forge test --match-contract DividendDistributorTest --gas-report
forge test --match-test "test_gas_|test_roundingSumEqualsTotal" -vvvv | grep -E "DividendDistributor::(claim|createDistribution)|MockUSDC::transfer\("
cast receipt <tx_hash> gasUsed --rpc-url http://127.0.0.1:8545     # gas thật của một giao dịch
```

## 7. Demo trực tiếp bằng cast và curl

Điều kiện: lab đang chạy (`make demo-up` hoặc `CHAIN=besu make demo-up`), máy có `jq` (`sudo apt install jq`), tài sản `ASSET_ID` có nhà đầu tư đang giữ token. Ví dụ issuer mint rồi chuyển cho investorA 300 và investorB 100 trên giao diện.

```bash
bash scripts/dividend-merkle-demo.sh                      # tài sản 1, chia 1000 mUSDC
ASSET_ID=2 TOTAL=250 bash scripts/dividend-merkle-demo.sh
WARP=1 bash scripts/dividend-merkle-demo.sh               # Anvil: tua 31 ngày rồi issuer thu hồi
CLAIM_SECONDS=3600 bash scripts/dividend-merkle-demo.sh   # Besu: hạn 1 giờ, sau ~65 phút gọi reclaim
```

Script tự hỏi API (`GET /config`) xem lab đang chạy Anvil hay Besu, lấy RPC và địa chỉ hợp đồng từ đó, nên không cần đặt `RPC` hay `DEPLOY_JSON`. Script chạy lần lượt 9 bước. Có thể gõ tay từng lệnh để giải thích cho thầy:

```bash
API=http://127.0.0.1:8000; RPC=$(curl -s $API/config | jq -r .rpc_url)     # Anvil 8545 / Besu 8546
DD=$(curl -s $API/config | jq -r .contracts.DividendDistributor); USDC=$(curl -s $API/config | jq -r .contracts.MockUSDC)
ISS=$(curl -s -X POST $API/auth/login -H 'content-type: application/json' -d '{"username":"issuer","password":"lab"}' | jq -r .access_token)
INV_B=$(curl -s -X POST $API/auth/login -H 'content-type: application/json' -d '{"username":"investorB","password":"lab"}' | jq -r .access_token)

# 1. Xem trước (chưa gửi giao dịch): snapshot, số tiền, proof từng người
curl -s "$API/dividends/merkle/preview?asset_id=1&total_amount=1000000000" -H "authorization: Bearer $ISS" | jq '{snapshot_block, snapshot_check, merkle_root, payouts}'

# 2. Tạo đợt chia: nạp 1000 mUSDC + root
curl -s -X POST $API/dividends/merkle -H "authorization: Bearer $ISS" -H 'content-type: application/json' \
  -d '{"asset_id":1,"total_amount":"1000000000","period_label":"Q4/2026","claim_days":30}' | jq '{id, onchain_id, merkle_root, deadline, create_tx}'

# 3. Đọc lại trên chain (thay 1 bằng onchain_id)
cast call $DD "distributions(uint256)(address,address,bytes32,uint256,uint256,uint64,uint64,bool)" 1 --rpc-url $RPC
cast call $USDC "balanceOf(address)(uint256)" $DD --rpc-url $RPC        # hợp đồng đang giữ đúng total

# 4. investorB lấy proof (thay 9 bằng id trong DB)
P=$(curl -s $API/dividends/9/proof -H "authorization: Bearer $INV_B"); echo $P | jq .
ACC=$(echo $P | jq -r .account); AMT=$(echo $P | jq -r .amount); PROOF="[$(echo $P | jq -r '.proof|join(",")')]"

# 5. Kiểm proof bằng eth_call (miễn phí): true; tăng 1 đơn vị: false
cast call $DD "verifyClaim(uint256,address,uint256,bytes32[])(bool)" 1 $ACC $AMT "$PROOF" --rpc-url $RPC
cast call $DD "verifyClaim(uint256,address,uint256,bytes32[])(bool)" 1 $ACC $((AMT+1)) "$PROOF" --rpc-url $RPC

# 6. investorB tự claim, không qua backend (khóa lab công khai của Anvil #4)
cast send $DD "claim(uint256,address,uint256,bytes32[])" 1 $ACC $AMT "$PROOF" \
  --private-key 0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a --rpc-url $RPC
cast logs --address $DD "Claimed(uint256 indexed,address indexed,uint256)" --rpc-url $RPC

# 7. Claim lần 2: revert với selector 0xa9214540 = AlreadyClaimed(uint256,address)
cast sig "AlreadyClaimed(uint256,address)"

# 8. Backend đánh dấu "Đã nhận" từ sự kiện on-chain
curl -s -X POST $API/dividends/sync -H "authorization: Bearer $ISS" | jq .
curl -s $API/dividends/9 -H "authorization: Bearer $ISS" | jq '{status, claimed_amount, payouts: [.payouts[]|{display_name, status}]}'

# 9. (Anvil) quá hạn rồi thu hồi. Besu không tua giờ được: tạo đợt với "claim_seconds":3600, đợi qua deadline rồi gọi reclaim
cast rpc evm_increaseTime 2678400 --rpc-url $RPC && cast rpc evm_mine --rpc-url $RPC
curl -s -X POST $API/dividends/9/reclaim -H "authorization: Bearer $ISS" | jq '{status, reclaimed_amount}'
```

Kết quả khi chạy thật trên Anvil (rút gọn): bước 3 in `1000000000` và đúng root; bước 5 in `true` rồi `false`; bước 6 claim tốn 108.545 gas, B nhận 500000000; bước 7 lỗi `custom error 0xa9214540`; bước 8 B chuyển sang `claimed`, A vẫn `claimable`; bước 9 `reclaimed_amount` = 500000000 (phần của A chưa nhận).

Trên Besu QBFT (chainId 2026, khối 2 giây) kết quả y hệt: `createDistribution` 171.274 gas (đợt thứ 3 trên hợp đồng, allowance đã có), claim 108.545 gas. Khác biệt duy nhất là thời gian:
- Block timestamp là giờ thật, không tua được, nên muốn demo thu hồi phải tạo đợt với hạn 1 giờ (`CLAIM_SECONDS=3600`) và đợi qua hạn. Đã chạy thật trên Besu: trước hạn API báo `ClaimStillOpen`; sau hạn claim bị chặn (`ClaimClosed`), issuer thu hồi đủ phần chưa nhận, thu hồi lần 2 báo `AlreadyReclaimed`.
- Snapshot ở khối mới nhất thì backend đợi khối kế tiếp (tối đa khoảng 2 giây) rồi mới gửi `createDistribution`.
- Snapshot cũ hơn khoảng 512 khối (khoảng 17 phút) thì Besu không còn trạng thái để `eth_call`, nên `snapshot_check` = `"events"` (chỉ replay log `Transfer`); snapshot gần thì là `"events+eth_call"`.

### Chạy trên Besu (WSL), lab Besu đã có từ trước

Không cần `demo-reset`: `demo-up` thấy `deployments/besu.json` chưa có `DividendDistributor` thì chỉ deploy thêm hợp đồng này (dùng lại MockUSDC và IdentityRegistry cũ), còn `alembic upgrade head` thêm migration 0007. Tài sản, KYC và số dư cũ giữ nguyên.

```bash
cd ~/ttcs-rwa-week1
make demo-down                      # dừng API/web đang chạy code cũ (dữ liệu Besu được giữ)
git fetch origin && git checkout feat/dividend-merkle
source .venv/bin/activate
CHAIN=besu make demo-up             # in "==> deploy DividendDistributor (Merkle dividend claims)" lần đầu
curl -s http://127.0.0.1:8000/config | jq '{chain, chain_id, dd: .contracts.DividendDistributor}'
bash scripts/dividend-merkle-demo.sh                 # hoặc ASSET_ID=<id tài sản có nhà đầu tư giữ token>
CLAIM_SECONDS=3600 bash scripts/dividend-merkle-demo.sh   # muốn demo thu hồi: đợi qua deadline rồi gọi reclaim
```

Muốn xem tấn công snapshot ngay trên lab: chuyển thêm token cho B, rồi gọi bước 1 hai lần, một lần với `&snapshot_block=<khối trước khi chuyển>` và một lần không có. Phần của B khác nhau.

Trên giao diện:
- **Issuer**: vào trang Cổ tức, chọn "Cách chia: Merkle", rồi "Xem trước phân bổ" và "Tạo đợt chia Merkle". Hết hạn thì có nút "Thu hồi phần dư".
- **Nhà đầu tư**: trang Cổ tức có ô "Chờ nhận" và nút **"Nhận cổ tức"**.

## 8. Kiểm thử

- **Foundry** `contracts/test/DividendDistributor.t.sol`, 22 test, đều đọc proof sinh từ Python:
  - tạo đợt: nạp tiền và phát sự kiện (82), người lạ và admin không tạo được (104, 110), tham số sai (117), thiếu allowance (138);
  - claim: hợp lệ (148), relayer gọi hộ (160), claim hai lần (168), proof sai 4 kiểu (177), `verifyClaim` (195), mất KYC rồi KYC lại (201), đóng băng rồi gỡ (215), quá hạn, đúng hạn thì vẫn nhận được (228), đợt không tồn tại (237);
  - làm tròn: `sum == total` (242);
  - cô lập giữa các đợt (261, 274);
  - thu hồi sau hạn (286, 314);
  - gas (332, 342).
- **Python** `backend/tests/test_dividend_merkle_unit.py`, 21 test:
  - cây giống OpenZeppelin JS (39);
  - fixture mà Foundry dùng được sinh lại y hệt (51), nghĩa là Python và Solidity không thể lệch nhau mà không có bên nào báo lỗi;
  - proof đúng và sai (58);
  - làm tròn (97–119), snapshot (157–191);
  - ghi nhận claim từ sự kiện, idempotent (282), deploy lại hợp đồng mà đợt cũ vẫn dùng được (297), API `/mine`, `/proof`, `/tree`, phân quyền (268–340).
- **Live** `backend/tests/test_dividend_merkle_live.py`: toàn bộ luồng trên chain thật, kể cả claim bằng giao dịch tự ký ngoài backend và thu hồi sau hạn (Anvil).
- Sinh lại fixture khi đổi thuật toán: `cd backend && python ../scripts/gen_dividend_fixture.py`.

## 9. Năm câu thầy hay hỏi và câu trả lời mẫu

**Câu 1. Tại sao không lưu cả danh sách nhà đầu tư và số tiền lên chain, mà chỉ lưu Merkle root?**

Lưu danh sách tốn một slot storage (khoảng 20.000 gas) cho mỗi người, và phải ghi trong một hoặc nhiều giao dịch. Với N lớn có thể vượt giới hạn gas của khối. Merkle root chỉ là 32 byte (`Distribution.merkleRoot`, `DividendDistributor.sol` dòng 42) nhưng **cam kết** (commit) toàn bộ danh sách: đổi bất kỳ ví hay số tiền nào thì root đổi. Khi claim, người dùng tự mang theo dữ liệu của mình (ví, số tiền, log2(N) hash), và hợp đồng tính lại root để so (dòng 131–132). Chi phí lưu trữ là O(1), chi phí kiểm tra là O(log N).

**Câu 2. Backend tính cây. Nếu backend tính sai hoặc gian lận thì sao? Ai đảm bảo root đúng?**

Hợp đồng không tự kiểm được root có khớp số dư hay không, vì EVM không đọc được số dư của khối cũ. Bù lại, mọi thứ đều **kiểm chứng công khai được**:
- Sự kiện `DistributionCreated` ghi root, `snapshotBlock` và tổng tiền.
- Log `Transfer` của token là công khai.
- Cây đầy đủ được công bố ở `GET /dividends/{id}/tree`.

Bất kỳ ai cũng replay được số dư tại khối đó (đúng như `holders.py` làm), chia lại và so root. Ngoài ra hợp đồng còn giới hạn thiệt hại: root sai cũng không rút được quá `total` của chính đợt đó (dòng 134), và không chạm được tiền của đợt khác. Hướng phát triển để bỏ hẳn bước "tin" này: dùng checkpoint số dư on-chain (`ERC20Votes` / `Checkpoints` của OpenZeppelin) để hợp đồng tự đọc `balanceOfAt(snapshot)`, hoặc bắt buộc multisig duyệt root (cải tiến số 2).

**Câu 3. Làm sao chống một người nhận hai lần, hoặc dùng proof của người khác?**

- **Hai lần**: cờ `_claimed[id][account]` được kiểm ở dòng 127 và đặt ở dòng 136, **trước khi chuyển tiền**, theo mẫu checks–effects–interactions, cộng `nonReentrant`.
- **Proof của người khác**: lá chứa chính `account`, nên đổi ví thì lá đổi, root không khớp, và hợp đồng revert `InvalidProof`. Ai gửi giao dịch cũng không quan trọng, vì tiền luôn chuyển tới `account` trong lá (dòng 138).
- **Nhận hai lần bằng cách chuyển token sang ví khác**: không được, vì quyền nhận đã chốt theo snapshot, mỗi ví một lá.

Test tương ứng: `test_doubleClaimReverts`, `test_badProofReverts`, `test_relayerClaimStillPaysAccount`.

**Câu 4. Snapshot dùng để làm gì? Nếu em mua token ngay trước khi chia thì có nhận được không?**

Snapshot là khối S chốt quyền nhận, tương tự "ngày đăng ký cuối cùng" khi chốt danh sách cổ đông. Mua trước S thì có quyền (đúng luật, vì đã là người nắm giữ). Mua sau S thì không. Bán sau S vẫn giữ quyền nhận. Hợp đồng bắt buộc S là khối đã qua (dòng 101). Issuer công bố trước khối S, nên kẻ "mua chụp" không thể mua sau khi biết tin mà vẫn hưởng. Cách cũ lấy số dư ngay lúc bấm chia, nên ai mua kịp trước giao dịch chia đều được hưởng.

Số dư tại S lấy bằng replay sự kiện `Transfer` vì log không bao giờ bị xóa, còn trạng thái lịch sử thì Besu Bonsai chỉ giữ khoảng 512 khối gần nhất. Nếu node còn trạng thái thì đối chiếu thêm `balanceOf` tại S, lệch là dừng.

**Câu 5. Ví bị đóng băng hay mất KYC thì cổ tức đi đâu? Tiền không ai nhận thì sao?**

Ví bị đóng băng hay mất KYC **vẫn có phần** trong cây, nhưng hợp đồng chặn claim (dòng 128–129: `isVerified` của IdentityRegistry, `isFrozen` của chính tài sản). Đây là "tạm giữ" chứ không phải "tịch thu", đúng tinh thần ERC-3643: Compliance gỡ chặn thì nhận lại được bằng đúng proof cũ. Hết `deadline` (tối thiểu 1 giờ, tối đa 10 năm; mặc định 30 ngày) thì issuer gọi `reclaim` (dòng 143–156) để lấy lại phần chưa ai nhận. Tiền luôn về ví đã nạp, chỉ thu hồi được một lần, và sau hạn thì không ai claim được nữa. Cách cũ loại hẳn những ví này và chia phần của họ cho người khác.

**Câu hỏi thêm: pull tốn tổng gas nhiều hơn, vậy lợi ở đâu?**

Thừa nhận là đúng: mỗi lần claim khoảng 108 nghìn gas, so với khoảng 34–51 nghìn của một lần transfer. Nhưng chi phí của issuer giảm từ O(N) xuống O(1) (khoảng 188 nghìn cho mọi N), không có đợt chia dở dang, không phải tin backend, và người nhận tự trả phần của mình. Cải tiến có thể làm: dùng `BitMaps` (đánh chỉ số cho lá) để 256 người dùng chung một slot cờ, giảm chi phí ghi cờ từ khoảng 22 nghìn xuống khoảng 5 nghìn cho phần lớn người claim. Việc này nằm trong hướng tối ưu gas (cải tiến số 5).

## 10. Hạn chế và hướng phát triển

- Root do backend tính (xem câu 2). Có thể thêm checkpoint on-chain, công bố cây lên IPFS, hoặc bắt multisig duyệt.
- Eligibility (loại ví issuer hay hợp đồng) xét theo vai trò **hiện tại** chứ không phải tại S.
- Trên Besu không tua được thời gian, nên phần thu hồi của test live tự động chỉ chạy trên Anvil (trên Besu đã kiểm tay với hạn 1 giờ). Phần này đã có test Foundry đầy đủ.
- Nếu deploy lại `DividendDistributor` (địa chỉ mới), các đợt cũ vẫn claim/thu hồi được trên hợp đồng cũ vì backend dùng `distributor_address` lưu theo từng đợt (`_distributor(d)` trong `dividends.py`), và indexer theo dõi cả hợp đồng cũ (`dividend_distributor_addresses` trong `aml/indexer.py`).
- Lần đầu `sync` trên chain dài sẽ quét log theo từng đoạn 2.000 khối, bắt đầu từ khối của đợt chia đầu tiên.
