# Đề bài cho coding agent ngoài — P1, P2, P3 (Địa Số / TTCS-RWA)

Bộ đề bài này để giao việc **P1, P2, P3** cho Cursor Agent, Claude Code, Codex CLI hoặc Gemini CLI chạy trong WSL ở `~/ttcs-rwa-week1`.
Mỗi gói là một file `P1-XX-*.md`: nhỏ, chạm ít file, có sẵn prompt tiếng Anh để dán cho agent.

## Nhánh

| Nhánh / tag | Nội dung | Quy tắc |
|---|---|---|
| `main` (`330d4b6`) | Bản cũ hoàn chỉnh để demo | **Không bao giờ đụng vào** |
| `develop` (`63507df`, tag `p0-done`) | P0 đã hoàn chỉnh + các gói P1 đã merge qua PR | Không push thẳng; chỉ nhận qua PR |
| `p1-xx-<tên>`, `p2-xx-<tên>`, `p3-xx-<tên>` | Nhánh của một gói, tách từ `develop` **sau khi** gói trước đã merge | Agent chỉ làm trên nhánh này |

Nếu một nhánh gói bị lỗi hoặc không ưng thì xoá nhánh đó, `develop` và `main` không bị ảnh hưởng. Muốn quay về đúng bản P0: tag `p0-done`.

## Quy trình cho mỗi gói (làm tuần tự, mỗi lần một gói)

```bash
cd ~/ttcs-rwa-week1
git fetch origin
git switch develop
git pull --ff-only origin develop
git switch -c p1-01-legacy-gate          # tên nhánh ghi trong file gói
```

1. Mở agent (Claude / Codex / Gemini) trong thư mục repo, dán **prompt tiếng Anh** ở cuối file gói.
2. Agent đọc `docs/agent-briefs/README.md` + file gói, viết test trước (TDD), rồi code.
3. Bạn tự chạy các lệnh test của gói (bên dưới). Không pass thì bảo agent sửa tiếp, đừng mở PR.
4. Đẩy nhánh: `git push -u origin p1-01-legacy-gate`
5. Nhờ **Gemini review** nhánh (prompt review ở cuối README).
6. Mở PR trên Origin: nhánh gói → **`develop`** (không phải `main`).
7. Merge PR vào `develop` xong mới bắt đầu gói kế tiếp.

**Cấm:** push lên `develop` hoặc `main`; `push --force`; chạy hai gói cùng lúc; sửa test có sẵn cho pass.

## Lệnh test theo lớp

| Lớp | Lệnh (chạy từ gốc repo) |
|---|---|
| Hợp đồng | `make check-contracts` (= `cd contracts && forge test`); Slither: `make slither` |
| Backend (unit) | `make check-backend` (= `cd backend && LAB_MODE=true LAB_API_URL=http://127.0.0.1:1 $(PYTHON) -m pytest -q -k "not Live and not live"`) |
| Frontend | `make check-frontend` (= `cd frontend && npx tsc --noEmit && npx eslint .`), eslint phải **0 warning** |
| Tất cả | `make check` |
| Migration | `make migrate` (cần lab) |
| E2E (cần lab) | `make e2e` (Playwright, `scripts/e2e.sh`, tự bật lab nếu chưa chạy) |
| Bật/tắt lab | `make demo-up` / `make demo-down`; làm lại lab: `make demo-reset` |

Test có chữ `Live` trong tên cần lab đang chạy. Chỉ chạy khi gói yêu cầu, và chạy trên lab mới (trước khi seed dữ liệu demo).
Máy 8 GB RAM: mỗi lần chỉ chạy một việc nặng, tắt lab sau khi dùng.

## Quy ước repo

- **Hợp đồng** (Foundry): `contracts/src/` (ONCHAINID trong `contracts/src/onchainid/`), test `contracts/test/`, deploy `contracts/script/Deploy.s.sol`, địa chỉ trong `deployments/*.json`.
  Đổi hợp đồng thì địa chỉ, ABI và backend phải đổi theo → gói hợp đồng giao trọn cụm cho một agent.
- **Backend** (FastAPI + SQLAlchemy + Alembic): `backend/app/api/` (router), `backend/app/services/`, `backend/app/models/db.py`, migration `backend/alembic/versions/`, test `backend/tests/`.
  Migration mới nhất trên `develop` lúc viết đề bài là **0014** (`0014_audit_anchors.py`) → migration kế tiếp là **0015**. Mỗi gói dùng số kế tiếp sau migration mới nhất **tại thời điểm làm** (xem `ls backend/alembic/versions`).
- **Frontend** (Next.js): trang `frontend/src/app/` (dashboard trong `frontend/src/app/dashboard/`), component `frontend/src/components/`, API client `frontend/src/lib/api.ts`, e2e `frontend/e2e/`.
- **Hệ thiết kế "Sổ cái"**: token CSS `--ds-*` trong `frontend/src/styles/ds.css` (ví dụ `--ds-paper`, `--ds-surface`, `--ds-ink`, `--ds-jade`, `--ds-line`), class `ds-panel`, `ds-btn`, `ds-input`, `ds-link`; component dùng chung `frontend/src/components/ds/` (`primitives.tsx`, `states.ts`, `workflow.tsx`). Menu bên trái màu **sáng**. Không dùng lại nền kem hay lớp nhiễu hạt.
- **Tên app**: hằng số `APP_NAME = "Địa Số"` trong `frontend/src/lib/brand.ts`. Không ghi tên app cứng ở chỗ khác.
- **Song ngữ VI/EN**: chuỗi UI qua `frontend/src/i18n/translations.ts` (`UI_STRINGS`, dạng `"key": { vi, en }`) hoặc các map `en_*.ts`; đổi ngôn ngữ qua `frontend/src/context/LanguageContext.tsx`. Chuỗi mới phải có cả VI và EN.
- **Quyết định đã chốt**: giữ mUSDC (MockUSDC); giá mặc định 50 mUSDC/token; công tắc NQ05 "chỉ NĐT nước ngoài" theo từng đợt, mặc định tắt; ONCHAINID đầy đủ (ERC-3643).
- **Máy trạng thái + nhật ký băm**: xem `docs/may-trang-thai-nhat-ky.md`. Mọi chuyển trạng thái phải qua service `workflow` để được ghi nhật ký.

## Phân việc

| Gói | Tên | Agent chính | Dự phòng | Vì sao |
|---|---|---|---|---|
| P1-01 | Chặn API tạo tài sản kiểu cũ (chỉ admin/lab) | Codex | Gemini | Backend + pytest gọn, tự khép kín |
| P1-02 | Biểu quyết và định giá cho tài sản chào bán | Codex | Gemini | Backend vừa + script deploy; nhiều pytest; không sửa contracts/src |
| P1-03 | Wizard hồ sơ 7 bước đúng đặc tả | Gemini | Codex | Nhiều file backend + frontend, Gemini có ngữ cảnh dài |
| P1-04 | KYC nhiều cấp: wizard onboarding NĐT | Gemini | Codex | Backend + frontend, nhiều màn |
| P1-05 | NQ05 khi chuyển token (AssetToken) | **Claude** | Codex | Hợp đồng + tuân thủ, ngắn nhưng quan trọng |
| P1-06 | Liên kết nhiều ví vào một ONCHAINID | Gemini | Codex | Backend + frontend; bảo mật chữ ký ví nhưng không sửa hợp đồng (Claude đã nhận P1-05) |
| P1-07 | Trang tài sản phía NĐT + danh sách công khai | Gemini | Codex | Frontend nhiều khối + API tổng hợp |
| P1-08 | Vai trò mới: Thẩm định viên, Quản lý vận hành, Kiểm toán | Gemini | Codex | Phân quyền nhiều file backend + menu frontend |
| P1-09 | Faucet mUSDC chỉ trong lab | Codex | Gemini | Nhỏ, backend |

Thứ tự làm: **P1-01 → P1-09 theo số**, mỗi lần một gói.

Phụ thuộc:
- P1-03 (wizard lưu thêm trường hồ sơ) nên xong trước P1-07 (trang NĐT hiện lại các trường đó).
- P1-05 (cờ NQ05 trên token) nên xong trước P1-07 (nhãn NQ05 của tài sản).
- P1-04 (wizard KYC 5 bước) trước P1-06 (bước 5 "liên kết ví").
- P1-02 (biểu quyết cho tài sản chào bán) trước P1-07 (khối Quản trị).

Vì sao chia như vậy:
- **Gemini Pro** (trả phí, hạn mức lớn, ngữ cảnh dài): nhận nhiều gói nhất, gồm các gói nhiều file backend + frontend (P1-03, P1-04, P1-06, P1-07, P1-08), và làm **người review thứ hai** cho nhánh của agent khác trước khi mở PR.
- **Claude** (bản miễn phí, rất ít lượt): chỉ 1 gói ngắn, quan trọng về hợp đồng/tuân thủ (P1-05).
- **Codex** (bản miễn phí, giới hạn): các gói backend + pytest vừa và tự khép kín (P1-01, P1-02, P1-09).

## Phân việc P2

| Gói | Tên | Agent chính | Dự phòng | Phụ thuộc | Đặc tả |
|---|---|---|---|---|---|
| P2-01 | Hợp đồng `OrderSettlement` (DvP, EIP-712, khớp một phần, phí 0,5%, thuế 0,1%, biên độ giá) | Cursor | Claude | Toàn bộ P1 (nhất là P1-05) | F5 bước 4–5 |
| P2-02 | Sổ lệnh ngoài chuỗi + khớp lệnh (backend) | Cursor | Codex | P2-01 | F5 bước 1–3, 5 |
| P2-03 | Màn "Giao dịch" 2 tab + khối Thị trường trang NĐT | Gemini | Cursor | P2-02 | Màn NĐT "Giao dịch" |
| P2-04 | Marketplace: thuế 0,1% + token escrow vẫn được biểu quyết; tắt chuyển P2P | Cursor | Claude | P2-01 (không phụ thuộc P2-02/03) | F5 bước 6, hàng "Thuế" |
| P2-05 | Vận hành: hợp đồng thuê, sổ thu chi, quỹ dự phòng, sự cố | Gemini | Cursor | P1-08 | F6 bước 1–3 |
| P2-06 | Báo cáo kỳ ký xác nhận + phân phối Merkle có thuế khấu trừ | Cursor | Codex | P2-05 | F6 bước 4–6 |
| P2-07 | Mẫu đề xuất biểu quyết nghiệp vụ (ủng hộ, thảo luận, ngưỡng theo loại) | Gemini | Cursor | P1-02 | F7 |

## Phân việc P3

| Gói | Tên | Agent chính | Dự phòng | Phụ thuộc | Đặc tả |
|---|---|---|---|---|---|
| P3-01 | Hợp đồng `RedemptionVault` (mua lại, thanh lý, redeem, burn) | Cursor | Claude | P2-07 | F8, F3 bước 5 |
| P3-02 | Sự kiện doanh nghiệp: backend + màn "Mua lại / thanh lý" + máy trạng thái liquidating | Gemini | Cursor | P3-01, P2-07 | F8 |
| P3-03 | Công bố thông tin định kỳ và bất thường | Codex | Gemini | P2-05, P2-06, P2-02 (halt) | F9 bước 1–2 |
| P3-04 | Khiếu nại: phiếu, SLA, hàng đợi Compliance | Codex | Gemini | P1-08 | F9 bước 3 |
| P3-05 | Đóng băng/cưỡng chế có mã lý do + căn cứ; cổng Kiểm toán | Gemini | Codex | P1-08, P2-01/P2-02, P3-02 | F9 bước 4–5 |
| P3-06 | E2E Playwright toàn luồng + rà soát giao diện cuối | Gemini | Cursor | Tất cả gói trên | Lộ trình P3 |

**Thứ tự làm đề xuất (tuần tự, mỗi lần một gói, merge vào `develop` xong mới tạo nhánh gói sau):**
P1-01 … P1-09 → **P2-01 → P2-02 → P2-03 → P2-04 → P2-05 → P2-06 → P2-07** → **P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06**.

Vì sao:
- **Cursor** (Pro Student, agent vẫn chạy khi hết usage Grok Bot): các gói hợp đồng và backend lõi của sổ lệnh (P2-01, P2-02, P2-04, P2-06, P3-01).
- **Claude** (bản miễn phí, ít lượt): chỉ dự phòng cho gói hợp đồng.
- **Gemini Pro**: gói nhiều màn hình / nhiều file (P2-03, P2-05, P2-07, P3-02, P3-05, P3-06) và review nhánh.
- **Codex** (bản miễn phí): gói backend nhỏ tự khép kín (P3-03, P3-04).

Quy ước riêng cho P2/P3:
- **Migration**: mỗi gói dùng số kế tiếp sau migration mới nhất trong `backend/alembic/versions/` lúc làm (P1-03 dự kiến 0015, P1-04/P1-06 có thể dùng thêm). Không ghi cứng số trong brief P2/P3.
- **Thuế cổ tức**: mức khấu trừ **chưa chốt** ("cần xác minh") → P2-06 để cấu hình được, mặc định 0.
- **Thuế chuyển nhượng TNCN 0,1%**: thu từ người bán, cả sổ lệnh (P2-01) và escrow (P2-04).
- **Giá khớp sổ lệnh**: = giá lệnh bán (cố định trong `OrderSettlement`).
- **DocumentRegistry**: `attest` chỉ nhận purpose `ISSUER_ATTEST` / `COMPLIANCE_REVIEW`; báo cáo kỳ và công bố phân loại bằng `docType`, không sửa hợp đồng.

## Prompt review cho Gemini (dán khi review nhánh của agent khác, trước khi mở PR)

```text
You are a strict code reviewer for the repo "Địa Số" (TTCS-RWA). Review the branch <BRANCH> against its work package.

1. Read docs/agent-briefs/README.md and docs/agent-briefs/<PACKAGE_FILE>.
2. Run: git fetch origin && git diff origin/develop...origin/<BRANCH> --stat && git diff origin/develop...origin/<BRANCH>
3. Check:
   - Every acceptance criterion in the package is met. List each criterion with PASS / FAIL / UNCLEAR and evidence (file:line).
   - Only files in "Files allowed to change" were modified. Flag any file in "Files NOT to touch".
   - Tests were not weakened, skipped, deleted or loosened to pass (compare assertions and fixtures).
   - New behaviour has new tests (TDD). Migrations are numbered correctly and reversible.
   - State-machine transitions go through the workflow service and are written to the hash-chained audit log.
   - Access control: roles are checked server-side; no new way to bypass dossier/KYC approval.
   - UI: uses the "Sổ cái" design tokens (--ds-*), light sidebar, app name from APP_NAME ("Địa Số"), every new string has VI and EN.
   - Decisions kept: mUSDC, default price 50 mUSDC, NQ05 toggle per offering default off.
4. If the lab/tools are available, run: make check   (and make slither if contracts changed). Report the exact pass/fail counts.
5. Do NOT modify code, do NOT commit, do NOT push.

Output in Vietnamese:
- Kết luận: ĐẠT / CẦN SỬA / KHÔNG ĐẠT
- Bảng tiêu chí: tiêu chí | PASS/FAIL/UNCLEAR | bằng chứng
- Lỗi theo mức độ: chặn merge / nên sửa / góp ý (file:line + cách sửa)
- Kết quả test (số pass/fail) nếu đã chạy
```
