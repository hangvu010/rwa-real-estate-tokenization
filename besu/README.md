# besu/ — mạng Hyperledger Besu QBFT riêng cho lab

> **CẢNH BÁO: khóa trong `nodes/validator*/key` là khóa DEV công khai, chỉ dùng cho lab.**
> Ai có repo này cũng có các khóa đó. Không bao giờ dùng chúng (hay genesis này) cho mạng thật.

| File | Nội dung |
|---|---|
| `docker-compose.yml` | 4 validator `hyperledger/besu:26.11.0`, mạng `172.28.0.0/24`, RPC validator1 → `127.0.0.1:8546`, healthcheck `/liveness` |
| `genesis.json` | chainId 2026, QBFT 2 s/khối, `zeroBaseFee`, `extraData` chứa 4 validator, nạp sẵn 10 ví lab (#0–#4 vai trò, #5–#9 cho tài khoản tự đăng ký) |
| `qbftConfigFile.json` | đầu vào của `besu operator generate-blockchain-config` (sinh ra genesis + khóa) |
| `nodes/validatorN/` | `key` (khóa node dev), `key.pub` (enode id), `address` (địa chỉ validator) |

Chạy từ gốc repo: `make besu-up`, `make besu-down`, `make besu-reset`, hoặc cả lab: `make demo-up CHAIN=besu`.
Chi tiết, lý do chọn QBFT và giới hạn: mục "Mạng Besu QBFT riêng" trong `README.md` ở gốc repo.
