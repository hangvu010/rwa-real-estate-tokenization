# P1-02 — Biểu quyết và định giá cho tài sản chào bán

- **Nhánh:** `p1-02-governance-valuation`
- **Agent chính:** Codex · **Dự phòng:** Gemini
- **Lớp:** backend (+ có thể hợp đồng), pytest, forge

## Mục tiêu
Tài sản phát hành qua hồ sơ P0 (token tạo bởi `OfferingAssetFactory`) phải bật được biểu quyết và dùng được các màn định giá giống tài sản cũ.

## Bối cảnh (đã kiểm tra trên `develop`)
- `deployments/*.json` có khoá `OfferingAssetFactory`: đây là **một bản triển khai thứ hai của `AssetFactory`** (`contracts/script/Deploy.s.sol`, `new AssetFactory(...)`).
- `AssetGovernanceFactory.createGovernance` (`contracts/src/AssetGovernanceFactory.sol` ~dòng 116) kiểm tra `assetFactory.isAsset(asset)`, với `assetFactory` là **immutable** trỏ tới factory cũ → tài sản chào bán bị revert `NotAnAsset`.
- Backend `backend/app/api/governance.py`: `/governance/assets` trả `supports_votes` và `/governance/assets/{id}/enable` cũng chỉ hỏi factory cũ → giao diện báo "Tạo từ AssetFactory cũ, không có phiếu theo snapshot".
- Định giá: khi token hóa hồ sơ, backend đã ghi định giá thẩm định lên `AssetToken.updateValuation`. Cần kiểm tra các API `backend/app/api/valuation.py` (danh sách, chi tiết, `relay`, `sync-token`, thẩm định viên ký) có chạy đúng với tài sản chào bán không (RealEstate liên kết qua `AssetDossier.real_estate_id`).

## Hướng xử lý
- **Ưu tiên không sửa hợp đồng đã triển khai:** deploy một `AssetGovernanceFactory` thứ hai trỏ tới `OfferingAssetFactory` (cùng deployer), ghi địa chỉ vào `deployments/*.json` (khoá mới, ví dụ `OfferingAssetGovernanceFactory`), backend chọn factory theo nguồn gốc token.
- Nếu thấy bắt buộc sửa hợp đồng: dừng lại, ghi rõ lý do trong báo cáo (phần này để dành cho Claude).

## File được sửa
- `backend/app/api/governance.py`, `backend/app/services/governance.py`
- `backend/app/api/valuation.py` (chỉ nếu phát hiện lỗi với tài sản chào bán)
- `contracts/script/Deploy.s.sol` (thêm bản governance factory cho OfferingAssetFactory) và `deployments/*.json`
- Test mới: `backend/tests/test_offering_governance_unit.py`, `contracts/test/` nếu đổi script deploy
- `frontend/src/app/dashboard/governance/page.tsx` chỉ để sửa thông báo sai (nếu có)

## File KHÔNG được đụng
- `contracts/src/**` (không sửa hợp đồng)
- `OfferingEscrow`, máy trạng thái hồ sơ/đợt chào bán, nhật ký kiểm toán
- API cũ trong P1-01; test có sẵn

## Các bước
1. Viết test đỏ: tài sản chào bán hiện `supports_votes = true` và bật được biểu quyết.
2. Deploy/ghi nhận governance factory thứ hai; backend chọn đúng factory.
3. Kiểm tra luồng định giá cho tài sản chào bán; viết test cho lỗi tìm thấy; sửa.
4. Chạy forge + pytest.

## Tiêu chí xong
- [ ] Bật biểu quyết, tạo đề xuất, bỏ phiếu được cho tài sản chào bán (có test).
- [ ] Tài sản cũ vẫn hoạt động như trước.
- [ ] Định giá (danh sách, báo cáo thẩm định, relay/sync) chạy với tài sản chào bán (có test).
- [ ] Không sửa `contracts/src/**`.

## Lệnh test phải pass
```bash
make check-contracts
make check-backend
make check
```

## Prompt (dán cho agent)
```text
You are working in the repo "Địa Số" (TTCS-RWA), branch p1-02-governance-valuation (created from develop).
Read docs/agent-briefs/README.md and docs/agent-briefs/P1-02-governance-valuation-offering-assets.md fully first.

Task: make governance (voting) and valuation work for assets issued through the P0 dossier flow. Those tokens are
created by "OfferingAssetFactory", which is a second deployment of AssetFactory. AssetGovernanceFactory checks
assetFactory.isAsset(asset) on an immutable reference to the OLD factory, so offering assets revert NotAnAsset, and the
backend /governance endpoints report supports_votes=false for them.

Preferred approach: do NOT modify contracts/src. Deploy a second AssetGovernanceFactory bound to OfferingAssetFactory in
contracts/script/Deploy.s.sol, record it in deployments/*.json under a new key, and make the backend pick the right
governance factory depending on which factory created the token. Then verify the valuation endpoints
(backend/app/api/valuation.py) for offering assets and fix any bug you find.

Rules:
- Follow TDD: failing tests first, then code.
- Only change files listed under "Files allowed to change". Do not touch contracts/src/**.
- Do not modify, delete, skip or weaken existing tests.
- If a contracts/src change seems unavoidable, stop and explain why in your report.
- Run: make check-contracts && make check-backend && make check . Report exact pass/fail counts.
- Commit on this branch. Do NOT push to develop or main, never force-push.
Finish with: summary, files changed, test output, open issues.
```
