# ttcs-RWA — Lab tuần 1 (Anvil)

Monorepo token hóa **bất động sản** cho đồ án sinh viên.

**Phạm vi tuần 1 (đã khóa):**
- `contracts/` Foundry: `IdentityRegistry` + `AssetFactory` → `AssetToken` ERC-20 (KYC trong `_update`)
- `backend/` FastAPI + web3.py: `health`, tạo asset, đọc số dư, transfer — **ký server-side** bằng lab keys
- `frontend/` shell/mockup nhẹ (login lab + dashboard gọi API tối thiểu)
- RPC qua biến môi trường (`ANVIL_RPC_URL` / `CHAIN_RPC_URL`) — tuần 1 = Anvil `http://127.0.0.1:8545`; sau có thể đổi Besu mà không đụng MetaMask

**Không làm tuần 1:** Marketplace đầy đủ, Pinata/IPFS production, UI Besu, smoke phức tạp, Sepolia, MetaMask/SIWE/`window.ethereum`.

---

## Chạy local

```bash
cp .env.example .env
make demo-up
```

Sau khi lên:

| Thành phần | URL |
|---|---|
| Anvil RPC | http://127.0.0.1:8545 |
| API health | http://127.0.0.1:8000/health |
| Web login | http://127.0.0.1:3000/login |

Dừng: `make demo-down` — gửi SIGTERM cho Anvil (không SIGKILL) để ghi chain state vào `scripts/.run/anvil-state.json`. `backend/data/lab.db` và `deployments/local.json` được giữ.

`make demo-up` lần sau nạp lại state đó và **bỏ qua deploy** nếu `IdentityRegistry` / `AssetFactory` trong `local.json` vẫn còn code (`cast code`). Asset, KYC và số dư vẫn đọc được. `seed.py` chỉ upsert user lab, không tạo thêm dòng user hay giao dịch KYC on-chain.

Xóa sạch state Anvil, `lab.db`, `local.json` và `contracts/broadcast`: `make demo-reset`

Script gọi `alembic` / `uvicorn` trong `.venv` nếu thư mục đó tồn tại. Nếu không thấy `alembic`:

```bash
source .venv/bin/activate
```

Kiểm thử contract:

```bash
cd contracts && forge test -vv
```

Deploy (ghi `deployments/local.json`):

```bash
cd contracts
forge script script/Deploy.s.sol:Deploy --rpc-url http://127.0.0.1:8545 --broadcast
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

Private key lab nằm trong `.env.example` — **chỉ dùng môi trường lab**.

---

## API tuần 1 (tóm tắt)

- `GET /health`
- `POST /auth/login` — session lab (JWT/cookie)
- `POST /kyc/submit`, `POST /kyc/{id}/approve` — approve → whitelist on-chain
- `POST /assets` — Issuer tạo AssetToken qua factory
- `GET /assets/{id}/balance/{address}`
- `POST /assets/{id}/mint` — Issuer mint
- `POST /assets/{id}/transfer` — transfer bằng key lab của user đang login

---

## Push lên Cursor Origin (repo private mới)

**Không** đẩy vào GitHub `luxdecor` / `minh`. Dùng **Origin** private.

Trên máy có Origin CLI + đăng nhập Cursor:

```bash
# tạo repo private trong namespace cá nhân
origin repo create ttcs-rwa --visibility private

# gắn remote + push (từ thư mục monorepo này)
cd /đường/dẫn/ttcs-rwa
git remote remove origin 2>/dev/null || true
git remote add origin https://origin.cursor.com/<owner>/ttcs-rwa.git
# hoặc: origin repo doctor   (sau khi create)
git branch -M main
git push -u origin main
```

Nếu agent cloud chưa inject được `CURSOR_AUTH_TOKEN`, tạo repo trên https://cursor.com/codebase (New → Private) rồi push như trên.

URL draft/repo mong đợi dạng: `https://origin.cursor.com/<owner>/ttcs-rwa`  
(clone `.git`: `https://origin.cursor.com/<owner>/ttcs-rwa.git`)

---

## Cấu trúc

```
contracts/   Foundry (IdentityRegistry, AssetFactory, AssetToken, MockUSDC; Marketplace stub deferred)
backend/     FastAPI + SQLAlchemy/Alembic + web3.py
frontend/    Next.js App Router shell
scripts/     demo-up.sh, demo-down.sh, demo-reset.sh
deployments/ local.json (sinh bởi Deploy.s.sol)
```
