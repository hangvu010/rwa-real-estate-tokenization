# Nhà đầu tư tự ký bằng ví (non-custodial)

Từ bản này, backend **không giữ khóa của nhà đầu tư**. Backend chỉ giữ khóa vận hành của admin, issuer và compliance, lấy từ `.env`. Mọi giao dịch và chữ ký EIP-712 của nhà đầu tư đều được ký trong ví trình duyệt (MetaMask hoặc ví EIP-1193 tương tự).

## Luồng hoạt động

1. Giao diện gọi API như cũ, ví dụ `POST /sales/{id}/buy`.
2. Backend kiểm tra mọi điều kiện (KYC, đóng băng, số dư, PurchaseAck, OTP), dựng giao dịch **chưa ký** rồi trả **HTTP 409**:
   ```json
   {"detail": {"code": "wallet_action_required", "kind": "tx",
               "tx": {"from": "0x…", "to": "0x…", "data": "0x…", "value": "0x0", "chainId": "0x7ea", "gas": "0x…"},
               "action": "buyPrimary", "action_id": "4f1c…"}}
   ```
   Với chữ ký EIP-712 (PurchaseAck) thì `kind = "typed_data"`, kèm `typed_data`, `signer` và `deadline`.
3. `frontend/src/lib/api.ts` tự xử lý: chuyển ví sang đúng mạng (tự thêm mạng Besu chainId 2026 hoặc Anvil 31337 nếu ví chưa có), kiểm tra tài khoản đang chọn đúng là ví của người dùng, rồi:
   - `kind = "typed_data"`: gọi `eth_signTypedData_v4`, rồi gửi lại đúng request đó kèm header `X-Wallet-Signature` và `X-Wallet-Deadline`.
   - `kind = "tx"` có `action_id` (mua sơ cấp, niêm yết, mua thứ cấp, nhận cổ tức): gọi `eth_sendTransaction`, chờ vào khối, rồi gọi `POST /wallet/actions/{action_id}/confirm {tx_hash}`. Backend đối chiếu giao dịch đã đào **đúng người gửi, đúng hợp đồng, đúng calldata đã chuẩn bị, thành công, chưa dùng lần nào**, rồi mới ghi sổ (audit, AML, thông báo, biên nhận, chỉ mục).
   - `kind = "tx"` không có `action_id` (approve, hủy lệnh, chuyển token, bỏ phiếu…): gửi giao dịch, chờ vào khối, rồi gửi lại request kèm `X-Wallet-Tx: <hash>`; backend đối chiếu y như trên.
4. Approve (cho phép hợp đồng trừ mUSDC/token) luôn chạy **trước** bước OTP, để mã OTP dùng một lần không bị tiêu khi ví còn đang ký approve.

| Thao tác của nhà đầu tư | Ai ký | Ai gửi lên chain |
|---|---|---|
| Xác nhận mua (PurchaseAck, EIP-712) | Ví nhà đầu tư | Ví admin chỉ chuyển tiếp (relay, trả gas). `DocumentRegistry` tự kiểm chữ ký nên admin không thể ký thay |
| Mua sơ cấp, niêm yết, mua thứ cấp, hủy lệnh, nhận cổ tức, chuyển token, bỏ phiếu | Ví nhà đầu tư | Ví nhà đầu tư |
| Nhận mUSDC thử (faucet lab) | — | Ví admin đúc rồi chuyển; trên Anvil kèm 0,1 ETH để trả gas (Besu lab miễn phí gas) |
| Ký hồ sơ của Issuer / Compliance | Khóa vận hành trên máy chủ (hoặc ví, nếu gửi `signature`) | Khóa vận hành |

## Đăng ký bằng ví của mình

Trang đăng ký có lựa chọn **Ví MetaMask của tôi**: ví ký (personal_sign) câu `TTCS RWA: liên kết ví <địa chỉ> với tài khoản <tên đăng nhập>`, backend khôi phục địa chỉ từ chữ ký và chỉ chấp nhận khi khớp. Lựa chọn **Ví lab cấp sẵn** (#5–#9) vẫn còn cho lab: khi đó hãy nhập khóa lab tương ứng vào MetaMask.

## Chạy demo với MetaMask

1. `make demo-up` (hoặc `make demo-up CHAIN=besu`).
2. Trong MetaMask, nhập khóa của ví nhà đầu tư lab (ví dụ investorA = Anvil #3, xem `.env.example`). Đây là khóa công khai, chỉ dùng cho lab.
3. Đăng nhập `investorA` / `lab`, bấm **Kết nối ví** ở góc trên. Ví tự được chuyển sang mạng lab.
4. Mua, niêm yết, nhận cổ tức: ví sẽ bật lên để ký từng bước.

## Lối dự phòng cho lab (`LAB_CUSTODIAL_SIGNING`)

`LAB_CUSTODIAL_SIGNING=true` (chỉ hợp lệ khi `LAB_MODE=true`) cho backend ký thay các ví nhà đầu tư lab như trước. Chỉ dùng cho các script demo cũ gọi API bằng `curl` (`smoke.sh`, `dividend-merkle-demo.sh`, `governance-demo.sh`, `valuation-demo.sh`, `aml_demo.py`) và test live: `LAB_CUSTODIAL_SIGNING=true make demo-up`. Mặc định là tắt. `scripts/week2-walkthrough.py` không cần lối này: nó ký phía client như MetaMask qua `scripts/lab_wallet.py`.

## Giới hạn còn lại

- Hội đồng multisig và thẩm định viên trong lab vẫn được máy chủ ký hộ (khóa công khai, chỉ khi `LAB_MODE=true`); thẩm định viên đã có luồng ký bằng ví trên trang Định giá.
- OTP thanh toán vẫn giữ như lớp xác thực thứ hai trước khi ví ký.
