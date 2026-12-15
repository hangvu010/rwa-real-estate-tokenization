# P0 backend: mô hình dữ liệu, máy trạng thái và nhật ký kiểm toán

Mã: `backend/app/services/workflow.py` (luật), `backend/app/api/workflow.py` (API `/workflow/...`), bảng mới ở migration `0013`. Kiểm thử: `backend/tests/test_workflow_unit.py`.

## Bảng mới

| Bảng | Nội dung |
|---|---|
| `asset_dossiers` | Hồ sơ tài sản: thông tin, số + SHA-256 GCN, checklist pháp lý, định giá + hạn, tổng cung tối đa, trạng thái. |
| `spvs` | SPV của từng hồ sơ (tên, mã số doanh nghiệp, điều lệ hash, ví nhận tiền, `pending/registered`). |
| `offerings` | Điều khoản đợt chào bán (bản sao `OfferingEscrow.Terms`): giá (mặc định 50 mUSDC), soft/hard cap, hạn mức bậc 1/2, cửa sổ bán, NQ05, phí, phần giữ lại + lockup. |
| `investor_profiles` | Trạng thái KYC, bậc (0/1/2), quốc gia cư trú, hạn KYC, số lần bị từ chối, khóa 30 ngày, địa chỉ ONCHAINID. |
| `state_transitions` | Nhật ký chuyển trạng thái, nối chuỗi hash SHA-256. |

## Máy trạng thái

Chỉ các cạnh dưới đây được phép; mọi bước khác bị API từ chối (409). `system` = kết quả từ chuỗi (đồng bộ sự kiện), không vai trò người dùng nào (kể cả admin) yêu cầu được.

**Hồ sơ tài sản**

| Từ | Sang | Ai | Điều kiện |
|---|---|---|---|
| draft, needs_info | submitted | Issuer (chủ hồ sơ) | Đủ thông tin, GCN + hash, diện tích, tổng cung, có SPV |
| submitted | legal_review | Compliance | |
| legal_review | needs_info | Compliance | Có lý do |
| legal_review | listing_review | Compliance | Checklist pháp lý đạt hết, định giá còn hạn, SPV đã đăng ký |
| listing_review | approved / legal_review | Admin | Trả lại cần lý do |
| approved | offering | Issuer | Có đợt chào bán đã công bố (`scheduled`) |
| offering | operating / offering_failed / approved | system | Đợt thành công / thất bại / bị hủy |
| operating | liquidating → closed | Admin | Có lý do (biểu quyết, burn, giải thể SPV) |
| mọi bước trước approved | rejected | Compliance | Lý do + mã lý do |

**Đợt chào bán**: draft → scheduled (Issuer; mở bán cách lúc công bố ≥ `OFFERING_NOTICE_DAYS`, mặc định 15 ngày; tài sản đã duyệt; không có đợt khác đang chạy) → open (system) ↔ paused (Compliance, có lý do) → succeeded → settled / failed (system); hủy (Issuer hoặc Compliance, có lý do) từ draft/scheduled/open/paused.

**KYC nhà đầu tư**: none/rejected/expired/revoked → pending (NĐT, không bị khóa) → approved (Compliance, bắt buộc bậc 1/2; hạn 365 ngày; cư trú mặc định 704) hoặc rejected (lý do + mã; lần thứ 3 khóa 30 ngày); approved → expired (system) hoặc revoked (Compliance, lý do + mã). Đổi bậc 1 ↔ 2: `POST /workflow/kyc/{id}/tier` (Compliance, có lý do), ghi nhật ký `kyc_tier`.

## Nhật ký kiểm toán

Mỗi lần chuyển trạng thái ghi một dòng: loại + id đối tượng, trạng thái trước/sau, người (id, vai trò hoặc `system`), lý do, mã lý do, hash tệp đính kèm, mã giao dịch, thời điểm (UTC), `prev_hash`, `entry_hash = sha256(prev_hash + các trường)`. `GET /workflow/audit/verify` tính lại cả chuỗi và chỉ ra dòng đầu tiên bị sửa hoặc mất. Hash cuối chuỗi có thể neo lên `RiskAnchor` định kỳ (việc tiếp theo).

## Chưa làm ở PR này

- Đồng bộ sự kiện `OfferingEscrow` → các bước `system` (sales v2).
- Bỏ API `/mint`, `sales.py` v2, `kyc.py` phát/thu hồi claim ONCHAINID.
- Giao diện (PR frontend).

## Neo đầu nhật ký lên chain (RiskAnchor.anchorAudit)

Chuỗi băm trong `state_transitions` phát hiện việc sửa một bản ghi, nhưng người có quyền ghi DB vẫn có thể sửa rồi tính lại toàn bộ chuỗi. Vì vậy compliance định kỳ neo **đầu chuỗi** lên `RiskAnchor`:

- `POST /workflow/audit/anchor` (compliance): kiểm tra chuỗi cục bộ còn nguyên, rồi gửi `anchorAudit(entry_hash của bản ghi mới nhất, số bản ghi)` bằng khóa compliance. Lưu vào bảng `audit_anchors` (migration 0014). Từ chối khi nhật ký rỗng, khi không có bản ghi mới, hoặc khi chuỗi đã hỏng.
- Hợp đồng chỉ nhận số bản ghi tăng dần (`StaleAudit`), lưu `latestAudit = (head, entries, anchoredAt)` và phát `AuditHeadAnchored(head, entries, officer, index)`.
- `GET /workflow/audit/anchor` (compliance/admin): `chain_ok` (chuỗi cục bộ), `matches` (bản ghi thứ `entries` vẫn có đúng `entry_hash` đã neo), `entries_since_anchor`, lịch sử neo. Sửa lịch sử rồi tính lại băm vẫn làm `matches = false`.

Lab đã chạy từ trước bản này có RiskAnchor cũ (không có `anchorAudit`): API trả 409 `contract_outdated`, cần `make demo-reset` để triển khai lại.
