# Hệ thống token hóa tài sản thực (RWA) với cơ chế quản lý quyền sở hữu và giao dịch

Đồ án lab token hóa **bất động sản** trên chuỗi cấp phép (permissioned): quản lý danh tính (KYC), phát hành token tuân thủ, bán sơ cấp và giao dịch thứ cấp, neo hồ sơ pháp lý cùng quyết định tuân thủ lên chuỗi. Toàn bộ chạy trên máy local — Foundry Anvil hoặc mạng Hyperledger Besu QBFT riêng, kèm IPFS Kubo cục bộ. Không dùng MetaMask, mạng công cộng hay USDC thật. Khóa ví và khóa validator là khóa lab công khai, chỉ dùng để thử nghiệm.

## Tính năng

### Hợp đồng thông minh (`contracts/src`, Solidity 0.8.24)

- **AssetToken** (ERC-20): cổng tuân thủ theo hướng ERC-3643 trong `_update`. Mọi lần mint, chuyển, bán sơ cấp hay mua trên thị trường đều yêu cầu người gửi và người nhận đã KYC, không bị đóng băng, và token không bị tạm dừng. Mỗi tài sản có ba luật do Tuân thủ đặt: trần sở hữu của nhà đầu tư nước ngoài (mặc định 30% tổng cung), số người nắm giữ tối đa (mặc định 50; `0` = không giới hạn), và thời gian khóa sau khi nhận từ đợt bán sơ cấp / mint. Issuer có thể cập nhật `metadataURI` (`ipfs://<cid>`) kèm `metadataHash` (SHA-256 của đúng byte metadata) và ghi định giá toàn bộ tài sản (`updateValuation`, đơn vị raw mUSDC).
- **IdentityRegistry**: whitelist KYC, ghi quốc tịch (`isForeign`) phục vụ trần sở hữu nước ngoài.
- **SeparatedAccessControl**: một ví không được đồng thời giữ `DEFAULT_ADMIN_ROLE` và vai trò nghiệp vụ (`ISSUER_ROLE`, `COMPLIANCE_ROLE`). Admin cấp/thu hồi vai trò và tạm dừng token; Tuân thủ duyệt KYC, đóng băng và chuyển cưỡng chế; Issuer phát hành và mở bán.
- **AssetFactory**: tạo `AssetToken` (`createAsset` / `createAssetWithHash`).
- **PrimarySale**: bán sơ cấp delivery-versus-payment (DvP) — token và MockUSDC chuyển trong cùng một giao dịch (`nonReentrant`), theo mô hình allowance (issuer `approve`, không escrow vào hợp đồng).
- **Marketplace**: sổ lệnh giá cố định có **ký quỹ (escrow)**: `list` chuyển token vào hợp đồng sàn (đã được Compliance whitelist), `buy` trả mUSDC cho người bán (trừ phí sàn) và giao token từ ký quỹ trong cùng một giao dịch (DvP), `cancel` trả phần chưa bán về ví. Phí sàn tính theo bps (tối đa 500 = 5 %), Admin đặt, trả cho ví nhận phí; mức phí cố định theo từng lệnh lúc niêm yết.
- **DocumentRegistry** (EIP-712): neo chữ ký có cấu trúc trên chuỗi. Issuer ký `DocumentAttestation` (`ISSUER_ATTEST`), Tuân thủ ký `COMPLIANCE_REVIEW`; nhà đầu tư đã KYC ký `PurchaseAck` trước khi mua sơ cấp. Backend mặc định bật cổng `DOC_SIGNING_GATE`: mở bán sơ cấp cần đủ hai chữ ký trên hồ sơ pháp lý mới nhất; mua sơ cấp cần `PurchaseAck` hợp lệ, đúng số lượng / giá / hash hồ sơ, còn hạn và dùng một lần.
- **RiskAnchor**: Tuân thủ neo hash báo cáo rủi ro AML lên chuỗi cùng quyết định (0 = bỏ qua, 1 = nâng cấp, 2 = đóng băng). Hợp đồng không chạy mô hình và không tự đóng băng ví.
- **DividendDistributor**: chia cổ tức kiểu *pull* bằng Merkle proof. Issuer nạp đủ mUSDC một lần kèm Merkle root của bảng phân bổ (snapshot số dư tại một khối); mỗi nhà đầu tư tự `claim` với proof, chống nhận hai lần; chỉ ví đã KYC và không bị đóng băng mới nhận được; quá hạn thì issuer thu hồi phần chưa nhận (`reclaim`). Xem [docs/co-tuc-merkle.md](docs/co-tuc-merkle.md).
- **Quản trị**: người giữ token (đã KYC, không bị đóng băng) đề xuất và bỏ phiếu theo snapshot số dư (AssetGovernor + checkpoint trong AssetToken); đề xuất thông qua chạy qua timelock riêng của tài sản (chi quỹ, đổi trạng thái tài sản). Quyền admin nền tảng chuyển cho multisig 2-of-3 + AdminTimelock: tạm dừng / thu hồi khẩn cấp chạy ngay, cấp quyền phải chờ. Xem [docs/quan-tri-timelock-multisig.md](docs/quan-tri-timelock-multisig.md).
- **MockUSDC**: token thanh toán lab, 6 số thập phân, có `faucet`.

`forcedTransfer` (agent recovery kiểu ERC-3643) do Tuân thủ gọi, bỏ qua whitelist / đóng băng / tạm dừng / ba luật tuân thủ, nhưng vẫn cập nhật đúng số người nắm giữ và tỷ lệ sở hữu nước ngoài. Backend kiểm tra lý do, số dư và điều kiện ví nhận trước khi gửi giao dịch.

### Backend (FastAPI)

API ký giao dịch phía server bằng khóa lab. Lưu cache và hồ sơ trên SQLite (Alembic), tài liệu bất động sản trên Kubo local. Các nhóm chính: xác thực / tự đăng ký, KYC, tài sản và hồ sơ, faucet mUSDC, bán sơ cấp, thị trường, vai trò và tạm dừng, luật tuân thủ, chuyển cưỡng chế, chữ ký EIP-712, cổ tức (chia mUSDC theo số dư tại block snapshot: mặc định Merkle/pull qua DividendDistributor, giữ cách chuyển trực tiếp cũ để so sánh), thông báo, đối chiếu chain–DB, nhật ký kiểm toán, xuất CSV, OCR và AML.

Số CCCD được mã hóa AES-256-GCM (`PII_ENC_KEY` hoặc dẫn xuất từ `JWT_SECRET`); giao diện chỉ hiện 4 số cuối. Ảnh CCCD không pin lên IPFS và không ghi lên chuỗi.

### AI — OCR KYC và phát hiện giao dịch bất thường

Cả hai module **chỉ gợi ý**; Tuân thủ mới là người duyệt KYC, đóng băng ví hay neo quyết định.

- **OCR KYC** (Tesseract 5 + `vie`, offline, CPU): đọc CCCD (mặt trước/sau) và giấy chứng nhận quyền sử dụng đất (GCN) / hồ sơ pháp lý. Mã QR chip-CCCD là nguồn chính (OpenCV); MRZ TD1 được sửa theo check digit; quốc tịch lấy từ MRZ hoặc QR; địa chỉ fuzzy-match với danh mục đơn vị hành chính Việt Nam. GCN có thể chứa QR `TTCS-META:0x…` để đối chiếu `metadataHash` on-chain. `fieldsHash` (keccak256 các trường đã xác nhận) được ghi khi duyệt KYC. Chữ ký EIP-712 kiểu `KycFieldsAttestation` dùng cùng domain với DocumentRegistry nhưng là struct off-chain mới — không đổi `DocumentAttestation` và không gọi `attest()` cho các trường KYC. VietOCR là tùy chọn, không nằm trong `requirements.txt`.
- **AML**: indexer thu event on-chain vào bảng `chain_events`, kết hợp luật đỏ với Isolation Forest. Các kiểu bất thường minh họa gồm giá lệch định giá, vòng chuyển, ví mới giao dịch dồn, structuring, và giao dịch đẩy tỷ lệ sở hữu nước ngoài sát trần. Cảnh báo được xem / bỏ qua / nâng cấp / đóng băng trên API và màn Tuân thủ; quyết định có thể neo qua RiskAnchor.

### Giao diện (`frontend/`)

Next.js, giao diện theo vai trò (Quản trị, Tuân thủ, Phát hành, Nhà đầu tư), hỗ trợ tiếng Việt / English. Đăng nhập lab, tự đăng ký, dashboard tài sản, KYC, bán sơ cấp, thị trường, luật, đóng băng, chuyển cưỡng chế, AML, cổ tức, đồng bộ chain–DB, nhật ký và hồ sơ cá nhân. chainId / RPC hiển thị lấy từ `GET /config`, không hard-code.

### Nghiệp vụ đi kèm

Bản nháp tài sản (token hóa sau), sinh hồ sơ pháp lý `.docx` rồi pin IPFS, định giá, cổ tức, thông báo, xuất CSV (UTF-8 BOM), đối chiếu cache DB với chuỗi (`/system/sync-status`, `/system/reconcile` — không tự gửi giao dịch), OTP khi mua (mặc định `PAYMENT_OTP=auto`: chỉ hỏi tài khoản có email). Không cấu hình SMTP thì mã OTP và biên nhận ghi log / bảng `email_logs`; bật `LAB_SHOW_OTP=true` thì modal hiện mã (chế độ lab).

## Kiến trúc

Bán sơ cấp dùng **allowance** (issuer `approve`, `buy` gọi `transferFrom` token và mUSDC trong một giao dịch). Sàn thứ cấp dùng **escrow**: hợp đồng Marketplace giữ token đang niêm yết nên phải nằm trên whitelist của IdentityRegistry (script deploy để Compliance gọi `registerInvestor(marketplace, false)`) và không bao giờ bị đóng băng. Mỗi lần khớp lệnh vẫn kiểm tra KYC + đóng băng của người mua và người bán; AssetToken vẫn áp dụng tạm dừng, lock-up (token đang khóa không niêm yết được), giới hạn số người nắm giữ và trần sở hữu nước ngoài ở chặng ký quỹ → người mua. Chi tiết và giới hạn đã biết: [docs/marketplace-escrow.md](docs/marketplace-escrow.md).

```mermaid
flowchart LR
  UI["Frontend Next.js :3000"] --> API["Backend FastAPI :8000"]
  API --> DB[(SQLite)]
  API --> IPFS["Kubo IPFS :5001"]
  API --> OCR["OCR Tesseract + QR/MRZ"]
  API --> AML["Indexer + luật + Isolation Forest"]
  API --> RPC["JSON-RPC"]
  RPC --> ANVIL["Anvil :8545 / chainId 31337"]
  RPC --> BESU["Besu QBFT 4 validator :8546 / chainId 2026"]
  subgraph OnChain["Hợp đồng"]
    IR[IdentityRegistry]
    AF[AssetFactory]
    AT[AssetToken]
    PS[PrimarySale]
    MP[Marketplace]
    DR[DocumentRegistry]
    RA[RiskAnchor]
    DD[DividendDistributor]
    USDC[MockUSDC]
  end
  RPC --- OnChain
```

Trên Besu, bốn validator minh họa mô hình liên minh (permissioned, QBFT, chốt khối ngay, chịu được 1 node lỗi trong 4). Cùng bytecode EVM với Anvil; chỉ đổi biến `CHAIN`.

## Công nghệ

| Lớp | Công nghệ |
|---|---|
| Chuỗi | Foundry Anvil (mặc định) hoặc Hyperledger Besu 26.11.0, đồng thuận QBFT, 4 validator, chainId 2026, khối ~2 giây, phí 0 |
| Hợp đồng | Solidity 0.8.24, Foundry (`forge`, `cast`) |
| Backend | Python, FastAPI, SQLAlchemy, Alembic, web3.py, SQLite |
| Lưu trữ tài liệu | Kubo (IPFS) v0.32.1, API `127.0.0.1:5001`, chạy `--offline` |
| AI | Tesseract 5 + `tesseract-ocr-vie`, OpenCV, scikit-learn (Isolation Forest) |
| Giao diện | Next.js, React, Tailwind |

## Cấu trúc thư mục

```
contracts/    Hợp đồng Foundry và ABI
backend/      FastAPI, Alembic, dịch vụ chain / OCR / AML / EIP-712
frontend/     Next.js — giao diện theo vai trò
besu/         Mạng Besu QBFT: docker-compose.yml, genesis.json, khóa node lab, blockscout/
scripts/      demo-up/down/reset, besu-*, install-kubo.sh, smoke và các script minh họa
deployments/  local.json (Anvil), besu.json (Besu)
docs/         Tài liệu OCR, AML, EIP-712, cổ tức Merkle, quản trị, định giá, mạng Besu
```

## Hướng dẫn cài đặt và chạy

Môi trường gợi ý: WSL (Ubuntu) hoặc Linux. Trên Windows, bật Docker Desktop → Settings → Resources → WSL integration cho distro đang dùng.

### Yêu cầu

- Foundry (`forge`, `anvil`, `cast`) — [hướng dẫn cài](https://book.getfoundry.sh/getting-started/installation)
- Python 3.12–3.14 và `pip` (tạo virtualenv). Bản hỗ trợ: Python 3.12 đến 3.14 (`.python-version` mặc định 3.12) / Supported Python: 3.12–3.14.
- Node.js và `npm` (để chạy frontend)
- Docker và Docker Compose — cần khi chạy `CHAIN=besu` (bốn node khoảng 2 GB RAM)
- Tesseract 5 kèm gói tiếng Việt — cần khi dùng OCR: `sudo apt install tesseract-ocr tesseract-ocr-vie`
- Kubo được script cài local (không cần Docker)

### Cài đặt

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && cd ..
bash scripts/install-kubo.sh
cp .env.example .env
```

`scripts/install-kubo.sh` tải Kubo v0.32.1 vào `scripts/.run/bin/ipfs`. API chỉ lắng nghe `127.0.0.1:5001`, repo ở `scripts/.run/ipfs`, chạy `--offline` (không nối mạng IPFS công cộng).

### Chạy lab

```bash
# Mặc định: Anvil tại http://127.0.0.1:8545, chainId 31337
make demo-up

# Mạng Besu QBFT riêng (cần Docker). RPC http://127.0.0.1:8546, chainId 2026
make demo-down                 # nếu lab Anvil đang chiếm cổng 8000 / 3000
make demo-up CHAIN=besu
```

`demo-up` khởi động chuỗi, biên dịch và deploy hợp đồng (bỏ qua nếu đã có code và gọi được), chạy Alembic, seed tài khoản lab, bật Kubo, API và frontend. Lần sau nạp lại state; `demo-down` gửi SIGTERM (không SIGKILL) để Anvil / Kubo ghi state. Mỗi mạng có file deploy và SQLite riêng (`deployments/local.json` + `backend/data/lab.db` hoặc `deployments/besu.json` + `backend/data/lab-besu.db`) nên đổi mạng không lẫn địa chỉ hợp đồng.

Không có Docker nhưng có binary Besu (Java 25+): `BESU_MODE=native BESU_BIN=/đường/dẫn/besu make demo-up CHAIN=besu`.

Demo tính chất mạng cho buổi bảo vệ (mạng phải đang chạy): `make besu-status`, `make besu-fault-demo` (tắt 1 rồi 2 validator, giao dịch AssetToken vẫn qua khi thiếu 1 node), `make besu-validator-vote` (bỏ phiếu thêm/bớt node thứ 5), `make blockscout-up` + `make blockscout-verify` (trình duyệt khối http://localhost:4000, cần Docker) và trang **Mạng** `/dashboard/network`. Xem [docs/mang-besu-qbft-demo.md](docs/mang-besu-qbft-demo.md).

| Thành phần | URL |
|---|---|
| Anvil RPC | http://127.0.0.1:8545 |
| Besu RPC | http://127.0.0.1:8546 (`BESU_RPC_PORT` đổi được) |
| IPFS API | http://127.0.0.1:5001 |
| API | http://127.0.0.1:8000/health (`ipfs: true` khi daemon sống) |
| Web | http://127.0.0.1:3000/login |

Lệnh thường dùng:

```bash
make demo-down                 # dừng lab; tự nhận mạng đang chạy (scripts/.run/chain)
make demo-reset                # xóa state Anvil, lab.db, IPFS repo, deployments/local.json
make demo-reset CHAIN=besu     # xóa dữ liệu Besu, lab-besu.db, deployments/besu.json (không đụng Anvil)
make smoke                     # kiểm tra tối thiểu qua API (lab phải đang chạy)
make migrate                   # alembic upgrade head
make seed                      # seed lại tài khoản lab
make besu-up / besu-down / besu-reset / besu-logs
```

Kiểm tra validator Besu:

```bash
curl -s -X POST -H 'content-type: application/json' \
  --data '{"jsonrpc":"2.0","method":"qbft_getValidatorsByBlockNumber","params":["latest"],"id":1}' \
  http://127.0.0.1:8546
```

Giới hạn Besu đáng nhớ: không có RPC gian lận của Anvil (`evm_increaseTime`, …); mỗi giao dịch chờ một khối (~2 giây). Khóa validator và khóa ví lab là khóa công khai — không dùng ngoài lab.

### Tài khoản lab

Mnemonic Anvil mặc định: `test test test test test test test test test test test junk`. Cùng địa chỉ và khóa được nạp ETH trong `besu/genesis.json`. Khóa nằm trong `.env.example` — **chỉ dùng lab**.

| # | Vai trò | Địa chỉ | Đăng nhập UI |
|---|---|---|---|
| 0 | Admin | `0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266` | `admin` / `lab` |
| 1 | Issuer | `0x70997970C51812dc3A010C7d01b50e0d17dc79C8` | `issuer` / `lab` |
| 2 | Compliance | `0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC` | `compliance` / `lab` |
| 3 | InvestorA | `0x90F79bf6EB2c4f870365E785982E1f101E93b906` | `investorA` / `lab` |
| 4 | InvestorB | `0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65` | `investorB` / `lab` |

Tài khoản tự đăng ký (`/register`) nhận lần lượt ví lab #5–#9 (hết ví trả 409). Mật khẩu lưu dạng PBKDF2.

### Gợi ý đi thử trên giao diện

1. **Tuân thủ** → KYC: whitelist Issuer và Investor A (có thể chọn quốc tịch Việt Nam / nước ngoài).
2. **Phát hành** → tạo tài sản (hoặc bản nháp rồi token hóa), tải / sinh hồ sơ pháp lý; nhãn **Đã khớp** khi SHA-256 metadata trên IPFS trùng `metadataHash` on-chain. Issuer và Tuân thủ ký EIP-712 trên hồ sơ trước khi mở bán sơ cấp (khi cổng ký đang bật).
3. **Phát hành** → mint vào ví phát hành, mở bán sơ cấp (số token, giá mUSDC / token), có thể đặt định giá.
4. **Investor A** → nhận mUSDC (faucet) → ký `PurchaseAck` nếu được yêu cầu → mua sơ cấp → niêm yết trên thị trường.
5. **Investor B** → gửi KYC (có thể prefill bằng OCR CCCD) → Tuân thủ duyệt → nhận mUSDC → mua một phần lệnh trên thị trường.
6. **Tuân thủ** → luật tuân thủ (trần nước ngoài, số người nắm giữ, thời gian khóa), đóng băng / mở băng, chuyển cưỡng chế, quét AML và ra quyết định.
7. **Quản trị** → tạm dừng / mở lại token, cấp hoặc thu hồi vai trò Phát hành / Tuân thủ. Admin không có số dư, không giao dịch, không whitelist.

Giá trên API là đơn vị raw: `price_per_token` = mUSDC × 10^6 cho **1 token** (10^18 raw). `amount` = số token × 10^18. UI tự đổi.

Luật trần 30% là mô hình giản lược theo hướng Luật Nhà ở 2023 (Điều 19), áp trên tổng cung token chứ không phải số căn hộ — chỉ mang tính minh họa, không phải tư vấn pháp lý.

### Biến môi trường chính

Sao chép từ `.env.example`. Khi chạy `make demo-up`, script tự export `LAB_CHAIN`, `CHAIN_RPC_URL`, `CHAIN_ID`, `DEPLOYMENTS_PATH`, `DATABASE_URL` theo mạng (ghi đè giá trị trong file). Backend từ chối ký nếu `CHAIN_ID` khác chainId của RPC. Một số biến hay dùng: `JWT_SECRET`, `PII_ENC_KEY`, `IPFS_API_URL`, `PAYMENT_OTP`, `OTP_TTL_SECONDS`, `SMTP_*`, `LAB_SHOW_OTP`, `NEXT_PUBLIC_API_URL`, `BESU_RPC_PORT`, `BESU_RPC_PORT_2..5`, `BESU_NODE_RPC_URLS`, `BESU_VERSION`, `BLOCKSCOUT_PORT`.

## Script minh họa

Lab API phải đang chạy với các lệnh đánh dấu (*), trừ bước huấn luyện / đánh giá offline.

```bash
source .venv/bin/activate

make smoke                                    # (*) health, whitelist, tạo asset, mint, chuyển
python scripts/week2-walkthrough.py           # (*) tạo BĐS, hồ sơ, bán sơ cấp, thị trường, luật tuân thủ
# Trên Besu: CHAIN=besu python scripts/week2-walkthrough.py

python scripts/eip712_demo.py                 # từng bước EIP-712; nếu lab chạy thì đối chiếu digest với DocumentRegistry
python scripts/ocr_demo.py --eval             # đánh giá OCR tổng hợp, ghi docs/ocr-metrics.json (cần tesseract-ocr-vie)
python scripts/ocr_demo.py --samples /tmp/ocr-samples
python scripts/aml_demo.py                    # in metric đã lưu, không cần chain
python scripts/aml_demo.py --live             # (*) cấy anomaly trên lab rồi quét cảnh báo
python scripts/train_aml.py                   # huấn luyện lại Isolation Forest, ghi docs/aml-metrics.json
bash scripts/dividend-merkle-demo.sh          # (*) cổ tức Merkle bằng curl + cast (cần jq; WARP=1 trên Anvil để thử thu hồi)
```

Artifact AML: `backend/data/aml/iforest.joblib` và `meta.json`. Màn Tuân thủ: http://127.0.0.1:3000/dashboard/aml (đăng nhập `compliance` / `lab`).

## Chạy test

```bash
source .venv/bin/activate

make test-contracts                           # tương đương: cd contracts && forge test -vv
# Forge test chạy trên EVM nội bộ của Foundry, không cần Anvil/Besu.

cd backend && pytest -q                       # unit (một số test live tự bỏ qua nếu lab tắt)
```

Một lệnh cho tất cả (giống CI `.github/workflows/check.yml`): `make check` = `forge test` + pytest unit (bỏ test live) + `tsc` + `eslint` của frontend. Phân tích tĩnh: `make slither` (cần `pip install slither-analyzer`), kết quả đã phân loại ở `docs/slither.md`.

Test giao diện (Playwright, Chromium): `make e2e` dựng lab (Anvil + backend + Next dev, chế độ không lưu ký) rồi chạy 4 luồng: đăng ký ví + Compliance duyệt KYC, mua sơ cấp (EIP-712 + OTP + ví ký thanh toán), giao dịch thứ cấp (niêm yết ký quỹ, người khác mua), nhận cổ tức. Ví trình duyệt được thay bằng ví test inject (`frontend/e2e/wallet.ts`, ký bằng khóa lab qua `window.ethereum`). Dùng lại lab đang chạy: `E2E_SKIP_UP=1 make e2e`; cổng lấy từ `.env`. Lần đầu cần `npx playwright install chromium` (script tự chạy).

Test live (EIP-712, chuyển cưỡng chế, luật tuân thủ, tính năng cổ tức / đăng ký, …) cần `LAB_CUSTODIAL_SIGNING=true make demo-up` (các test này gọi API thay nhà đầu tư). Phần tự đăng ký dùng lần lượt ví #5–#9; hết ví thì test đó bỏ qua — `make demo-reset` để cấp lại. Test đơn vị OCR không cần Tesseract; một test tùy chọn bỏ qua khi thiếu `tesseract-ocr-vie`.

## Giới hạn và mô hình lưu ký

Đây là bản lab chạy trên máy. Những gì đã siết và những gì vẫn chỉ dành cho lab:

**Đã siết**
- Bí mật lấy từ `.env`. Không có `LAB_MODE=true` thì backend từ chối khởi động nếu thiếu `JWT_SECRET` (ít nhất 32 ký tự), `PII_ENC_KEY`, `ADMIN_PRIVATE_KEY`, `ISSUER_PRIVATE_KEY`, `COMPLIANCE_PRIVATE_KEY`, hoặc nếu có khóa nào là khóa Anvil công khai. Ngoài lab mode, các khóa nhà đầu tư, ví tự đăng ký, hội đồng multisig và thẩm định viên mặc định để trống, mã OTP không hiện trên giao diện, và `GET /auth/accounts` (danh sách đăng nhập nhanh) trả 404.
- Mật khẩu chỉ lưu dạng băm PBKDF2-SHA256 có salt (210.000 vòng). Migration `0010` băm mọi mật khẩu cũ rồi xóa hẳn cột `users.password`; không còn nhánh so sánh mật khẩu dạng chữ thường.

**Vẫn chỉ dành cho lab** (`LAB_MODE=true`, `scripts/demo-up.sh` tự bật)
- Các khóa trong `.env.example` là khóa của mnemonic Anvil công khai (`test test ... junk`), ai cũng ký được. 5 tài khoản mẫu dùng mật khẩu `lab` (đã băm trong DB).
- Mô hình lưu ký: backend chỉ giữ khóa của admin, issuer, compliance. **Nhà đầu tư tự ký** mọi giao dịch (mua, niêm yết, hủy, nhận cổ tức) và chữ ký EIP-712 bằng ví trình duyệt; backend chỉ chuẩn bị giao dịch, đối chiếu giao dịch đã đào rồi ghi sổ (`docs/vi-nha-dau-tu-tu-ky.md`). Còn lại cho lab: `LAB_CUSTODIAL_SIGNING=true` cho backend ký thay ví nhà đầu tư lab (chỉ để script curl / test live chạy), và máy chủ ký hộ hội đồng multisig và thẩm định viên. Thực tế, khóa vận hành nằm trong HSM/KMS.
- SQLite, không giới hạn tần suất đăng nhập, JWT ký HS256 bằng một bí mật dùng chung, IPFS/Kubo và RPC chỉ trên loopback.

Đưa ra ngoài lab: bỏ `LAB_MODE`, sinh bí mật mới (`python3 -c "import secrets; print(secrets.token_hex(32))"`), dùng khóa vận hành riêng, đặt `SEED_PASSWORD` rồi chạy `make migrate seed`.

## Tài liệu chi tiết

- [Chữ ký số EIP-712](docs/eip712-chu-ky-so.md)
- [OCR hồ sơ pháp lý và CCCD](docs/ocr-kyc.md)
- [Phát hiện giao dịch bất thường (AML)](docs/aml-phat-hien-giao-dich-bat-thuong.md)
- [Chia cổ tức bằng Merkle proof (pull)](docs/co-tuc-merkle.md)
- [Biểu quyết, timelock và multisig](docs/quan-tri-timelock-multisig.md)
- [Demo mạng Besu QBFT: chịu lỗi, bỏ phiếu validator, Blockscout](docs/mang-besu-qbft-demo.md)
