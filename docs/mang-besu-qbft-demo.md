# Demo mạng Besu QBFT: chịu lỗi, bỏ phiếu validator, trình duyệt khối

Lab đã có sẵn mạng Hyperledger Besu riêng 4 validator (chainId 2026, đồng thuận QBFT, RPC `127.0.0.1:8546`)
và toàn bộ hợp đồng chạy được trên đó. Tài liệu này bổ sung phần **chứng minh tính chất của mạng** cho
buổi bảo vệ:

1. Tắt 1 trong 4 validator mạng vẫn ra khối và giao dịch của dự án vẫn được xác nhận; tắt 2 thì mạng dừng;
   bật lại thì mạng chạy tiếp và node bị tắt tự bắt kịp.
2. Thêm/bớt validator bằng phiếu của chính các validator (`qbft_proposeValidatorVote`).
3. Xem giao dịch và mã nguồn hợp đồng trên Blockscout.
4. Theo dõi trực tiếp trên giao diện: trang **Mạng** (`/dashboard/network`).

> Khóa node trong `besu/nodes/` (kể cả `validator5`) là khóa DEV công khai, chỉ dùng cho lab.

## 1. QBFT trong 2 phút

| Khái niệm | Ở lab này |
|---|---|
| **n** – số validator | 4 (`validator1..4`, ghi trong `extraData` của `besu/genesis.json`) |
| **f** – số node lỗi chịu được | `f = floor((n − 1) / 3)` → n = 4 cho f = 1 |
| **quorum** – số chữ ký commit cần để chốt 1 khối | `ceil(2n / 3)` → n = 4 cần 3 |
| **block period** | `blockperiodseconds = 2`: mỗi 2 giây một khối, kể cả khối rỗng |
| **round timeout** | `requesttimeoutseconds = 4`: proposer không gửi khối trong 4 s thì đổi round; mỗi round sau chờ gấp đôi (4, 8, 16, 32 s…) |
| **proposer** | xoay vòng (round-robin) theo danh sách validator; đổi round thì đổi proposer |
| **finality** | ngay lập tức: khối đã đủ quorum chữ ký thì không bao giờ bị đảo (không có fork như PoW) |
| **thêm/bớt validator** | phiếu ghi trong header khối; hơn 50% validator đồng ý thì tập validator đổi |

| n | f | quorum | Ghi chú |
|---|---|---|---|
| 4 | 1 | 3 | cấu hình lab |
| 5 | 1 | 4 | thêm 1 node **không** tăng khả năng chịu lỗi, chỉ tăng quorum |
| 6 | 1 | 4 | |
| 7 | 2 | 5 | phải có 3f + 1 = 7 node mới chịu được 2 node lỗi |

Vì sao `3f + 1`: trong f node lỗi có thể có node *gian lận* (ký hai khối khác nhau). Hai nhóm quorum bất kỳ
luôn giao nhau ít nhất `f + 1` node, nên chắc chắn có ít nhất một node trung thực nằm ở cả hai nhóm và hai khối
mâu thuẫn không thể cùng được chốt. Đổi lại, khi số node còn sống ít hơn quorum, mạng **dừng** chứ không chia
nhánh (ưu tiên tính nhất quán hơn tính sẵn sàng).

## 2. Những gì đã thêm

| Thành phần | Mô tả |
|---|---|
| RPC từng node | Mỗi node mở RPC riêng trên localhost: validator1 `8546`, validator2 `8547`, validator3 `8548`, validator4 `8549`, validator5 `8550` (Docker và native). API bổ sung `TRACE,DEBUG` cho Blockscout. |
| Node thứ 5 | `besu/nodes/validator5/` + service `validator5` trong profile `validator5` (không chạy mặc định). |
| `make besu-status` | Ảnh chụp nhanh: độ cao và peer của từng node, tập validator, khối mới nhất. |
| `make besu-fault-demo` | Demo chịu lỗi (mục 4). |
| `make besu-validator-vote` | Demo bỏ phiếu thêm/bớt validator (mục 5). |
| `make blockscout-up / -verify / -down` | Trình duyệt khối Blockscout + xác minh mã nguồn (mục 6). |
| Trang **Mạng** | `GET /system/network` + `/dashboard/network`, chỉ đọc, mọi vai trò (mục 7). |

## 3. Chạy trên Docker/WSL (cách chính)

```bash
cd ~/ttcs-rwa-week1
git pull                                       # lấy nhánh/PR này
# Cấu hình node đổi (mở RPC từng node, thêm TRACE/DEBUG): tạo lại container, dữ liệu chain trong volume vẫn giữ.
docker compose -f besu/docker-compose.yml up -d
make demo-up CHAIN=besu                        # mạng + hợp đồng + API + web (bỏ qua deploy nếu đã có)

make besu-status                               # 4 node, cùng độ cao, mỗi node 3 peer
make besu-fault-demo                           # ~2 phút
make besu-validator-vote                       # ~1 phút
```

Trong lúc chạy demo, mở `http://127.0.0.1:3000/dashboard/network` (tự làm mới 3 giây/lần) để giảng viên thấy
node chuyển "Tắt", trạng thái "Thiếu node, vẫn ra khối" / "Dừng ra khối" và các khối cách nhau 6 giây khi tới lượt
node vắng mặt làm proposer.

Có thể tự tắt/bật bằng tay để trả lời câu hỏi tại chỗ:

```bash
docker stop ttcs-besu-validator4     # mạng vẫn chạy
docker stop ttcs-besu-validator3     # mạng dừng
docker start ttcs-besu-validator3 ttcs-besu-validator4
```

Không tắt `validator1`: backend, `cast` và Blockscout đều nói chuyện với nó (xem mục Giới hạn).

Biến tùy chọn: `OBSERVE_SECS` (12), `HALT_SECS` (14), `RECOVER_SECS` (90), `TOKEN=0x…` cho fault demo;
`KEEP_NODE5=1`, `METRIC_SECS` (16) cho demo bỏ phiếu; `BESU_RPC_PORT_2..5` nếu trùng cổng.

## 4. Demo chịu lỗi — `scripts/besu-fault-demo.sh`

Các bước: (1) quan sát 4/4 node; (2) tắt validator4, quan sát, rồi gửi **giao dịch dự án**: chuyển 1 AssetToken
từ investorA sang investorB (cả hai đã KYC, token kiểm tra luật ERC-3643 trong `_update`); (3) tắt thêm
validator3, gửi thêm 1 giao dịch, quan sát; (4) bật lại validator3, chờ khối mới và giao dịch đang chờ;
(5) bật validator4, chờ nó bắt kịp. Nếu script bị ngắt giữa chừng, `trap` bật lại các node đã tắt.

Kết quả chạy thật trên box (native, 06/12/2026, giờ Việt Nam), rút gọn:

```text
[08:31:51] Validator tại khối latest: n=4  →  chịu được f=1 node lỗi, quorum (số chữ ký cần cho 1 khối) = 3
===== 1. Đủ 4/4 validator: quan sát 12s =====
[08:32:04] khối mới nhất #417   (v1=#417  v2=#417  v3=#417  v4=#417  )
[08:32:04] → 7 khối mới trong 13.0s (#410 → #417), trung bình 1.9s/khối
===== 2. Tắt validator4 (còn 3/4, quorum = 3 → vẫn đủ) =====
[08:32:13] khối mới nhất #419   (v1=#419  v2=#419  v3=#419  v4=tắt  )
[08:32:20] → 4 khối mới trong 12.9s (#418 → #422), trung bình 3.2s/khối
[08:32:24] ✓ Thành công sau 4.2s: tx 0x6650fa21…c572 ở khối #423, gas 139654
[08:32:24]   số dư investorB: 1 → 2 token
===== 3. Tắt thêm validator3 (còn 2/4 < quorum 3 → không đủ chữ ký) =====
[08:32:27] Gửi thêm 1 giao dịch chuyển token: 0x5c3428f5…ecc6 (vào txpool của validator1)
[08:32:41] khối mới nhất #423   (v1=#423  v2=#423  v3=tắt  v4=tắt  )
[08:32:41] → KHÔNG có khối mới trong 14.9s (đứng ở #423)
[08:32:42] Giao dịch 0x5c3428f5…: CHƯA được ghi (đang chờ trong txpool, không mất)
===== 4. Bật lại validator3 (3/4 → đủ quorum) =====
[08:33:14] ✓ Mạng ra khối lại sau 32.5s kể từ lúc bật validator3: #423 → #424
[08:33:14] ✓ Giao dịch chờ 0x5c3428f5… đã vào khối #424 (status 1)
===== 5. Bật lại validator4 và chờ nó bắt kịp =====
[08:33:23] ✓ validator4 bắt kịp sau 8.8s: v1=#427  v2=#427  v3=#427  v4=#427
[08:33:36] → 6 khối mới trong 13.1s (#427 → #433), trung bình 2.2s/khối
```

Đọc kết quả:

- **1 node tắt**: khối chậm từ ~2 s xuống ~3,2 s trung bình, vì mỗi lần tới lượt validator4 làm proposer các node
  còn lại phải chờ hết round 0 (4 s) rồi mới đổi proposer (trên trang Mạng thấy khối cách khối trước 6 giây).
- **2 node tắt**: độ cao đứng yên; giao dịch gửi lúc này không bị từ chối mà nằm chờ trong txpool.
- **Phục hồi** sau khi dừng 15 s mất ~30 s: các node còn sống đã leo lên round cao hơn (thời gian chờ nhân đôi),
  node vừa bật phải theo kịp round đó.

**Phát hiện khi phát triển (đáng kể cho giảng viên):** một lần mạng bị để dừng ~17 phút, các node còn sống đã ở
round 7–8 (bộ đếm 512–1024 giây) còn node vừa bật bắt đầu từ round 0; Besu không nhảy round theo tin nhắn của
node khác nên mạng chưa chạy lại sau nhiều phút dù đủ 4 node. Khởi động lại cả 4 node (mọi node về round 0
cùng lúc) thì mạng ra khối lại sau 22 s. Giao dịch đang chờ bị mất vì txpool chỉ nằm trong RAM của validator1.
Script vì vậy có bước dự phòng: sau `RECOVER_SECS` giây chưa có khối thì khởi động lại validator1 và validator2.

## 5. Demo bỏ phiếu validator — `scripts/besu-validator-vote.sh`

Bật `validator5` như full node thường (đồng bộ khối nhưng không được ký), 3/4 validator gọi
`qbft_proposeValidatorVote(addr5, true)`, so sánh `qbft_getValidatorsByBlockNumber` trước/sau, xem validator5 đề
xuất khối qua `qbft_getSignerMetrics`, rồi 3/5 validator bỏ phiếu loại và tắt node5. Sau khi tập validator đổi,
script gọi `qbft_discardValidatorVote` vì Besu **giữ phiếu đang treo** cho tới khi xóa (nếu không, các validator đó
sẽ tiếp tục bỏ phiếu ở các khối sau).

Kết quả chạy thật trên box (native, 06/12/2026), rút gọn:

```text
===== 1. Bật node thứ 5 (0x95ad7e3e644755106206bf835595a848b167fb98) như full node thường =====
[08:34:35] node5 đã đồng bộ: v1=#463  v2=#463  v3=#463  v4=#463  v5=#463
===== 2. Bỏ phiếu THÊM validator5 (cần > 50% của 4 validator = 3 phiếu) =====
[08:34:35]   validator1 (0x474b…3dda) bỏ phiếu THÊM validator5 → True
[08:34:35]   validator2 (0x4eb8…0555) bỏ phiếu THÊM validator5 → True
[08:34:35]   validator3 (0xbf98…f34f) bỏ phiếu THÊM validator5 → True
[08:34:46] ✓ validator5 vào tập validator sau 10.6s, có hiệu lực từ khối #468 (khối #467 vẫn là 4 validator)
[08:34:46] Validator tại khối 468: n=5  →  chịu được f=1 node lỗi, quorum (số chữ ký cần cho 1 khối) = 4
[08:35:02] Thống kê đề xuất khối từ #468 tới nay (qbft_getSignerMetrics):
           - validator2  đề xuất   2 khối, khối gần nhất #475
           - validator5  đề xuất   1 khối, khối gần nhất #471
           - validator1  đề xuất   2 khối, khối gần nhất #474
           - validator4  đề xuất   2 khối, khối gần nhất #473
           - validator3  đề xuất   1 khối, khối gần nhất #472
===== 3. Bỏ phiếu LOẠI validator5 (cần > 50% của 5 validator = 3 phiếu) =====
[08:35:12] ✓ validator5 bị loại sau 9.7s, có hiệu lực từ khối #481
[08:35:12] Validator tại khối 481: n=4  →  chịu được f=1 node lỗi, quorum (số chữ ký cần cho 1 khối) = 3
```

Ý nghĩa ngưỡng: từ n = 4 lên n = 5, f vẫn là 1 còn quorum tăng từ 3 lên 4, tức là thêm validator để "an toàn hơn"
mà không đủ 3f + 1 thì chỉ làm mạng cần nhiều chữ ký hơn. Muốn chịu được 2 node lỗi phải có 7 validator.

## 6. Blockscout — `besu/blockscout/`

`docker-compose.yml` riêng (project `ttcs-blockscout`) gồm Postgres 17, backend Blockscout
8.1.2 (`ETHEREUM_JSONRPC_VARIANT=besu`, đọc `http://172.28.0.11:8545` qua mạng docker `ttcs-besu_besu`),
smart-contract-verifier `v1.11.2`, frontend `v2.3.0` và nginx ở `http://localhost:4000`.

```bash
make besu-up                  # (hoặc make demo-up CHAIN=besu) — Besu phải chạy bằng Docker
make blockscout-up            # lần đầu kéo image vài GB, chờ in "Blockscout đã chạy"
make blockscout-verify        # xác minh 14 hợp đồng trong deployments/besu.json + mọi AssetToken của AssetFactory
# mở http://localhost:4000 → tìm địa chỉ trong deployments/besu.json hoặc tx hash từ demo
make blockscout-down          # BLOCKSCOUT_WIPE=1 make blockscout-down để xóa DB index
```

- Image được ghim tag (không `:latest`): backend `8.1.2`, frontend `v2.3.0`, verifier `v1.11.2`.
  Đổi bằng `BLOCKSCOUT_TAG`, `BLOCKSCOUT_FRONTEND_TAG`, `SC_VERIFIER_TAG`. Tag `latest` trên GHCR từng trỏ
  backend 9.0.2, indexer `ContractCode` lỗi với Besu (`CaseClauseError`), nhiều địa chỉ không được đánh
  dấu là hợp đồng nên `make blockscout-verify` thất bại. Script xác minh chờ Blockscout index `is_contract`
  rồi mới gửi, và thử lại khi API trả `status=1, message=OK` rỗng.
  AssetToken do `AssetFactory.createAsset` tạo (internal CREATE) thường không có
  trong API `getcontractcreation` của Blockscout, nên script mã hóa constructor
  từ trường công khai của token và sự kiện `RoleGranted` thay vì `--guess-constructor-args`.

- Kết nối Postgres lab không dùng SSL: `ECTO_USE_SSL=false` và `DATABASE_URL=...?ssl=false` (thiếu hai
  giá trị này thì backend 8/9 crash-loop `Postgrex.Error: ssl not available`). Verifier cần
  `SMART_CONTRACT_VERIFIER__COMPILERS__EXECUTION__TYPE=native`.
- Besu lưu state kiểu Bonsai (không phải archive): đã tắt hỏi số dư ở khối cũ; nếu log backend báo lỗi `trace_*`
  ở khối cũ, chạy lại với `BLOCKSCOUT_NO_INTERNAL_TX=true make blockscout-up`.
- Xác minh thủ công: `JSON_ONLY=1 bash scripts/blockscout-verify.sh` xuất standard-json-input vào
  `deployments/verify/`, rồi trên Blockscout chọn Contract → *Verify & publish* → *Solidity (Standard JSON input)*,
  compiler `0.8.24`, optimizer 200 runs.
- Nginx dùng resolver DNS của Docker (`127.0.0.11`) để không giữ IP cũ của backend/frontend khi container
  được tạo lại (tránh 502 trên `/api`).

Lần đầu chạy trên WSL nên xem `bash scripts/blockscout.sh logs` nếu trang không lên.

Không thêm explorer thay thế: trang **Mạng** đã cho xem khối, proposer và trạng thái node; Otterscan cần Erigon
nên không hợp với Besu.

## 7. Trang Mạng

`GET /system/network` (mọi vai trò đã đăng nhập, chỉ đọc) gọi JSON-RPC trực tiếp với timeout ~1 s:
`eth_getBlockByNumber`, `net_peerCount`, `qbft_getValidatorsByBlockNumber`, `qbft_getSignerMetrics` (100 khối),
và `eth_blockNumber` / `net_peerCount` tới RPC từng node (`BESU_NODE_RPC_URLS`, mặc định `8546…8550`).

Trạng thái: **Đang ra khối**; **Thiếu node, vẫn ra khối** (số validator sống < n nhưng ≥ quorum); **Dừng ra khối**
(sống < quorum, hoặc khối mới nhất cũ hơn max(15 s, 6 × block period)); **Mất kết nối RPC**. Trên Anvil trang chỉ
hiện độ cao và khối gần đây. Ảnh: tắt validator4 → "3/4 validator đang chạy, vẫn đủ quorum 3. Mất thêm 1 validator
nữa thì mạng dừng.", cột "Cách khối trước" tô màu các khối 6 giây.

## 8. Chạy native (không Docker)

```bash
export JAVA_HOME=/đường/dẫn/jre-25 BESU_MODE=native BESU_BIN=/đường/dẫn/besu-26.11.0/bin/besu
bash scripts/besu-up.sh            # 4 tiến trình besu, dữ liệu ở scripts/.run/besu/
CHAIN=besu bash scripts/demo-up.sh
bash scripts/besu-status.sh
bash scripts/besu-fault-demo.sh
bash scripts/besu-validator-vote.sh
```

Native tắt/bật node bằng SIGTERM rồi chạy lại đúng tham số; Blockscout không có ở chế độ này.

## 9. Giới hạn

- **Cùng một máy**: 4–5 node chạy trên một máy (container hoặc tiến trình), độ trễ mạng gần 0, tắt node là tắt
  tiến trình. Đây là mô phỏng chức năng của đồng thuận, không phải mạng phân tán thật (không có mất gói, phân vùng
  mạng hay node ở các tổ chức khác nhau).
- **validator1 là điểm vào duy nhất của ứng dụng**: chỉ nó được backend/cast/Blockscout gọi, nên demo không tắt
  nó. Mạng vẫn chịu được mất validator1 (đồng thuận không phụ thuộc node nào), nhưng app sẽ mất kết nối; bản thật
  cần RPC qua load balancer tới nhiều node.
- **Bootnode**: các node tìm nhau qua validator1; native ban đầu chỉ peer với validator1 rồi dần thấy nhau.
  Bản Docker ghim `--nat-method=NONE` và `--p2p-host` theo IP tĩnh `172.28.0.11`–`.15` (trùng `ipv4_address`),
  để Besu không quảng bá `127.0.0.1` hoặc địa chỉ NAT của máy host — nếu không, `net_peerCount` có thể ở 0
  dù RPC vẫn trả lời.
- **Container không nói chuyện được (hiếm):** trên một số VM/lab, `iptables-legacy` vẫn ở policy FORWARD
  `DROP` trong khi Docker mới ghi rule vào nftables. Triệu chứng giống trên (RPC được, peer = 0, TCP
  giữa container treo). Kiểm tra `sudo iptables-legacy -L FORWARD -n`; nếu policy là DROP, tạm đặt
  `ACCEPT` hoặc thêm rule chấp nhận `br-+` ↔ `br-+`. Docker Desktop / WSL thông thường không cần bước này.
- **Phục hồi sau khi dừng lâu chậm** (round timeout nhân đôi, Besu không nhảy round), và **txpool chỉ trong RAM**
  (khởi động lại node giữ giao dịch thì giao dịch chờ mất; ví phải gửi lại).
- **Bonsai, không archive**: không truy vấn state cũ quá ~512 khối (ảnh hưởng Blockscout như mục 6).
- **Khóa node công khai**, `min-gas-price=0`, RPC mở `TRACE,DEBUG` trên localhost — chỉ hợp cho lab.

## 10. Câu hỏi giảng viên có thể hỏi

1. **Vì sao 4 node chỉ chịu được 1 node lỗi?** QBFT cần `n ≥ 3f + 1` để hai nhóm quorum `ceil(2n/3)` luôn giao nhau ở
   ít nhất một node trung thực. n = 4 → f = 1, quorum = 3. Demo: tắt 1 node vẫn chạy, tắt 2 dừng.
2. **Sao mạng dừng chứ không chạy tiếp với 2 node?** QBFT chọn nhất quán thay vì sẵn sàng: thiếu quorum thì không
   chốt khối, nhờ vậy không bao giờ có hai nhánh và khối đã chốt là cuối cùng (finality tức thì). Với tài sản thật
   (quyền sở hữu bất động sản), dừng vài phút an toàn hơn nhiều so với một giao dịch bị đảo.
3. **Thêm validator thứ 5 có làm mạng an toàn hơn không?** Không về số lỗi chịu được: n = 5 vẫn f = 1, còn quorum
   tăng lên 4. Phải lên 7 validator mới chịu được 2 lỗi. Demo bỏ phiếu cho thấy đúng bảng n/f/quorum.
4. **Ai được thêm node vào mạng?** Chỉ đa số (> 50%) validator hiện tại, bằng phiếu ghi vào header khối; lịch sử tập
   validator kiểm lại được ở mọi khối (`qbft_getValidatorsByBlockNumber`). Đây là lý do chọn mạng permissioned
   QBFT cho tài sản thực: biết rõ ai vận hành node (ngân hàng, sở tài nguyên, công chứng…).
5. **Khi một node vắng, giao dịch của người dùng có bị ảnh hưởng?** Vẫn được xác nhận (demo: chuyển AssetToken
   ở khối #423 khi validator4 tắt), chỉ chậm hơn khi tới lượt node vắng làm proposer (chờ round timeout 4 s).
   Khi mạng dừng, giao dịch nằm chờ trong txpool và được ghi ngay khi đủ quorum (khối #424).

## 11. File liên quan

| File | Nội dung |
|---|---|
| `besu/docker-compose.yml` | 4 validator + `validator5` (profile), RPC từng node trên localhost |
| `besu/nodes/validator5/` | khóa dev của node thứ 5 |
| `besu/blockscout/docker-compose.yml`, `besu/blockscout/proxy/` | Blockscout + verifier + nginx |
| `scripts/besu-lib.sh` | `node_rpc_url`, `node_block`, `node_stop`, `node_start` (Docker/native) |
| `scripts/besu-net-common.sh` | in log có giờ, tập validator, n/f/quorum |
| `scripts/besu-status.sh`, `scripts/besu-fault-demo.sh`, `scripts/besu-validator-vote.sh` | các demo |
| `scripts/blockscout.sh`, `scripts/blockscout-verify.sh` | bật/tắt Blockscout, xác minh hợp đồng |
| `backend/app/services/network.py`, `backend/app/api/system.py` | `GET /system/network` |
| `backend/tests/test_network_unit.py` | 10 test: n/f/quorum, node tắt, dừng, Anvil, quyền |
| `frontend/src/app/dashboard/network/page.tsx` | trang Mạng |
