# P2-02 — Sổ lệnh ngoài chuỗi + khớp lệnh (backend)

- **Nhánh:** `p2-02-orderbook-backend`
- **Agent chính:** Cursor · **Dự phòng:** Codex
- **Lớp:** backend (migration mới) + pytest + đồng bộ sự kiện chuỗi
- **Phụ thuộc:** **P2-01** (`OrderSettlement` đã deploy và có ABI trong backend).

## Mục tiêu
Đặc tả F5, bước 1–3, 5: NĐT ký lệnh EIP-712 trên ví, backend **lưu vào sổ lệnh**, **khớp theo giá rồi thời gian** (kể cả khớp một phần), tạo "lệnh thanh toán" (fill) và gửi `settle` lên chuỗi bằng khóa operator. Backend **không ký thay NĐT và không giữ tiền**.

## Bối cảnh
- Hợp đồng: `contracts/src/OrderSettlement.sol` (P2-01): struct `Order(maker, assetToken, side, amount, pricePerToken, expiry, nonce, salt)`, `settle`, `cancelOrder`, `incrementNonce`, sự kiện `OrderSettled`, `OrderCancelled`, `NonceIncremented`.
- EIP-712 backend: `backend/app/services/eip712.py` (hàm `type_string`, `digest_of`, `recover`, `make_domain`). Mẫu API lấy typed-data: `backend/app/api/signatures.py` (`GET /sales/{asset_id}/ack-typed-data`).
- Đồng bộ sự kiện có sẵn theo cursor: `ChainSyncCursor` trong `backend/app/models/db.py`; ví dụ trong `backend/app/services/offerings.py` (cursor "offering-escrow").
- Máy trạng thái + nhật ký băm: `backend/app/services/workflow.py` (`append_audit`). Trạng thái lệnh đổi phải được ghi nhật ký.
- Tiền/giá lưu dạng chuỗi số nguyên raw (xem `Offering.price_raw`).

## Thiết kế bắt buộc
**Bảng mới** (migration số kế tiếp sau migration mới nhất trong `backend/alembic/versions/`; P1-03 dùng 0015, P1-04/P1-06 có thể dùng thêm số → **xem `ls backend/alembic/versions` lúc làm**):
- `orders`: id, asset_id, maker, side (buy/sell), amount_raw, filled_raw, price_raw, expiry, nonce, salt, order_hash (unique), signature, status, created_at, updated_at, error_code.
  Trạng thái: `open → partially_filled → filled | cancelled | expired | halted | failed`.
- `order_fills`: id, buy_order_id, sell_order_id, fill_amount_raw, price_raw, status (`pending → submitted → settled | reverted`), tx_hash, fee_raw, tax_raw, created_at.
- `asset_trading_halts`: asset_id, halted (bool), reason, actor, created_at (đồng bộ với `tradingPaused` on-chain).

**API** (router mới `backend/app/api/orderbook.py`, prefix `/orderbook`):
- `GET /orderbook/assets/{asset_id}/typed-data` (POST body: side, amount, price, expiry, salt) → typed-data EIP-712 để ví ký. Backend tự điền `nonce` hiện tại của maker đọc từ `OrderSettlement`.
- `POST /orderbook/orders` {order, signature}: kiểm chữ ký (recover == maker), hạn, số lượng > 0, giá trong biên độ ±x% so với định giá, tài sản đang ở trạng thái cho giao dịch (đã chào bán thành công / `operating`), maker có KYC hợp lệ, tài sản không bị dừng giao dịch → lưu `open`, ghi nhật ký, **thử khớp ngay**.
- `GET /orderbook/assets/{asset_id}/book`: sổ mua (giá giảm dần) và sổ bán (giá tăng dần) gộp theo mức giá, giá khớp gần nhất, biên độ cho phép.
- `GET /orderbook/my-orders`: lệnh của tôi (mở / khớp dở / khớp hết / hết hạn / hủy / bị dừng / lỗi).
- `POST /orderbook/orders/{id}/cancel` {signature}: hủy bằng chữ ký EIP-712 `CancelOrder(bytes32 orderHash)` của maker (off-chain), hoặc ghi nhận hủy on-chain qua sự kiện.
- `GET /orderbook/orders/{id}/fills`.
- `POST /orderbook/sync`: đọc sự kiện `OrderSettled`, `OrderCancelled`, `NonceIncremented`, `TradingPaused` từ cursor.
- Compliance: `POST /orderbook/assets/{asset_id}/halt` / `resume` {reason} → gọi `setTradingPaused` on-chain + ghi DB + nhật ký; khi halt, lệnh `open`/`partially_filled` chuyển `halted`; khi resume, trả về trạng thái trước.

**Khớp lệnh** (`backend/app/services/orderbook.py`):
- Ưu tiên giá rồi thời gian: lệnh mua giá cao nhất trước; lệnh bán giá thấp nhất trước; cùng giá thì lệnh tạo trước trước.
- Khớp khi `giá mua >= giá bán`. **Giá khớp = giá lệnh bán** (quy tắc cố định của `OrderSettlement` ở P2-01; người mua luôn trả không quá giá mình đặt). Không tự đổi quy tắc này.
- Khớp một phần: tạo `order_fills` với `fill_amount = min(còn lại của mua, còn lại của bán)`; lặp tới khi không còn cặp khớp được.
- Tự khớp với chính mình (cùng maker hoặc cùng ONCHAINID) bị bỏ qua.
- Gửi settle: khóa **operator** (cấu hình `ORDER_SETTLEMENT_OPERATOR_KEY`, chỉ dùng trong lab/backend), gọi `settle`. Thiếu số dư/allowance → tx revert: fill `reverted`, lệnh vẫn trên sổ, `error_code` ghi lý do (`insufficient_balance` / `insufficient_allowance`), tạo thông báo cho NĐT (`notifications`).
- Hết hạn: job/kiểm tra khi đọc sổ chuyển lệnh quá hạn sang `expired`.

**Điều kiện (kiểm tra trước khi nhận lệnh, để báo lỗi sớm; kiểm tra cuối cùng vẫn là on-chain):**
tài sản đã chào bán thành công; maker có ONCHAINID, KYC còn hạn, không đóng băng; nếu tài sản bật NQ05 thì maker phải là nước ngoài.

## File được sửa
- `backend/app/models/db.py`, `backend/alembic/versions/<số kế tiếp>_orderbook.py` (mới)
- `backend/app/api/orderbook.py` (mới), `backend/app/services/orderbook.py` (mới)
- `backend/app/services/eip712.py` (thêm typed-data `Order`, `CancelOrder`)
- `backend/app/main.py` (đăng ký router)
- `backend/app/core/config.py` (khóa operator, địa chỉ OrderSettlement nếu chưa có)
- Test mới: `backend/tests/test_orderbook_unit.py`

## File KHÔNG được đụng
- `contracts/**`
- `backend/app/api/market.py` (kênh phụ escrow giữ nguyên)
- Frontend
- Test có sẵn

## Các bước
1. Migration + model.
2. Test đỏ: nhận lệnh hợp lệ; từ chối chữ ký sai, hết hạn, ngoài biên độ, tài sản bị dừng; khớp toàn phần; khớp một phần; thứ tự giá–thời gian; tự khớp bị bỏ qua; hủy bằng chữ ký; hết hạn; settle revert → lệnh còn trên sổ + thông báo; đồng bộ sự kiện cập nhật `filled_raw`.
3. Service khớp + gửi settle + đồng bộ.
4. API.
5. `make check-backend`.

## Tiêu chí xong
- [ ] Có migration mới (số kế tiếp, lên/xuống được) tạo `orders`, `order_fills`, `asset_trading_halts`.
- [ ] API typed-data trả đúng struct `Order` và domain của `OrderSettlement`; backend kiểm chữ ký, không ký thay NĐT.
- [ ] Khớp theo giá rồi thời gian, có khớp một phần; giá khớp = giá lệnh bán; không tự khớp cùng maker/ONCHAINID.
- [ ] Fill được gửi lên `settle` bằng khóa operator; revert thì fill `reverted`, lệnh vẫn trên sổ, có thông báo.
- [ ] Hủy bằng chữ ký, hết hạn, tăng nonce on-chain (qua đồng bộ) làm lệnh vô hiệu.
- [ ] Compliance dừng/mở giao dịch theo tài sản, đồng bộ với on-chain, có nhật ký băm.
- [ ] Trạng thái lệnh đúng: Mới → Khớp một phần → Khớp hết | Hủy | Hết hạn | Bị dừng.
- [ ] `make check-backend` 0 failed; test cũ không đổi.

## Lệnh test phải pass
```bash
make check-backend
make migrate            # cần lab
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-02-orderbook-backend (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-02-orderbook-backend-matching.md fully first.
Also read contracts/src/OrderSettlement.sol (from P2-01) to copy the exact Order struct, domain and events.

Task: build the off-chain order book and matching engine for the secondary market (spec flow F5, steps 1-3 and 5).
- New tables orders, order_fills, asset_trading_halts in a new migration numbered after the latest file in
  backend/alembic/versions/ (reversible).
- New router backend/app/api/orderbook.py: typed-data for signing an Order, submit signed order (verify signature,
  expiry, price band, asset tradable, KYC, halt), order book by price level, my orders, cancel by signed CancelOrder,
  fills of an order, sync chain events, compliance halt/resume per asset.
- New service backend/app/services/orderbook.py: price-time priority matching including partial fills; execution price =
  sell order price; skip self-trades (same maker or same ONCHAINID); create order_fills and submit settle() to
  OrderSettlement with the operator key; on revert keep the orders on the book, mark the fill reverted and notify the
  investor; expire old orders; sync OrderSettled / OrderCancelled / NonceIncremented / TradingPaused via a
  ChainSyncCursor like backend/app/services/offerings.py.
- Every order status change is written to the hash-chained audit log (workflow.append_audit).
- The backend never signs for investors and never holds funds.

Rules:
- Follow TDD: failing tests first in backend/tests/test_orderbook_unit.py, then code.
- Do not touch contracts/**, backend/app/api/market.py or the frontend. Do not weaken existing tests.
- Run: make check-backend. Report exact pass/fail counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, migration number, test output, open issues.
```
