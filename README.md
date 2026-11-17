# ttcs-RWA — Lab tuần 1–2 (Anvil + Kubo local)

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
| Anvil RPC | http://127.0.0.1:8545 |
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

API: `GET /rules` (Tuân thủ, mọi tài sản), `GET /rules/{asset_id}` (mọi người dùng; có thêm khối `mine` gồm số token đang khóa và hạn khóa của ví đăng nhập), `PUT /rules/{asset_id}` `{foreign_cap_bps, max_holders, lockup_seconds}` (Tuân thủ), `POST /kyc/nationality` `{user_id, foreign}`, và tham số `?foreign=true|false` cho `POST /kyc/whitelist/{user_id}` và `POST /kyc/{id}/approve`. `GET /assets/{id}` có thêm khối `rules`. `week2-walkthrough.py` đánh dấu Investor B là người nước ngoài, thử vượt trần, thử chuyển token đang khóa rồi tua đồng hồ Anvil 121 giây.

---

## Cấu trúc

```
contracts/   IdentityRegistry, AssetFactory, AssetToken, MockUSDC, PrimarySale, Marketplace
backend/     FastAPI + Alembic + web3.py + Kubo HTTP API
frontend/    Next.js — màn hình riêng cho quản trị, tuân thủ, phát hành, nhà đầu tư
scripts/     demo-up.sh, demo-down.sh, demo-reset.sh, install-kubo.sh, week2-walkthrough.py
deployments/ local.json (Deploy.s.sol)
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
