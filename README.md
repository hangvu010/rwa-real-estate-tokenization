# ttcs-RWA — Lab tuần 1–4 (Anvil hoặc Besu QBFT + Kubo local)

Monorepo token hóa **bất động sản** cho đồ án sinh viên. Mọi thứ chạy trên máy nhóm: chuỗi giả lập (Anvil, sau này có thể đổi Besu) và IPFS local. Không MetaMask, không Sepolia, không Pinata.

**Tuần 1 (đã có trên main):**
- `contracts/` Foundry: `IdentityRegistry` + `AssetFactory` → `AssetToken` ERC-20 (KYC trong `_update`, revert `NotVerified` / `AccountFrozen`)
- `backend/` FastAPI + web3.py + SQLAlchemy/Alembic (SQLite): KYC, tạo asset, mint, transfer — **ký server-side** bằng lab keys
- `frontend/` login lab + dashboard
- `make demo-up` giữ state Anvil (`--state`) và bỏ qua deploy nếu contract đã có code

**Tuần 2 (nhánh này):**
- `Marketplace` — sổ lệnh giá cố định: niêm yết, mua một phần hoặc toàn bộ, hủy. Thanh toán atomic token ↔ MockUSDC
- `PrimarySale` — một hợp đồng cho mọi tài sản; issuer mở bán, investor mua bằng mUSDC (có faucet)
- Hồ sơ BĐS trên **Kubo local** (`127.0.0.1:5001`). CID + sha256 ghi trên `AssetToken`. API/UI hiện Đã khớp / Không khớp
- Bảng mới: `property_documents`, `primary_sales`, `market_listings` (Alembic `0002`)

**Còn ngoài phạm vi:** Besu QBFT, ví trình duyệt, mạng công cộng, đấu giá / khớp lệnh liên tục, KYC thật, USDC thật.

---

## Cài đặt (WSL)

Cần Foundry (`forge`, `anvil`, `cast`), Node.js, và một virtualenv Python.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && cd ..
bash scripts/install-kubo.sh
```

`scripts/install-kubo.sh` tải Kubo **v0.32.1** (binary Linux/macOS) vào `scripts/.run/bin/ipfs`. Không dùng Docker — daemon local ổn định hơn trên WSL. API chỉ lắng nghe `127.0.0.1:5001`, repo nằm ở `scripts/.run/ipfs`, chạy `--offline` (không bootstrap ra mạng IPFS công cộng).

Nếu nâng từ state tuần 1 (Marketplace còn là stub), xóa chain cũ trước:

```bash
make demo-reset
```

`demo-reset` xóa `anvil-state.json`, `backend/data/lab.db`, `deployments/local.json`, `contracts/broadcast`, và repo IPFS. Binary Kubo trong `scripts/.run/bin` được giữ.

---

## Chạy local

```bash
cp .env.example .env
make demo-up
```

| Thành phần | URL |
|---|---|
| Anvil RPC | http://127.0.0.1:8545 (Besu: http://127.0.0.1:8546, xem mục Besu QBFT) |
| IPFS API | http://127.0.0.1:5001 |
| API health | http://127.0.0.1:8000/health (`ipfs: true` khi daemon sống) |
| Web login | http://127.0.0.1:3000/login |

`make demo-down` gửi SIGTERM (không SIGKILL) cho Anvil và Kubo để ghi state. `make demo-up` lần sau nạp lại chain, SQLite, và repo IPFS; bỏ qua deploy nếu `IdentityRegistry` / `AssetFactory` còn code **và** `Marketplace.nextListingId` / `PrimarySale.sales` gọi được. Stub tuần 1 làm `demo-up` dừng và yêu cầu `make demo-reset`.

Nếu daemon IPFS không chạy, upload hồ sơ trả **503** với thông báo cài Kubo — không phải traceback 500. Xem hồ sơ khi node tắt trả trạng thái `unavailable`.

Script dùng `alembic` / `uvicorn` trong `.venv` nếu có. Nếu không thấy `alembic`: `source .venv/bin/activate`.

```bash
cd contracts && forge test -vv
bash scripts/week2-walkthrough.py    # API, cần demo-up đang chạy
```

---

## Tài khoản lab (mnemonic Anvil mặc định)

`test test test test test test test test test test test junk`

| # | Vai trò | Địa chỉ | Đăng nhập UI |
|---|---|---|---|
| 0 | Admin | `0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266` | `admin` / `lab` |
| 1 | Issuer | `0x70997970C51812dc3A010C7d01b50e0d17dc79C8` | `issuer` / `lab` |
| 2 | Compliance | `0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC` | `compliance` / `lab` |
| 3 | InvestorA | `0x90F79bf6EB2c4f870365E785982E1f101E93b906` | `investorA` / `lab` |
| 4 | InvestorB | `0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65` | `investorB` / `lab` |

Private key nằm trong `.env.example` — **chỉ dùng lab**.

---

## Demo trên UI (giao diện theo vai trò)

1. **Tuân thủ** → KYC & whitelist: whitelist `Issuer Lab`, `Investor A` (Investor B tự gửi KYC ở bước 5).
2. **Phát hành** → Tài sản: tạo BĐS. Mở **Hồ sơ** → tải lên PDF/ảnh sổ hồng; nhãn **Đã khớp** khi sha256 metadata trên IPFS trùng `metadataHash` on-chain.
3. **Phát hành** → Mint: mint vào ví phát hành. → Bán sơ cấp: mở bán (số token, giá mUSDC / token). → Chuyển token nếu cần.
4. **Investor A** → Danh mục: **Nhận 10.000 mUSDC** → Sơ cấp: mua → Thị trường: niêm yết.
5. **Investor B** → Danh mục: gửi KYC → **Tuân thủ** duyệt → Investor B nhận mUSDC → Thị trường: mua một phần.
6. **Tuân thủ** → Luật tuân thủ: chọn tài sản, đặt trần sở hữu nước ngoài, số người nắm giữ tối đa, thời gian khóa; đánh dấu quốc tịch nhà đầu tư (khi duyệt KYC / whitelist cũng chọn được Việt Nam / Nước ngoài). Nhà đầu tư vi phạm luật sẽ thấy lý do bị chặn bằng tiếng Việt.
7. **Tuân thủ** → Đóng băng: chọn tài sản, đóng băng / mở băng một ví (ví bị đóng băng chuyển token sẽ báo lỗi).
8. **Quản trị** → Tổng quan: tạm dừng / mở lại token. → Vai trò: cấp / thu hồi quyền Phát hành, Tuân thủ. Quản trị không có số dư, không giao dịch, không whitelist.
9. `make demo-down` rồi `make demo-up`: dữ liệu vẫn còn.

Giá trên API là đơn vị raw: `price_per_token` = mUSDC × 10^6 cho **1 token** (10^18 raw). `amount` = số token × 10^18. UI tự đổi.

---

## Quyết định thiết kế

**Allowance, không escrow.** `AssetToken._update` bắt cả người gửi và người nhận phải KYC và không bị đóng băng. Escrow sẽ chuyển token vào Marketplace, nên chính địa chỉ hợp đồng phải được whitelist (và không bao giờ bị freeze) — nếu không, mọi lệnh revert `NotVerified`. Cách đang dùng: người bán `approve` Marketplace, `buy` gọi `transferFrom(seller, buyer)` và `transferFrom` mUSDC trong **một** giao dịch (`nonReentrant`, cập nhật số lượng còn lại trước khi chuyển token). Tài khoản đóng băng hoặc mất KYC làm lệnh revert; hợp đồng không cần nằm trên whitelist. `PrimarySale` cùng mô hình: issuer approve, `buy` kéo token từ ví issuer.

**CID nằm trên từng AssetToken**, không nằm trên factory. `metadataURI` (`ipfs://<cid>`) và `metadataHash` (sha256 của đúng byte JSON metadata). JSON gồm địa chỉ, diện tích m², loại (`apartment` / `land` / `house`), tình trạng pháp lý, và CID + sha256 từng file. UI so byte IPFS với hash on-chain: `verified` / `mismatch` / `unavailable`. CID là content-addressed nên đổi byte là đổi CID; lệch hash nghĩa là URI và hash on-chain không cùng một nội dung.

---

## API tuần 2 (cộng thêm tuần 1)

Tuần 1 vẫn giữ: `/health`, `/auth/login`, `/kyc/*`, `/assets`, mint, transfer, balance.

- `POST /usdc/faucet` `{amount}` — mint mUSDC vào ví lab đang đăng nhập. `GET /usdc/me`
- `POST /sales` issuer mở bán `{asset_id, amount, price_per_token}`. `GET /sales`. `POST /sales/{asset_id}/buy`. `POST /sales/{asset_id}/close`
- `POST /market/listings`, `GET /market/listings`, `POST /market/listings/{chain_id}/buy`, `POST /market/listings/{chain_id}/cancel`
- `POST /assets/{id}/documents` multipart (issuer). `GET /assets/{id}` gồm khối `verification`. `GET /assets/{id}/documents/{cid}` tải file

Role: issuer tạo tài sản / mở bán / upload; investor (và issuer) mua và niêm yết; chỉ người bán hủy lệnh; chỉ compliance whitelist / đóng băng. Mọi chữ ký vẫn ở server.

---

## Phân tách nhiệm vụ admin / compliance

| Vai trò | Được làm | Bị chặn (API 403 và revert on-chain) |
|---|---|---|
| Admin | cấp / thu hồi vai trò issuer, compliance; tạm dừng / mở lại token; xem tổng quan | KYC, whitelist, đóng băng, chuyển cưỡng bức, mint, mua bán, faucet |
| Compliance | duyệt KYC, whitelist / bỏ whitelist, đóng băng / mở băng, chuyển cưỡng bức | cấp / thu hồi vai trò, tạm dừng, mint, mua bán, faucet |
| Issuer | tạo BĐS, upload hồ sơ, mint, mở bán sơ cấp, chuyển token | quản lý vai trò, KYC, đóng băng |
| Investor | faucet, mua sơ cấp, thị trường, chuyển token, xem hồ sơ | quản lý vai trò, KYC, mint |

On-chain: `SeparatedAccessControl` không cho một ví vừa giữ `DEFAULT_ADMIN_ROLE` vừa giữ vai trò nghiệp vụ (`ISSUER_ROLE`, `COMPLIANCE_ROLE`), nên admin không thể tự cấp quyền compliance để tự whitelist. `COMPLIANCE_ROLE` chỉ nằm ở `IdentityRegistry`; `AssetToken.setFrozen` / `forcedTransfer` hỏi registry, nên admin thu hồi / cấp compliance ở một chỗ là áp dụng cho mọi token.

API mới: `GET /admin/overview`, `GET /admin/roles`, `POST /admin/roles/grant|revoke` `{user_id, role: issuer|compliance}`, `POST /admin/assets/{id}/pause|unpause`; `POST /kyc/unwhitelist/{user_id}`, `GET /kyc/freezes/{asset_id}`, `POST /kyc/freeze` `{asset_id, user_id, frozen}`.

---

## Luật tuân thủ on-chain (BĐS Việt Nam, mô hình giản lược)

Mỗi `AssetToken` tự kiểm tra ba luật trong `_update`, nên mint, bán sơ cấp, thị trường thứ cấp và chuyển token đều đi qua cùng một cổng. Chỉ ví **Tuân thủ** đổi được thông số (`setComplianceRules`, phát sự kiện `ComplianceRulesUpdated`).

| Luật | Mặc định | Lỗi khi vi phạm | Ghi chú |
|---|---|---|---|
| Trần sở hữu của người nước ngoài | 30% tổng cung (`foreignCapBps = 3000`) | `ForeignCapExceeded` | Quốc tịch lưu ở `IdentityRegistry` (`isForeign`), Tuân thủ đặt khi duyệt KYC / whitelist hoặc ở màn Luật tuân thủ |
| Số người nắm giữ tối đa | 50 (`0` = không giới hạn) | `MaxHoldersReached` | Đếm mọi ví có số dư > 0, kể cả ví phát hành; ví về 0 thì giảm |
| Khóa sau mua sơ cấp | 0 giây (không khóa) | `TokensLocked` | Token nhận từ mint hoặc từ ví phát hành (đợt bán sơ cấp) bị khóa trong thời gian này; token mua lại trên thị trường thứ cấp không bị khóa |

**Căn cứ và phần giản lược.** Luật Nhà ở 2023 (Điều 19) cho phép tổ chức, cá nhân nước ngoài sở hữu không quá 30% số căn hộ của một tòa nhà chung cư (và giới hạn số nhà riêng lẻ theo khu vực). Lab coi mỗi token là một phần quyền lợi kinh tế của một tài sản và áp trần 30% lên **tổng cung token** thay vì số căn hộ, bỏ qua giới hạn theo phường / khu vực, thời hạn sở hữu 50 năm và các khu vực hạn chế quốc phòng, an ninh. Số người nắm giữ tối đa và thời gian khóa là luật sản phẩm (kiểu chào bán riêng lẻ), không trích từ một điều luật cụ thể. Đây là mô hình minh họa cho đồ án, không phải tư vấn pháp lý.

**Các trường hợp biên đã chọn:**
- Chỉ giao dịch làm **tăng** tổng sở hữu nước ngoài mới bị kiểm tra trần. Chuyển giữa hai người nước ngoài, hoặc bán lại cho người Việt Nam, luôn được phép.
- Nếu tổng cung giảm (burn) hoặc Tuân thủ đổi quốc tịch làm tài sản vượt trần, trạng thái đó được giữ nguyên; chỉ các giao dịch mua mới của người nước ngoài bị chặn.
- Đổi quốc tịch xong, API gọi `syncForeignStatus` trên mọi token ví đó đang giữ để đếm lại ngay (ai cũng gọi được hàm này; nếu không gọi thì token đếm lại ở giao dịch kế tiếp của ví).
- Hạ số người nắm giữ tối đa xuống dưới số hiện tại chỉ chặn người mới, không ép ai bán.
- Mua thêm sơ cấp khi đang khóa thì cộng dồn số token bị khóa và tính lại hạn khóa cho cả phần đó.
- `forcedTransfer` của Tuân thủ (thu hồi ví mất, theo lệnh tòa…) bỏ qua cả ba luật để thao tác thu hồi luôn chạy được, nhưng vẫn cập nhật đúng số người nắm giữ và tổng sở hữu nước ngoài.

API: `GET /rules` (Tuân thủ, mọi tài sản), `GET /rules/{asset_id}` (mọi người dùng; có thêm khối `mine` gồm số token đang khóa và hạn khóa của ví đăng nhập), `PUT /rules/{asset_id}` `{foreign_cap_bps, max_holders, lockup_seconds}` (Tuân thủ), `POST /kyc/nationality` `{user_id, foreign}`, và tham số `?foreign=true|false` cho `POST /kyc/whitelist/{user_id}` và `POST /kyc/{id}/approve`. `GET /assets/{id}` có thêm khối `rules`. `week2-walkthrough.py` đánh dấu Investor B là người nước ngoài, thử vượt trần, thử chuyển token đang khóa rồi tua đồng hồ Anvil 121 giây (trên Besu: khóa 20 giây và chờ khối thật).

---

## Mạng Besu QBFT riêng (tuần 3)

Ngoài Anvil (một node, đào khối tức thì, có lệnh "gian lận" như tua đồng hồ), lab chạy được trên một **mạng Hyperledger Besu riêng gồm 4 validator, đồng thuận QBFT**. Hợp đồng, backend và giao diện không đổi; chỉ chọn mạng bằng biến `CHAIN`.

### Vì sao QBFT

- **Chốt khối ngay (immediate finality).** QBFT là BFT: một khối chỉ được thêm khi hơn 2/3 validator ký, và đã thêm thì không bị đảo ngược (không có fork / reorg như PoW, PoS). Với chuyển nhượng quyền sở hữu BĐS, "giao dịch đã vào khối" phải đồng nghĩa với "đã chốt", không cần chờ thêm xác nhận.
- **Validator được cấp phép (permissioned).** Chỉ các node có khóa nằm trong danh sách validator mới tạo khối; thêm / bớt validator bằng biểu quyết của chính các validator (`qbft_proposeValidatorVote`). Không có token phí, không ai lạ tham gia đồng thuận.
- **Mô hình liên minh (consortium) phù hợp đề tài.** Trong thực tế, 4 validator có thể là: **ngân hàng** (giữ tiền, giải ngân), **văn phòng đăng ký đất đai / Sở TN&MT** (cơ quan ghi nhận quyền sở hữu), **tổ chức công chứng**, và **đơn vị phát hành / sàn**. Mạng chịu được `f = 1` node lỗi hoặc gian lận trong 4 node (cần `3f + 1`), nên không một bên nào tự sửa được sổ cái.
- **Tương thích EVM.** Cùng bytecode Solidity, cùng JSON-RPC, cùng Foundry / web3.py — chuyển từ Anvil sang không phải sửa hợp đồng.

### Thông số mạng lab

| Mục | Giá trị |
|---|---|
| Image | `hyperledger/besu:26.11.0` (ghim phiên bản, đổi bằng `BESU_VERSION`) |
| Validator | 4 node, `besu/nodes/validator1..4` (khóa **dev công khai, chỉ dùng cho lab**) |
| chainId | `2026` (Anvil là `31337`) |
| Thời gian khối | ~2 giây (`blockperiodseconds: 2`) |
| Phí gas | `zeroBaseFee: true` + `--min-gas-price=0` → giao dịch miễn phí |
| Ví nạp sẵn | 10 ví lab: admin, issuer, compliance, investorA, investorB (#0–#4) và 5 ví cho tài khoản tự đăng ký (#5–#9) — cùng địa chỉ và khóa như Anvil, xem `besu/genesis.json` |
| RPC | chỉ validator1 mở ra máy: `http://127.0.0.1:8546` (đổi bằng `BESU_RPC_PORT`), để Anvil vẫn dùng được 8545 |
| Healthcheck | `/liveness` trên cổng RPC của từng node |
| Deploy / DB | `deployments/besu.json`, `backend/data/lab-besu.db` (tách riêng với Anvil) |

`besu/genesis.json` và các khóa node được sinh bằng `besu operator generate-blockchain-config --config-file=besu/qbftConfigFile.json` rồi commit, để ai clone cũng chạy được ngay một mạng giống hệt. Muốn sinh bộ khóa mới: chạy lại lệnh đó (cần Besu hoặc `docker run hyperledger/besu:26.11.0 operator ...`), chép `genesis.json` và `keys/*/key` vào `besu/`, rồi sửa enode của validator1 trong `besu/docker-compose.yml`.

### Cách chạy (WSL)

Cần **Docker** dùng được từ WSL: Docker Desktop (Settings → Resources → WSL integration → bật cho distro) hoặc `docker-ce` cài trong WSL. Kiểm tra: `docker info` và `docker compose version`. Bốn node dùng khoảng 2 GB RAM (mỗi node `-Xmx512m`).

```bash
make demo-down                 # nếu lab Anvil đang chạy (API / web dùng chung cổng 8000 / 3000)
make demo-up CHAIN=besu        # bật Besu (docker compose), deploy, migrate, seed, API, web
make smoke
CHAIN=besu python scripts/week2-walkthrough.py
make demo-down                 # dừng API / web / IPFS và cả 4 node Besu (giữ dữ liệu chuỗi)
make demo-reset CHAIN=besu     # xóa dữ liệu Besu + lab-besu.db + deployments/besu.json (không đụng lab Anvil)
```

Lệnh riêng cho mạng: `make besu-up`, `make besu-down`, `make besu-reset`, `make besu-logs`. Kiểm tra nhanh:

```bash
curl -s -X POST -H 'content-type: application/json' \
  --data '{"jsonrpc":"2.0","method":"qbft_getValidatorsByBlockNumber","params":["latest"],"id":1}' \
  http://127.0.0.1:8546
```

Không có Docker nhưng có Besu cài sẵn (Java 25+): `BESU_MODE=native BESU_BIN=/đường/dẫn/besu make demo-up CHAIN=besu` chạy 4 tiến trình Besu cục bộ với cùng genesis và khóa (dữ liệu ở `scripts/.run/besu/`).

### Chuyển qua lại giữa hai mạng

- `CHAIN=anvil` (mặc định) hoặc `CHAIN=besu`, truyền vào `make demo-up` / `make demo-reset` hoặc `bash scripts/demo-up.sh`. `demo-down` tự biết lab đang chạy trên mạng nào (`scripts/.run/chain`).
- Mỗi mạng có file deploy và SQLite riêng, nên đổi mạng không làm lẫn địa chỉ hợp đồng; lab Anvil vẫn giữ nguyên trạng thái khi quay lại.
- `demo-up.sh` export cho backend: `LAB_CHAIN`, `CHAIN_RPC_URL`, `CHAIN_ID`, `DEPLOYMENTS_PATH`, `DATABASE_URL`. Backend từ chối ký nếu `CHAIN_ID` khác chainId của RPC. (Script dùng `LAB_CHAIN` thay vì `CHAIN` khi gọi Foundry, vì `cast` / `forge` hiểu biến `CHAIN` là cờ `--chain`.)
- Phí gas: backend tự chọn theo khối mới nhất — base fee 0 (Besu) → giao dịch EIP-1559 phí 0; Anvil → EIP-1559 như cũ; chuỗi không có base fee → giao dịch legacy `gasPrice`.

### Giới hạn đã biết

- **Không có lệnh gian lận như Anvil** (`evm_increaseTime`, `evm_mine`, `anvil_*`). `week2-walkthrough.py` trên Besu đặt thời gian khóa 20 giây và chờ khối thật thay vì tua đồng hồ 121 giây. Forge test vẫn chạy trên EVM nội bộ của Foundry (`vm.warp`), không cần mạng.
- Mỗi giao dịch chờ một khối (~2 giây), nên thao tác trên giao diện và walkthrough chậm hơn Anvil (walkthrough ~1,5 phút).
- Bốn validator chạy trên một máy nên chỉ minh họa đồng thuận, không chịu lỗi thật. Mạng không bật permissioning theo node / tài khoản (`--permissions-*`) và RPC mở CORS `*` trên localhost — đủ cho lab, không dùng cho môi trường thật.
- Khóa validator và khóa ví lab là khóa công khai; không dùng ngoài lab.
- Docker là đường chạy chính. Trên máy của bot (không có Docker) mạng đã được kiểm tra bằng 4 tiến trình Besu 26.11.0 native với cùng genesis và khóa; file compose được kiểm tra bằng `docker compose config`.

---

## Chuyển giao cưỡng chế (Tuân thủ)

Màn **Chuyển cưỡng chế** (`/dashboard/forced`, chỉ vai trò Tuân thủ) gọi `AssetToken.forcedTransfer` — chức năng "agent recovery" của ERC-3643, dùng khi nhà đầu tư mất khóa ví, có quyết định của tòa án hoặc thừa kế. Chọn tài sản, ví nguồn (kể cả ví đang bị đóng băng), ví nhận, số lượng và lý do.

Vì hàm on-chain bỏ qua whitelist, đóng băng, tạm dừng và ba luật tuân thủ, backend kiểm tra trước: lý do bắt buộc (5–300 ký tự), ví nguồn khác ví nhận, đủ số dư, ví nhận đã KYC / whitelist và không bị đóng băng, chỉ chuyển cho ví nhà đầu tư / nhà phát hành. Mỗi lệnh ghi vào `audit_signs` (action `forced_transfer`, kèm lý do, ví, số lượng, tx hash) và hiện ở bảng nhật ký trên màn hình.

API: `POST /compliance/forced-transfer` `{asset_id, from_user_id, to_user_id, amount, reason}`, `GET /compliance/forced-transfers?asset_id=` (nhật ký). Admin, phát hành, nhà đầu tư nhận 403.

---

## Tuần 4: giao diện và tính năng port từ repo nhóm

Lấy giao diện và các tính năng còn thiếu từ repo nhóm (`rwa-real-estate-platform`), viết lại cho Next.js 15 / React 19 / Tailwind v4 và nối vào API, mô hình vai trò của repo này. Lõi không đổi: Besu QBFT / Anvil, `SeparatedAccessControl`, cổng kiểm tra trong `_update`, PrimarySale / Marketplace kiểu allowance, `createAssetWithHash` + SHA-256, Kubo local, Alembic.

**Nâng cấp từ state cũ:** `AssetToken` có thêm định giá nên bytecode `AssetFactory` đổi, và `besu/genesis.json` thêm 5 ví nên genesis hash đổi. Chạy một lần:

```bash
make demo-reset                # lab Anvil
make demo-reset CHAIN=besu     # lab Besu (besu-reset)
pip install -r backend/requirements.txt   # thêm cryptography
cd frontend && npm install && cd ..       # thêm lucide-react
make demo-up                   # alembic upgrade head chạy migration 0003
```

| Tính năng | Ở đâu | Ghi chú |
|---|---|---|
| Giao diện | `frontend/src/components/AppShell.tsx` | Sidebar tối theo vai trò, breadcrumb, chip mUSDC + faucet, chuông thông báo, badge đồng bộ, mạng / chainId / RPC đọc từ `GET /config` |
| VI / EN | `context/LanguageContext.tsx`, `i18n/*` | Dịch theo DOM; `i18n/en_ours.ts` cho chuỗi của repo này. Phần tử `data-no-i18n` (địa chỉ, CID, mã) giữ nguyên |
| Định giá | `AssetToken.updateValuation` (chỉ `ISSUER_ROLE`), `POST /assets/{id}/valuation`, `GET /assets/{id}/valuations` | Raw mUSDC cho cả tài sản; `valuationPerToken()`; sự kiện `ValuationUpdated`; báo cho người nắm giữ |
| Bản nháp BĐS | `POST /assets/drafts`, `PUT /assets/drafts/{id}`, `POST /assets/{id}/tokenize`, `DELETE /assets/{id}` | Xóa chỉ khi còn nháp (đã token hóa → 409), chỉ off-chain, ghi `audit_signs` (`deleteDraft`, bản chụp JSON) |
| Cổ tức | `/dividends/preview`, `/dividends/distribute`, `/dividends`, `/dividends/mine` | Chia mUSDC theo số dư tại block snapshot (dựng lại từ log `Transfer`, đọc `balanceOf` tại block). Loại ví phát hành, ví bị đóng băng, ví mất KYC; làm tròn xuống, phần dư ở lại ví phát hành |
| Thông báo | `GET /notifications`, `POST /notifications/{id}/read`, `/read-all` | KYC, đóng băng, chuyển cưỡng chế, mua bán, cổ tức, định giá |
| Đồng bộ Chain–DB | `GET /system/sync-status`, `POST /system/reconcile`, màn `/dashboard/sync` | Chỉ ghi lại cache DB từ chain, không gửi giao dịch. Lệch KYC ↔ whitelist chỉ báo, người xử lý |
| Nhật ký kiểm toán | `GET /system/audit`, `/dashboard/audit` | Admin, Tuân thủ |
| Xuất CSV | `/export/assets.csv`, `audit.csv`, `my-activity.csv`, `sales.csv`, `listings.csv`, `holders/{id}.csv`, `dividends/{id}.csv`, `my-dividends.csv` | UTF-8 BOM (mở bằng Excel giữ dấu) |
| Hồ sơ .docx | `POST /assets/{id}/documents/deed`, `GET /assets/{id}/documents/{cid}/preview` | Sinh .docx, pin vào Kubo, cập nhật metadata on-chain nếu đã token hóa; xem trang A4 kèm kiểm tra SHA-256 |
| Tự đăng ký | `/register`, `POST /auth/register` | Nhận ví lab #5–#9 (hết ví → 409), mật khẩu PBKDF2, hồ sơ KYC chờ duyệt. CCCD mã hóa AES-256-GCM, chỉ hiện 4 số cuối; Tuân thủ xem bản đầy đủ qua `GET /kyc/{id}/identity` (có ghi nhật ký) |
| OTP thanh toán | `POST /payments/otp`, `otp_id` / `otp_code` trong body mua | Mã 6 số gắn với (loại giao dịch, tài sản / lệnh, số lượng), dùng một lần, hết hạn 5 phút, tối đa 5 lần nhập. Biên nhận gửi email sau khi mua |

**OTP và SMTP.** `PAYMENT_OTP=auto` (mặc định) chỉ hỏi OTP với tài khoản có email (tài khoản tự đăng ký, hoặc tài khoản lab tự thêm email ở màn **Hồ sơ**). Tài khoản lab mặc định không có email nên smoke, walkthrough và test cũ chạy như trước. Không cấu hình `SMTP_HOST` thì là **chế độ lab**: không gửi mail thật, mã OTP và biên nhận ghi vào log backend và bảng `email_logs`, và modal OTP hiện mã (tắt bằng `LAB_SHOW_OTP=false`). Muốn gửi thật: đặt `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` trong `.env`.

**Test:** `backend/tests/test_teammate_port_unit.py` (không cần chain) và `backend/tests/test_teammate_port_live.py` (cần `make demo-up`, tự bỏ qua nếu lab tắt). Phần đăng ký dùng một ví #5–#9 mỗi lần chạy; hết ví thì test đó bỏ qua, `make demo-reset` để dùng lại.

---

## Cấu trúc

```
contracts/   IdentityRegistry, AssetFactory, AssetToken, MockUSDC, PrimarySale, Marketplace
backend/     FastAPI + Alembic + web3.py + Kubo HTTP API
frontend/    Next.js — màn hình riêng cho quản trị, tuân thủ, phát hành, nhà đầu tư
besu/        mạng Besu QBFT 4 validator: docker-compose.yml, genesis.json, khóa node dev
scripts/     demo-up/down/reset.sh (CHAIN=anvil|besu), besu-up/down/reset.sh, install-kubo.sh, week2-walkthrough.py
deployments/ local.json (Anvil), besu.json (Besu) — Deploy.s.sol
```

---

## Push lên Cursor Origin (repo private)

**Không** đẩy vào GitHub `luxdecor` / `minh`. Dùng **Origin** private.

```bash
origin repo create ttcs-rwa --visibility private
cd /đường/dẫn/ttcs-rwa
git remote remove origin 2>/dev/null || true
git remote add origin https://origin.cursor.com/<owner>/ttcs-rwa.git
git branch -M main
git push -u origin main
```

Nếu agent cloud chưa inject được `CURSOR_AUTH_TOKEN`, tạo repo trên https://cursor.com/codebase (New → Private) rồi push như trên.

---

## Ảnh minh họa trang chủ (`/`)

Trang giới thiệu (`/`) lưu sẵn ảnh cục bộ trong `frontend/public/landing/` để chạy demo hoàn toàn offline:
- `frontend/public/landing/hero-villa.jpg`: Unsplash (`photo-1600585154340-be6161a56a0c`)
- `frontend/public/landing/manifesto-interior.jpg`: Unsplash (`photo-1513694203232-719a280e022f`)
