# P1-07 — Trang tài sản phía nhà đầu tư + danh sách công khai

- **Nhánh:** `p1-07-investor-asset-page`
- **Agent chính:** Gemini · **Dự phòng:** Codex
- **Lớp:** backend (API tổng hợp) + frontend

## Mục tiêu
Theo đặc tả, "đây là sản phẩm của wizard": mọi trường Issuer nhập và Compliance duyệt đều hiện lại để NĐT tự thẩm định. Thêm danh sách tài sản công khai (khách chưa đăng nhập).

Các khối của trang tài sản NĐT:

| Khối | Nội dung | Ghi chú P1 |
|---|---|---|
| Đầu trang | Bộ ảnh, tên, địa chỉ, loại, trạng thái (Sắp mở bán, Đang chào bán, Đang giao dịch, Đang thanh lý), **nhãn NQ05** | Làm |
| Khối hành động | Giá token (mUSDC), số token tối thiểu, tiến độ gọi vốn so với soft/hard cap, ngày đóng, nút **Đặt mua**; cảnh báo nếu chưa đủ cấp KYC hoặc thiếu claim cư trú khi NQ05 bật | Làm (Đặt lệnh EIP-712 = P2) |
| Tổng quan đầu tư | Định giá, giá trị chào bán, lợi suất cho thuê dự kiến, phí, % chủ giữ lại, lockup | Làm |
| Tài chính | Tiền thuê năm, chi phí, quỹ dự phòng, dòng tiền | Chỉ phần dự kiến (sổ thu chi = P2) |
| Pháp lý | Tóm tắt GCN (**che số nhạy cảm**), SPV, kết quả checklist pháp lý, chữ ký EIP-712 của Issuer và Compliance | Làm |
| Định giá | Từng báo cáo thẩm định, hiệu lực, lịch sử, so với ước tính AI | Làm |
| Tài liệu | Bản cáo bạch, điều lệ SPV, hợp đồng quản lý; mỗi tệp có hash + nút đối chiếu on-chain | Làm |
| Thị trường | Sổ lệnh | **P2**, chỉ hiện chỗ giữ chỗ |
| Quản trị và công bố | Đề xuất đang mở, quyết định đã thực thi | Làm phần đề xuất (nếu P1-02 đã bật biểu quyết cho tài sản chào bán) |
| Rủi ro | Rủi ro chính + nhắc token là quyền lợi trong SPV | Làm |

Danh sách công khai: ảnh, vị trí, giá token (mUSDC), lợi suất dự kiến, % đã gọi vốn, trạng thái, nhãn NQ05. Trang công khai = trang NĐT nhưng ẩn nút mua.

## Bối cảnh
- Trang hiện tại: `frontend/src/app/dashboard/assets/[id]/page.tsx`; với tài sản hồ sơ nó có `asset.dossier` (`dossier_link` trong `backend/app/api/assets.py` chỉ trả dossier_id, state, offering_id).
- Đợt chào bán: `backend/app/api/offerings.py`; định giá: `backend/app/api/valuation.py`; tài liệu: `PropertyDocument`.

## File được sửa
- `backend/app/api/assets.py` hoặc router mới `backend/app/api/asset_overview.py`: `GET /assets/{id}/overview` (cần đăng nhập) và `GET /public/assets`, `GET /public/assets/{id}` (không cần đăng nhập, chỉ tài sản đã công bố, che dữ liệu nhạy cảm)
- `frontend/src/app/dashboard/assets/[id]/page.tsx` (bố cục lại cho NĐT) + component khối mới
- Trang công khai mới, ví dụ `frontend/src/app/assets/` và `frontend/src/app/assets/[id]/`
- `frontend/src/lib/api.ts`, `frontend/src/i18n/*`
- Test mới: `backend/tests/test_asset_overview_unit.py`

## File KHÔNG được đụng
- `contracts/**`, migration (trừ khi thật cần; ưu tiên không)
- Wizard (P1-03), KYC (P1-04), hợp đồng NQ05 (P1-05)
- Test có sẵn

## Các bước
1. Backend: API tổng hợp gom dossier + offering + SPV + định giá + tài liệu + checklist + đề xuất; che số GCN nhạy cảm; API công khai không lộ dữ liệu riêng tư.
2. Test đỏ → xanh cho API tổng hợp và API công khai (khách không đăng nhập đọc được, không có dữ liệu nhạy cảm).
3. Frontend: trang NĐT theo các khối trên, chuyên nghiệp, dùng `--ds-*`.
4. Danh sách + trang công khai.

## Tiêu chí xong
- [ ] Trang NĐT có đủ các khối P1 trong bảng.
- [ ] Nhãn NQ05 hiện khi đợt/tài sản bật công tắc.
- [ ] Khối hành động cảnh báo khi NĐT chưa đủ cấp KYC / thiếu claim cư trú.
- [ ] Danh sách công khai và trang công khai xem được khi chưa đăng nhập, không lộ dữ liệu nhạy cảm.
- [ ] Giao diện theo "Sổ cái", không giống bản cũ.

## Lệnh test phải pass
```bash
make check-backend
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-07-investor-asset-page (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-07-investor-asset-page.md fully first.

Task: build the investor asset detail page and the public asset list/page described in the package (blocks: header with
gallery, status and NQ05 badge; action block with price in mUSDC, minimum, funding progress vs soft/hard cap, close
date, Subscribe button, warnings for insufficient KYC tier or missing residency claim; investment overview; planned
financials; legal summary with masked certificate numbers, SPV, legal checklist, EIP-712 signatures; valuation reports
and history vs AI estimate; documents with hash and on-chain check; governance proposals; risks). The order-book
"market" block is P2: placeholder only.
Backend: add an aggregate endpoint GET /assets/{id}/overview (logged in) and public endpoints GET /public/assets and
GET /public/assets/{id} (no login, only announced assets, no sensitive data).

Rules:
- Follow TDD: failing backend tests first (new file backend/tests/test_asset_overview_unit.py), then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/**.
- Do not modify, delete, skip or weaken existing tests.
- UI must look professional, using the "Sổ cái" design tokens (--ds-*), light sidebar, app name from APP_NAME ("Địa Số").
  Avoid generic template look: no cream background, no grain overlay, no purple gradients.
- Every new string in VI and EN.
- Run: make check-backend; cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0; make check. Report exact counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
