# P2-03 — Màn hình "Giao dịch" (2 tab) + khối Thị trường trên trang tài sản NĐT

- **Nhánh:** `p2-03-trading-screen`
- **Agent chính:** Gemini · **Dự phòng:** Cursor
- **Lớp:** frontend (Next.js) + e2e
- **Phụ thuộc:** **P2-02** (API `/orderbook/*`).

## Mục tiêu
Đặc tả, màn hình NĐT "Giao dịch": thay màn "Thị trường" hiện tại bằng màn **Giao dịch** có 2 tab:
1. **Sổ lệnh** (kênh chính): sổ mua/bán theo mức giá, form đặt lệnh ký EIP-712, "Lệnh của tôi" (mở / khớp dở / khớp hết / hết hạn / hủy / bị dừng / lỗi), biên độ giá cho phép, **phí + thuế dự kiến**.
2. **Niêm yết escrow** (kênh phụ): giữ nguyên màn niêm yết Marketplace hiện tại.

Và thay chỗ giữ chỗ "Thị trường" trên **trang tài sản NĐT** (P1-07) bằng sổ lệnh rút gọn + nút Đặt lệnh.

## Bối cảnh
- Trang thị trường hiện tại: `frontend/src/app/dashboard/market/page.tsx` (niêm yết escrow: `/market/listings`, buy, cancel).
- Trang tài sản NĐT: `frontend/src/app/dashboard/assets/[id]/` (khối "Thị trường" là chỗ giữ chỗ từ P1-07).
- Ký EIP-712 trên ví: `signTypedData` trong `frontend/src/lib/wallet.ts`. API client: `frontend/src/lib/api.ts`.
- Menu: `frontend/src/components/AppShell.tsx` (mục "Thị trường" → đổi nhãn thành "Giao dịch").
- Song ngữ: `frontend/src/i18n/translations.ts` + `en_*.ts`.
- Hệ thiết kế "Sổ cái": token `--ds-*` trong `frontend/src/styles/ds.css`, component `frontend/src/components/ds/`. Menu trái màu sáng. Tên app từ `APP_NAME`.

## Thiết kế giao diện
- **Đầu trang:** chọn tài sản (chỉ tài sản đang giao dịch), giá khớp gần nhất, biên độ cho phép (ví dụ "±20% so với định giá 50 mUSDC"), nhãn **NQ05** nếu bật, nhãn **Tạm dừng giao dịch** nếu bị dừng.
- **Tab Sổ lệnh:** hai cột "Mua" (xanh jade `--ds-jade`) và "Bán" (đỏ/đậm vừa phải theo token có sẵn), mỗi dòng: giá (mUSDC), khối lượng, tổng; thanh độ sâu nhỏ bằng CSS (không thêm thư viện biểu đồ).
- **Form đặt lệnh:** chiều Mua/Bán (segmented), số lượng, giá giới hạn; hiện **tổng tiền**, **phí sàn 0,5% dự kiến**, **thuế 0,1% dự kiến** (chỉ phía bán), **thực nhận/thực trả**; cảnh báo nếu giá ngoài biên độ; nút **Ký và đặt lệnh** → gọi typed-data, ký trên ví, gửi lệnh. Cần approve token (bán) hoặc mUSDC (mua) cho `OrderSettlement`: hiện bước "Cấp quyền" nếu thiếu allowance.
- **Lệnh của tôi:** bảng: tài sản, chiều, giá, số lượng, đã khớp/tổng, trạng thái (badge theo `frontend/src/components/ds/states.ts`), hạn, lỗi (thiếu số dư/allowance) + nút Hủy (ký `CancelOrder`).
- **Tab Niêm yết escrow:** component cũ của trang market, không đổi hành vi.
- **Trang tài sản NĐT, khối Thị trường:** 5 mức giá mua/bán tốt nhất, giá khớp gần nhất, nút "Đặt lệnh" dẫn sang màn Giao dịch với tài sản đã chọn.
- Mọi chuỗi mới có VI và EN. Không dùng nền kem, không lớp nhiễu hạt. Tránh giao diện mẫu chung chung: dùng bảng dày đặc kiểu sổ cái, số căn phải, font số đều (tabular-nums).

## File được sửa
- `frontend/src/app/dashboard/market/page.tsx` (thành màn Giao dịch 2 tab) hoặc thư mục mới `frontend/src/app/dashboard/trading/` + chuyển hướng
- Component con mới trong `frontend/src/components/` (ví dụ `orderbook/`)
- `frontend/src/app/dashboard/assets/[id]/` (khối Thị trường)
- `frontend/src/components/AppShell.tsx` (nhãn menu)
- `frontend/src/lib/api.ts` (hàm gọi `/orderbook/*`)
- `frontend/src/i18n/*`
- e2e: `frontend/e2e/rwa.spec.ts` chỉ **thêm** ca

## File KHÔNG được đụng
- `contracts/**`, `backend/**`
- Hành vi tab niêm yết escrow
- Test/e2e có sẵn

## Các bước
1. Hàm API client cho `/orderbook/*`.
2. Màn Giao dịch 2 tab + form ký lệnh + lệnh của tôi.
3. Khối Thị trường trên trang tài sản NĐT.
4. VI/EN, token `--ds-*`.
5. `npx tsc --noEmit && npx eslint . --max-warnings=0`; e2e nếu có lab.

## Tiêu chí xong
- [ ] Màn "Giao dịch" có 2 tab: Sổ lệnh và Niêm yết escrow; menu đổi nhãn "Giao dịch".
- [ ] Sổ lệnh hiện mua/bán theo mức giá, giá khớp gần nhất, biên độ cho phép.
- [ ] Đặt lệnh bằng ký EIP-712 trên ví (`signTypedData`); backend không ký thay.
- [ ] Form hiện phí 0,5% và thuế 0,1% dự kiến; cảnh báo giá ngoài biên độ.
- [ ] "Lệnh của tôi" hiện đủ trạng thái và nút Hủy ký.
- [ ] Khối Thị trường trên trang tài sản NĐT hết giữ chỗ, có nút Đặt lệnh.
- [ ] Chuỗi mới có VI và EN; dùng token `--ds-*`, menu trái sáng.
- [ ] `tsc` và `eslint` 0 lỗi, 0 warning; tab escrow giữ nguyên hành vi.

## Lệnh test phải pass
```bash
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make e2e        # cần lab, sau khi P2-02 đã merge
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p2-03-trading-screen (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P2-03-trading-screen.md fully first.

Task: turn the existing market page (frontend/src/app/dashboard/market/page.tsx) into a "Giao dịch" (Trading) screen
with two tabs: (1) Order book: bids/asks by price level, latest trade price, allowed price band, a limit-order form
signed with EIP-712 on the investor's wallet (signTypedData in frontend/src/lib/wallet.ts, typed-data from
/orderbook/...), estimated platform fee 0.5% and TNCN tax 0.1% (seller side), an approve step for OrderSettlement when
allowance is missing, and "Lệnh của tôi" with all statuses and signed cancel; (2) Escrow listings: the existing
Marketplace UI unchanged. Replace the "Thị trường" placeholder on the investor asset page
(frontend/src/app/dashboard/assets/[id]/) with a compact order book and a "Đặt lệnh" button. Rename the sidebar item
to "Giao dịch". Show NQ05 and trading-halted badges when applicable.

UI rules:
- "Sổ cái" design tokens (--ds-*), light sidebar, app name only from APP_NAME, no cream background, no grain.
- Dense ledger-like tables, right-aligned numbers with tabular-nums; no new chart library. Avoid generic template look.
- Every new string in VI and EN.

Rules:
- Do not touch contracts/** or backend/**. Do not change escrow-listing behaviour.
- Only add e2e cases; do not modify or delete existing ones.
- Run: cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0. Report results.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, check output, open issues.
```
