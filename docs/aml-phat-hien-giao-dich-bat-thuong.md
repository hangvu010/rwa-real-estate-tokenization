# Phát hiện giao dịch bất thường (AML) — TTCS-RWA

Tài liệu này giải thích **chi tiết** cơ chế phát hiện giao dịch bất thường đã cài trong dự án:
vì sao event on-chain mới là sự thật, cách lập chỉ mục log, bộ đặc trưng, rule đỏ kết hợp
Isolation Forest, cách đánh giá trên dữ liệu tổng hợp có nhãn, và cách neo quyết định của
Compliance lên chain (`RiskAnchor`). Mọi số liệu đánh giá tái tạo được bằng
`scripts/train_aml.py`; luồng minh họa với lab đang chạy dùng `scripts/aml_demo.py --live`.

> Chạy huấn luyện / đánh giá: `.venv/bin/python scripts/train_aml.py`
> (không cần chain). Artifact: `backend/data/aml/iforest.joblib` + `meta.json`.

**Nguyên tắc trình bày với giảng viên:** mô hình AI **chỉ gợi ý**. Việc đóng băng ví vẫn
là `AssetToken.setFrozen`, do người giữ `COMPLIANCE_ROLE` bấm, và hash của báo cáo rủi ro
được neo on-chain để chống chối bỏ. Không có đường nào tự đóng băng.

---

## 1. Bài toán

Thị trường token hóa bất động sản trong lab có bốn luồng chuyển token:

| Luồng | Hợp đồng | Event có giá? |
|---|---|---|
| Mua sơ cấp | `PrimarySale.buy` | Có (`Purchased`: amount, cost) |
| Mua thứ cấp | `Marketplace.buy` | Có (`Purchased`: amount, cost; **không** có seller / asset / giá — phải join `Listed`) |
| Chuyển P2P | `AssetToken.transfer` | Không (chỉ `Transfer(from, to, value)`) |
| Chuyển cưỡng chế | `AssetToken.forcedTransfer` | Không — do Compliance thực hiện, **không chấm điểm** như giao dịch thị trường |

Các hành vi AML điển hình cần bắt: giá lệch xa định giá on-chain (`valuationPerToken`),
rửa tiền vòng A→B→A, chu trình 3 ví, ví mới giao dịch dồn, structuring (nhiều lệnh sát
dưới ngưỡng khai báo), và giao dịch đẩy tỷ lệ sở hữu nước ngoài sát trần 30%.

Hệ thống **không** dùng các bảng cache `primary_sales` / `market_listings` làm nguồn
lịch sử: mỗi bảng chỉ giữ **trạng thái hiện tại** (một dòng sale / listing, trường
`remaining` bị ghi đè). `audit_signs` ghi lệnh backend đã ký, nhưng thiếu giao dịch gửi
ngoài API, không có `block.timestamp` chuẩn, và lẫn approve / faucet / cấp vai trò.

**Nguồn sự thật** là event trên chain. `/system/sync-status` và `/system/reconcile` chỉ
đối chiếu *state* (metadata, định giá, inventory, KYC), không lập chỉ mục log. Module AML
thêm lớp đó: `chain_events` + `chain_sync_cursors` (migration 0005).

---

## 2. Lập chỉ mục event

`backend/app/services/aml/indexer.py` gọi `contract.events.<Name>().get_logs` theo từng
hợp đồng, từ `last_block + 1` đến head, chia khối 2000 (an toàn với Besu). Con trỏ tách
theo từng loại event. Các log được khử trùng bằng `(tx_hash, log_index)`.

Event thu thập:

- `AssetToken.Transfer`, `ValuationUpdated`, `Frozen`, `ForcedTransfer`, `ComplianceRulesUpdated`
- `PrimarySale.SaleOpened | Purchased | SaleClosed`
- `Marketplace.Listed | Purchased | Cancelled`
- `IdentityRegistry.Whitelisted | InvestorNationality`

`events_to_trades` (thuần, không RPC) dựng các giao dịch có thể chấm điểm:

1. `MarketPurchased` join `Listed` theo `listingId` → lấy seller, asset, `pricePerToken`.
   Nếu thiếu giá: `price ≈ ceil(cost * 1e18 / amount)` (cùng công thức `quote` của hợp đồng).
2. `PrimaryPurchased` join `SaleOpened` gần nhất của cùng asset để lấy seller / giá.
3. `Transfer` cùng transaction với một lần mua hoặc `ForcedTransfer` bị bỏ (đó là bước
   settlement). `Transfer` từ `address(0)` là mint, bỏ. Các `Transfer` còn lại là P2P.

Sau mỗi `send_signed_tx` thành công, backend gọi hook `on_new_transaction` (best-effort,
lỗi không làm hỏng giao dịch chính). Hook **bỏ qua** nếu chưa có cursor (lần quét đầy đủ
đầu tiên quá chậm nếu chạy giữa request) và chỉ giải mã log của **receipt vừa mined**,
rồi chấm các giao dịch chưa có cảnh báo — không `get_logs` toàn bộ token, không `eth_call`
bổ sung. Compliance bấm **Quét chain & chấm điểm** (`POST /compliance/aml/index`) để quét
bù từ cursor tới head, kể cả giao dịch gửi ngoài API.

Định giá tại thời điểm giao dịch được nội suy từ chuỗi `ValuationUpdated` và nguồn cung
tái tạo từ mint/burn (`Transfer` từ/tới `address(0)`), **không** lấy `valuation` hiện tại.
Tuổi ví lấy mốc sớm hơn giữa lần `Whitelisted(true)` đầu và `Transfer` đầu.

---

## 3. Đặc trưng

Hai nhóm, tính trên cửa sổ 1 giờ / 24 giờ / 7 ngày (theo `block.timestamp`):

**Theo giao dịch:** `price_deviation = |price − valuationPerToken| / valuationPerToken`
(0 nếu P2P hoặc chưa định giá); `log_amount`, `log_cost`; giờ trong ngày; thứ trong tuần;
cờ `is_market` / `is_p2p`; `foreign_share_bps` và dư địa so với trần.

**Theo ví:** số lệnh 1h / 24h; tổng giá trị 24h; số đối tác 7 ngày; tuổi ví (giờ);
cờ ví mới (≤ 24h); tỷ lệ P2P; số lệnh sát ngưỡng khai báo; cờ chu trình 2 cạnh / 3 cạnh;
cờ đảo chiều cùng cặp trong 24h.

Chu trình dùng đồ thị có hướng (`networkx`): A→B rồi B→A (rửa tiền, cùng token, lượng
lệch ≤ 15%, cửa sổ 6 giờ) và A→B→C→A (3 ví). Đây là đặc trưng / rule, không phải GNN.

Danh sách 20 tên đặc trưng nằm trong `backend/app/services/aml/constants.py`
(`FEATURE_NAMES`) và `backend/data/aml/meta.json`.

---

## 4. Bộ phát hiện lai (rule + Isolation Forest)

### 4.1 Rule đỏ (có giải thích)

| Mã | Khi nào | Mức |
|---|---|---|
| `price_deviation` | Lệch giá ≥ 30% so với `valuationPerToken` | cao |
| `velocity` | ≥ 5 lệnh trong 1 giờ | trung bình |
| `wash` | Chu trình A→B→A | cao |
| `cycle3` | Chu trình A→B→C→A | cao |
| `new_wallet_burst` | Ví ≤ 24 giờ tuổi và ≥ 4 lệnh / 24h | cao |
| `structuring` | ≥ 3 lệnh / 24h nằm ở 90–100% ngưỡng 10.000 mUSDC | trung bình |
| `foreign_cap_edge` | `foreignShareBps` ≥ 9000 (sát trần asset, mặc định 30%) | trung bình |
| `odd_hour` | Giờ block 01h–04h UTC | thấp (không tự đẩy vào hàng đợi) |

Rule mức cao/trung bình **luôn** tạo cảnh báo, kể cả khi Isolation Forest cho điểm thấp.
Ngưỡng chỉnh trong `app/core/config.py` / biến môi trường (`AML_PRICE_DEV`, …).

### 4.2 Isolation Forest

Mô hình không giám sát (`sklearn.ensemble.IsolationForest`, 200 cây, `max_samples=256`),
chạy CPU, phù hợp máy 8 GB RAM. Học **chỉ trên giao dịch bình thường** (synthetic). Nhãn
anomaly **không** đưa vào lúc train — chỉ dùng để đánh giá.

Pipeline: `StandardScaler` → Isolation Forest, lưu bằng `joblib`. Ngưỡng là phân vị 2%
của `decision_function` trên tập train (điểm càng thấp càng bất thường). Điểm rủi ro
0–100 đưa lên UI: `50 + 50 * tanh((threshold − raw) / scale)`.

Giải thích **không dùng SHAP** (nặng, khó đóng gói). UI liệt kê rule đã trúng và **top 5
z-score** của đặc trưng so với trung bình / độ lệch tập train (trong `meta.json`).

### 4.3 Lai

Một giao dịch vào hàng đợi nếu *rule mức trung bình/cao* **hoặc** Isolation Forest vượt
ngưỡng. Điểm hiển thị lấy `max(điểm IF, 75)` khi có rule cao, `max(..., 65)` khi có rule
trung bình. Cảnh báo lưu `aml_alerts` (migration 0005), kèm vector đặc trưng, rule, z-score,
`report_hash`.

---

## 5. Dữ liệu tổng hợp và đánh giá

Lab thật quá ít lệnh khớp (vài chục `buyPrimary` / vài `buyListing`) nên không đủ để học
hay đo Precision/Recall. `generator.py` sinh khoảng 8.000 giao dịch sạch (giá dao động
±8% quanh định giá, giờ hành chính, ví đã “già”) rồi **cấy 5 loại anomaly có nhãn**:

1. Lệch giá (0,25× hoặc 2,5–4× `valuationPerToken`)
2. Rửa tiền A→B→A (chỉ nhánh về được gán nhãn)
3. Ví mới dồn lệnh (chỉ từ lệnh thứ 4)
4. Structuring (chỉ từ lệnh sát ngưỡng thứ 3)
5. Chu trình 3 ví (chỉ cạnh đóng)

Kết quả `scripts/train_aml.py` (seed 7, 10.000 bình thường + 2.118 anomaly) — số đầy đủ
trong `docs/aml-metrics.json`:

| Bộ phát hiện | Precision | Recall | F1 | ROC-AUC | PR-AUC | TP/FN/FP/TN |
|---|---:|---:|---:|---:|---:|---|
| Chỉ rule | 0.981 | 1.000 | 0.990 | — | — | 2118/0/42/9958 |
| Chỉ Isolation Forest | 0.845 | 0.514 | 0.639 | 0.846 | 0.690 | 1089/1029/200/9800 |
| Lai (rule ∨ IF) | 0.913 | 1.000 | 0.954 | 0.996 | 0.956 | 2118/0/202/9798 |

Recall lai theo loại: `price_deviation`, `wash`, `cycle3`, `new_wallet_burst`,
`structuring` đều **1.000**.

Nhận xét cho báo cáo: rule thiết kế đúng pattern thì bắt đủ năm loại, Isolation Forest
đơn lẻ yếu hơn (phân phối synthetic vẫn có overlap). Bộ lai giữ recall 100% và ROC-AUC
0,996, đổi lại thêm một số false positive từ IF (precision 0,913 so với 0,981 của
rule-only). Trong sản phẩm, Compliance xem từng cảnh báo — false positive chấp nhận được
hơn bỏ sót rửa tiền.

---

## 6. Neo quyết định on-chain (`RiskAnchor`)

Hợp đồng chỉ làm một việc: người giữ `COMPLIANCE_ROLE` (kiểm qua `IdentityRegistry`) gọi
`anchor(reportHash, account, assetToken, decision, alertId)` và phát event
`DecisionAnchored`. `decision` ∈ {0 bỏ qua, 1 nâng cấp, 2 đóng băng}. Không có mô hình
trên chain, không có `setFrozen` trong contract này.

`reportHash` (off-chain, Python + `eth_abi`) là:

```
keccak256(abi.encode(
  bytes32 txHash,
  uint256 logIndex,
  int256  riskScoreBps,          // round(risk_score * 100)
  bytes32 keccak256(join(sorted(rule_codes), ",")),
  bytes32 keccak256(json.dumps(features, sort_keys=True, separators=(',', ':'))),
  string  modelVersion,
  uint256 blockTimestamp
))
```

Sửa 1 byte trong đặc trưng hoặc đổi điểm là hash đổi. Gas đo trên Foundry (Anvil, `test_complianceCanAnchorAndEmits`): khoảng **49.400 gas**
(ước lượng có phụ phí khung test). Trên lab Anvil đang chạy, một lần `anchor` thật
(cảnh báo rửa tiền #87, 26/11/2026) tốn **31.612 gas**, receipt status 1, một event
`DecisionAnchored` (tx `0x6b49279e0d86838cd3c6318da7b85d651b15098d20587d2547597e5c2709b3e9`).

Đóng băng từ hàng đợi: backend gọi `AssetToken.setFrozen(wallet, true)` (đúng hàm sẵn có,
có `AuditSign` + thông báo), *rồi* mới `RiskAnchor.anchor` với `decision = 2`. Hai giao
dịch tách nhau, đúng nguyên tắc phân lớp.

---

## 7. API và giao diện

Prefix `/compliance/aml` (chỉ Compliance):

- `POST /index` — quét log + chấm điểm giao dịch mới
- `POST /score` — chỉ chấm lại (không quét)
- `GET /alerts?status=` — hàng đợi, sắp theo điểm giảm dần
- `GET /alerts/{id}` — giải thích
- `POST /alerts/{id}/dismiss|escalate|freeze` — quyết định + neo
- `GET /export/aml-alerts.csv`

UI: `/dashboard/aml` (mục “Cảnh báo AML” trong nav Tuân thủ). Mỗi dòng: điểm, loại, ví,
rule, trạng thái. Khung chi tiết: rule đã kích hoạt, top 5 z-score, `reportHash`, mã tx
neo, nút Bỏ qua / Nâng cấp / Đóng băng ví. Không có nút “tự đóng băng”.

---

## 8. Chạy lại trên lab

Cần stack `demo-up` (Anvil hoặc `CHAIN=besu`). Lần đầu sau khi kéo nhánh:

```bash
# WSL
cd ~/ttcs-rwa-week1
git checkout grok/aml-anomaly-detection   # hoặc main sau khi merge
git pull
uv pip install --python .venv/bin/python -r backend/requirements.txt
# scikit-learn, joblib, networkx
CHAIN=besu make demo-up    # hoặc make demo-up  (Anvil)
# demo-up tự deploy RiskAnchor nếu chưa có, và alembic upgrade 0005
```

Minh họa:

```bash
.venv/bin/python scripts/aml_demo.py           # in bảng metric, không cần chain
.venv/bin/python scripts/aml_demo.py --live    # cấy rửa tiền / lệch giá / dồn lệnh, quét, in cảnh báo
```

Sau đó đăng nhập `compliance` / `lab`, mở `/dashboard/aml`.

---

## 9. Giới hạn

- Isolation Forest học từ dữ liệu tổng hợp, không phải sổ cái thật — phân phối lab có thể
  lệch; rule đỏ là lớp an toàn khi demo trên chain.
- `Marketplace.Purchased` thiếu seller/asset: phụ thuộc join `Listed`. Nếu thiếu event
  `Listed` (cursor hỏng), giá/seller có thể trống.
- Tỷ lệ ngoại tại thời điểm giao dịch đang lấy *giá trị hiện tại* của `foreignShareBps`
  (xấp xỉ), không tái dựng từng block.
- Lab chỉ có 10 ví, đa số đã “già”: kịch bản ví mới trên lab thật khó tái hiện trừ khi
  dùng tài sản mới và lệnh dồn (vận tốc vẫn bắt được).
- Chưa bắt OTP cho chuyển P2P; chưa nối MetaMask; chưa tự đóng băng (cố ý).
- `odd_hour` chỉ là tín hiệu phụ (mức thấp).

Hướng mở rộng: ngưỡng thích nghi theo từng tài sản, giải thích SHAP, neo `reportHash` vào
IPFS kèm báo cáo đầy đủ, giám sát luồng mUSDC (Transfer của `MockUSDC`).
