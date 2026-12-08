# P3-06 — E2E Playwright toàn luồng + rà soát giao diện cuối

- **Nhánh:** `p3-06-e2e-ui-review`
- **Agent chính:** Gemini · **Dự phòng:** Cursor
- **Lớp:** e2e (Playwright) + sửa giao diện nhỏ; không thêm tính năng
- **Phụ thuộc:** **tất cả** P1, P2, P3-01..P3-05 đã merge. Đây là gói cuối.

## Mục tiêu
Đặc tả, phần lộ trình P3: "Rồi chạy unslop-anything và e2e Playwright cho toàn bộ luồng, kể cả ký lệnh và settle."
1. **E2E toàn luồng** trên lab mới (theo thứ tự nghiệp vụ):
   - Issuer tạo hồ sơ 7 bước → Compliance duyệt pháp lý → Admin duyệt niêm yết → token hóa → lên lịch đợt chào bán (giá mặc định 50 mUSDC, NQ05 tắt).
   - NĐT KYC → đặt mua → đợt đạt soft cap → tất toán → NĐT nhận token.
   - **Sổ lệnh**: NĐT A ký lệnh bán, NĐT B ký lệnh mua → khớp → `settle` on-chain → kiểm phí 0,5% + thuế 0,1%, số dư hai bên, trạng thái lệnh "Khớp hết". Thêm một ca khớp một phần và một ca hủy.
   - Kênh phụ escrow: niêm yết → mua → thuế 0,1%.
   - Vận hành: ghi thu chi → báo cáo kỳ → Issuer + Auditor ký → phân phối Merkle → NĐT nhận.
   - Biểu quyết: đề xuất "Cải tạo lớn" → ủng hộ → thảo luận (tua thời gian lab) → bỏ phiếu → thực thi.
   - Công bố bất thường kèm dừng giao dịch → đặt lệnh bị từ chối → mở lại.
   - Khiếu nại: NĐT gửi → Compliance xử lý → giải quyết.
   - Mua lại: Issuer tạo + nạp → NĐT chào → phân bổ → nhận mUSDC, token burn.
   - Thanh lý (ca riêng): biểu quyết bán → ForSale → nạp tiền → NĐT redeem.
   - Kiểm toán: auditor xem nhật ký, đối chiếu chain–DB không lệch, xuất CSV.
   - NQ05 (ca riêng): đợt bật NQ05 → NĐT trong nước bị chặn đặt mua và bị chặn nhận token qua sổ lệnh.
2. **Rà soát giao diện** các màn mới của P2/P3 cho nhất quán với hệ "Sổ cái": cùng token `--ds-*`, cùng component `frontend/src/components/ds/`, số căn phải + tabular-nums, trạng thái dùng badge chung (`states.ts`), không còn chuỗi chỉ có một ngôn ngữ, không còn bố cục kiểu mẫu chung chung (lưới thẻ đều nhau, gradient, icon trang trí thừa), menu trái sáng, tên app chỉ từ `APP_NAME`, không nền kem/nhiễu hạt. Chỉ sửa trình bày, **không đổi hành vi**.

## Bối cảnh
- E2E: `frontend/e2e/rwa.spec.ts`, helper `frontend/e2e/lab.ts`, `frontend/e2e/wallet.ts`; `make e2e` (`scripts/e2e.sh`, tự bật lab).
- Ghi chú lab: sau `evm_increaseTime` đồng hồ Anvil chạy trước đồng hồ thật; e2e dùng đồng hồ chuỗi của lab cho "giờ mở" (xem `frontend/e2e/lab.ts`). Chạy trên lab mới, trước khi seed dữ liệu demo.
- Máy 8 GB RAM: một việc nặng một lúc, tắt lab sau khi chạy (`make demo-down`).

## File được sửa
- `frontend/e2e/*.spec.ts` (thêm file mới, ví dụ `frontend/e2e/full-flow.spec.ts`), helper `frontend/e2e/lab.ts`, `wallet.ts` (chỉ thêm hàm)
- Sửa trình bày nhỏ trong các trang P2/P3 (`frontend/src/app/dashboard/**`, `frontend/src/components/**`, `frontend/src/i18n/*`)

## File KHÔNG được đụng
- `contracts/**`, `backend/**` (nếu e2e lộ lỗi backend/hợp đồng: **ghi lại trong báo cáo**, không tự sửa trong gói này; mở gói sửa riêng)
- Ca e2e có sẵn (không sửa/xóa)

## Tiêu chí xong
- [ ] Có e2e mới cho từng luồng trong danh sách mục 1 (có thể nhiều file); mỗi luồng là một `test` riêng có tên rõ.
- [ ] Ca sổ lệnh kiểm phí 0,5%, thuế 0,1%, số dư hai bên và trạng thái lệnh; có ca khớp một phần và ca hủy.
- [ ] Ca NQ05 chứng minh NĐT trong nước bị chặn.
- [ ] `make e2e` xanh trên lab mới (ghi số pass/fail); ca cũ không đổi.
- [ ] Rà soát giao diện: diff chỉ đổi trình bày (CSS/class/chuỗi i18n/bố cục), không đổi logic gọi API.
- [ ] Không còn chuỗi UI chỉ có VI hoặc chỉ có EN ở các màn P2/P3.
- [ ] `tsc`/`eslint` 0 lỗi, 0 warning.

## Lệnh test phải pass
```bash
cd frontend && npx tsc --noEmit && npx eslint . --max-warnings=0
make check
make e2e        # cần lab mới
make demo-down
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p3-06-e2e-ui-review (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P3-06-e2e-full-flow-ui-review.md fully first.

Task: final package, after all P1/P2/P3 packages are merged.
1. Add Playwright e2e tests (new files under frontend/e2e/, reuse lab.ts and wallet.ts helpers) for every flow listed in
   the package: dossier -> offering -> settlement; order book sign/match/settle with fee 0.5% and tax 0.1% checks, partial
   fill, cancel; escrow listing with tax; operations -> period report signed by issuer and auditor -> Merkle distribution
   -> claim; governance renovation proposal with second, discussion (lab time travel), vote, execute; extraordinary
   disclosure with trading halt; complaint ticket; buyback with burn; liquidation redeem; auditor reconciliation and CSV
   export; NQ05 offering blocking a domestic investor.
2. UI consistency pass on all P2/P3 screens: "Sổ cái" tokens (--ds-*), shared ds components and status badges,
   right-aligned tabular numbers, VI+EN for every string, light sidebar, APP_NAME only, no cream background/grain, no
   generic template look (uniform card grids, gradients, decorative icons). Presentation-only changes.

Rules:
- Do not touch contracts/** or backend/**. If e2e reveals a backend/contract bug, document it; do not fix it here.
- Do not modify or delete existing e2e cases.
- Run on a fresh lab: make check; make e2e; then make demo-down. Report exact pass/fail counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, bugs found, open issues.
```
