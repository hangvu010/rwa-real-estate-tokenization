# Định giá bằng AI + oracle thẩm định viên (EIP-712)

Tài liệu này mô tả cải tiến số 3 của đồ án: mỗi bất động sản đã token hóa có một **giá thẩm định on-chain**. Giá này do thẩm định viên có giấy phép ký, mô hình AI chạy offline chỉ đưa ra con số tham chiếu kèm khoảng sai số và giải thích từng yếu tố.

Tóm tắt:

- **AI** (`backend/app/services/valuation/`): hồi quy ridge trên log(giá), học từ **dữ liệu tin rao bán thật** (Tinix, Hugging Face, CC BY-NC 4.0). Kết quả gồm ước tính điểm, khoảng 80% và 90% (split conformal), đóng góp của từng yếu tố (cộng đúng bằng ước tính), và mã băm sha256 của file mô hình.
- **Oracle** (`contracts/src/ValuationOracle.sol`): thẩm định viên ký kiểu dữ liệu `Appraisal` (EIP-712). Ai cũng nộp hộ được. Hợp đồng kiểm chữ ký, nonce, hạn hiệu lực, giấy phép và vai trò. Hỗ trợ M-of-N thẩm định viên (lấy trung vị), và **gắn cờ** khi giá nằm ngoài khoảng AI mà chưa có ý kiến thứ hai.
- **Dùng ở đâu**: đề xuất rao bán (governance) bị chặn on-chain nếu không có giá thẩm định còn hạn, không bị gắn cờ. Bán sơ cấp bị backend chặn nếu giá lệch quá ±20%. Thị trường thứ cấp chỉ cảnh báo (±30%). Issuer có thể chép giá thẩm định vào `AssetToken.valuation`.

## 1. Giải thích bằng lời thường

Hãy hình dung căn hộ 75 m² ở Quận 7 được token hóa thành 1.000 token. Trước khi rao bán, cần biết căn hộ đáng giá bao nhiêu.

1. **Máy ước lượng.** Mô hình đã học từ hơn 140.000 tin rao bán ở Hà Nội và TP.HCM. Nó trả lời: khoảng 4,54 tỷ, 80% số căn tương tự nằm trong 2,82–7,30 tỷ. Loại hình căn hộ kéo giá xuống 43% so với tin đăng trung bình, Quận 7 kéo xuống 4,6%, v.v.
2. **Người chịu trách nhiệm ký.** Thẩm định viên có giấy phép xem căn hộ thật, rồi ký một "phiếu thẩm định" điện tử: giá, số liệu AI họ đã tham chiếu, mã băm mô hình, mã băm báo cáo (báo cáo nằm trên IPFS), ngày ký, hạn hiệu lực, và một số dùng một lần (nonce).
3. **Ai cũng mang phiếu lên chuỗi được.** Hợp đồng không tin người mang phiếu, chỉ tin chữ ký. Phiếu giả, phiếu hết hạn, phiếu dùng lại, phiếu của người bị đình chỉ đều bị từ chối.
4. **AI là chuông báo, không phải trọng tài.** Nếu thẩm định viên ký giá nằm ngoài khoảng của AI, giá vẫn được ghi nhưng bị **gắn cờ**. Muốn rao bán, cần thêm một thẩm định viên độc lập xác nhận.
5. **Biểu quyết rao bán** chỉ thực thi được khi có giá thẩm định còn hạn và không bị gắn cờ. Điều này do hợp đồng kiểm vào lúc thực thi, không phải do backend.

## 2. Kiến trúc

```
Người dùng (trang Định giá)                     Thẩm định viên (ví riêng hoặc khóa lab)
   │ POST /valuation/estimate                         │ ký EIP-712 Appraisal
   ▼                                                  ▼
Backend: mô hình ridge (JSON, sha256) ──► ai_valuations (DB)     appraisals (DB, chữ ký, trạng thái)
   │                                                  │ báo cáo JSON ──► IPFS (CID + sha256)
   └──────────────────────────► POST /valuation/assets/{id}/relay (ai đăng nhập cũng gọi được)
                                                      ▼
                                  ValuationOracle.submitAppraisals(appraisals[], signatures[])
                                     kiểm: tài sản, mô hình, trường số, hạn, chữ ký, thứ tự người ký,
                                           vai trò + giấy phép, nonce, chống quay lui
                                     ghi: trung vị, cờ, hạn hiệu lực ──► sự kiện ValuationRecorded
                                                      │
          ┌───────────────────────────────────────────┼──────────────────────────────┐
          ▼                                           ▼                              ▼
 Đề xuất rao bán: timelock gọi           Bán sơ cấp: backend so giá        Thị trường: cảnh báo
 requireFreshAppraisal(token) trước      với giá thẩm định (±20%)          nếu lệch hơn ±30%
 setStatus(ForSale) — on-chain
```

Sổ thẩm định viên do quản trị nền tảng giữ: cấp quyền là `DEFAULT_ADMIN_ROLE`, sau bàn giao là AdminTimelock (multisig 2-of-3 + chờ 120 giây). Đình chỉ là `GUARDIAN_ROLE` (AdminMultisig), chạy ngay khi đủ 2 chữ ký. Đây là cùng mô hình "thu hồi nhanh, cấp chậm" của PR #19.

## 3. Vì sao oracle + con người, không để AI một mình

| Câu hỏi | AI một mình | Oracle + thẩm định viên |
|---|---|---|
| Ai chịu trách nhiệm pháp lý nếu giá sai? | Không ai. Một mô hình không có giấy phép thẩm định giá. | Thẩm định viên có giấy phép, ký bằng khóa riêng. Chữ ký là bằng chứng không chối được. |
| Mô hình có thấy căn hộ thật không? | Không. Không biết hiện trạng, nội thất, hướng, tranh chấp. | Thẩm định viên khảo sát thực địa, ghi vào báo cáo (IPFS, sha256 nằm trong chữ ký). |
| Độ chính xác | Trung vị sai số 23–25% trên dữ liệu chưa thấy. Đủ để báo động, không đủ để định giá một tài sản cụ thể. | Con người quyết định. AI giúp phát hiện con số bất thường. |
| Dữ liệu học | Giá rao bán, không phải giá giao dịch, nên thường cao hơn giá chốt. | Thẩm định viên dùng giá giao dịch và hồ sơ pháp lý. |
| Chạy on-chain được không? | Không thực tế: 225 trọng số dấu phẩy động. Chain không kiểm chứng được mô hình có chạy đúng hay không. | Chỉ cần kiểm chữ ký (ecrecover, khoảng 3k gas). Mã băm mô hình được ký kèm, ai cũng chạy lại được offline. |
| Bị thao túng | Ai điều khiển backend thì điều khiển giá. | Muốn ghi giá giả cần khóa của thẩm định viên đang có quyền. Muốn gỡ cờ cần thêm một thẩm định viên nữa. Multisig đình chỉ được ngay. |

Vì vậy AI chỉ là **chuông báo**: nó không chặn được giá, nhưng một giá lệch khỏi khoảng AI bắt buộc phải có thêm một người xác nhận. Kiến trúc này giống cách các oracle giá trong DeFi tách nguồn dữ liệu (ở đây là con người có giấy phép) khỏi lớp tổng hợp và kiểm tra (hợp đồng).

## 4. Thẻ mô hình (model card)

**Phiên bản:** `valuation-ridge-v1`. **Mã băm:** `0x9b1d8b23923c88025211539935f8bdf0ac6fa29e1f45ec46440dcef2de8fb7f3` (sha256 của file `backend/app/services/valuation/model/valuation-ridge-v1.json`). Không dùng pickle: file JSON chứa trọng số, đặc tả đặc trưng, lượng tử conformal và số đo. Sửa một trọng số thì mã băm đổi, và mọi chữ ký tham chiếu mã cũ vẫn chỉ đúng mô hình cũ.

### Dữ liệu (nguồn gốc, không bịa)

- **Nguồn:** [tinixai/vietnam-real-estates](https://huggingface.co/datasets/tinixai/vietnam-real-estates), revision `ca3fedcbb089bf65f7e4cfb03316cce4bd0d779f` (cố định trong `scripts/train_valuation.py`).
- **Giấy phép:** CC BY-NC 4.0, tức chỉ dùng phi thương mại. Đồ án học thuật thì được. Nếu thương mại hóa phải đổi nguồn (xem mục 12).
- **Bản chất:** **giá rao bán** trên tin đăng, không phải giá giao dịch công chứng. Không có dữ liệu tổng hợp hay tự tạo (`"synthetic": false` trong thẻ mô hình).
- **Phân chia:**
  - shard `0000` (tin đăng 01/06–30/07/2025) chia ngẫu nhiên 70/15/15 thành train / calibration / test;
  - shard `0009` (tháng 03/2026) là tập **out-of-time**, đo độ trôi theo thời gian.
- **Lọc:**
  - chỉ Hà Nội và TP.HCM, 5 loại hình (nhà, đất, căn hộ chung cư, biệt thự / nhà liền kề, shophouse);
  - giá 0,3–500 tỷ, diện tích 15–2.000 m², giá/m² 10 triệu – 1,5 tỷ;
  - phải có quận / huyện, bỏ trùng theo (tiêu đề, giá, diện tích);
  - quận có dưới 50 tin bị loại.
  
  Sau lọc còn 205.091 tin (train 143.563, calibration 30.763, test 30.765). Tập out-of-time có 180.712 tin.

### Đặc trưng (225)

- log diện tích; độ dốc diện tích riêng theo loại hình (tâm tại log diện tích trung bình, để hai yếu tố không triệt tiêu nhau);
- loại hình; quận / huyện one-hot (52 quận); quận × loại hình (152 cặp có ít nhất 50 tin);
- pháp lý và vị trí (mặt tiền / ngõ), đọc từ chữ trong tin đăng bằng từ khóa;
- số tầng, mặt tiền (m), đường trước nhà (m), số phòng ngủ, kèm cờ "thiếu dữ liệu".

Không có khoảng cách tới trung tâm, tuổi nhà, nội thất, hướng: dữ liệu không có các trường này và đồ án **không tự tạo ra**.

### Thuật toán và giải thích

- `RidgeCV` (chọn alpha bằng leave-one-out, ra alpha = 3,0) trên log(giá VND).
- **Giải thích chính xác, không xấp xỉ:** vì mô hình tuyến tính trong log-giá, `log(ước tính) = log(tin trung bình) + Σ đóng góp nhóm`, với đóng góp nhóm = Σ wᵢ·(xᵢ − x̄ᵢ). Trang Định giá hiển thị mỗi nhóm thành "+x%" hoặc "−x%". Nhân các hệ số lại ra đúng ước tính. Test `test_valuation_unit.py` kiểm tính chất này.
- **Khoảng dự đoán:** split conformal trên tập calibration. Lấy lượng tử của |sai số log|: q80 = 0,476 và q90 = 0,660. Khoảng 80% là [ước tính × e^−0,476, ước tính × e^0,476], tức khoảng ×0,62 đến ×1,61.

### Kết quả trên dữ liệu chưa thấy

| Mô hình | Tập | n | MAPE | Trung vị sai số % | MAE | R² (log) | Trong ±20% | Trúng khoảng 80% | Trúng khoảng 90% |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Ridge (dùng)** | test | 30.765 | 34,3% | 22,9% | 6,16 tỷ | 0,809 | 44,4% | 80,2% | 90,4% |
| **Ridge (dùng)** | out-of-time 03/2026 | 180.712 | 31,5% | 24,7% | 6,03 tỷ | 0,792 | 40,8% | 78,3% | 90,2% |
| HistGradientBoosting (so sánh) | test | 30.765 | 30,6% | 20,6% | 5,61 tỷ | 0,840 | 48,8% | – | – |
| HistGradientBoosting (so sánh) | out-of-time | 180.712 | 28,7% | 22,2% | 5,67 tỷ | 0,821 | 45,3% | – | – |
| Giá/m² trung vị theo quận (mốc) | test | 30.765 | 35,9% | 22,9% | 6,43 tỷ | 0,786 | 44,8% | – | – |

Đọc kết quả một cách trung thực:

- Ridge tốt hơn mốc giá/m² theo quận ở MAPE, MAE và R². Trung vị sai số và tỉ lệ trong ±20% thì **ngang** mốc. Mô hình chủ yếu sửa các tin bất thường, chưa làm tốt hơn với tin điển hình.
- HGB chính xác hơn khoảng 3–4 điểm %. Đồ án vẫn chọn ridge vì giải thích được chính xác từng yếu tố, và artifact là JSON kiểm được bằng sha256 (HGB cần pickle, giải thích phải dùng SHAP xấp xỉ).
- Khoảng 80% trúng 80,2% trên test và 78,3% trên tháng sau: khoảng sai số **đúng như quảng cáo** và hơi hẹp đi khi giá thị trường trôi.
- Sai số % lớn (MAE vài tỷ) phản ánh dữ liệu tin rao. Vì thế AI không được tự định giá (mục 3).

Toàn bộ số đo nằm ở `docs/valuation-metrics.json`. Huấn luyện lại bằng `python scripts/train_valuation.py --download`, khoảng 3 phút CPU, không cần GPU.

### Giới hạn

1. Giá rao bán ≠ giá giao dịch; thường cao hơn giá chốt.
2. Chỉ Hà Nội và TP.HCM, 5 loại hình. Quận ít tin bị loại, API trả 422 với quận lạ.
3. Pháp lý và mặt tiền đọc bằng từ khóa, có thể sai.
4. Không có vị trí chi tiết, tuổi nhà, nội thất, hướng.
5. Giá trôi theo thời gian: phải huấn luyện lại định kỳ. Mã băm mới thì chữ ký mới.
6. Quy đổi VND sang mUSDC dùng **tỉ giá lab cố định** 26.000 ₫ = 1 mUSDC (`valuation_vnd_per_usdc` trong `backend/app/core/config.py`), không phải tỉ giá thật.

## 5. Hợp đồng ValuationOracle

### Kiểu dữ liệu ký

```
Appraisal(address asset, uint256 valueUSDC, uint256 aiEstimateUSDC, uint256 aiLowUSDC, uint256 aiHighUSDC,
          bytes32 modelHash, bytes32 reportHash, string reportCid, uint64 issuedAt, uint64 validUntil, uint256 nonce)
Domain: name "ValuationOracle", version "1", chainId, verifyingContract
```

Cả `chainId` và địa chỉ hợp đồng nằm trong domain, nên một chữ ký không dùng được trên chain khác, trên fork, hay trên một oracle khác. Giá trị tính bằng đơn vị nhỏ nhất của mUSDC (6 chữ số thập phân), cho cả tài sản. Ví dùng `eth_signTypedData_v4`, hoặc dùng `cast wallet sign --data --from-file appraisal.json`.

### `submitAppraisals(appraisals[], signatures[])` kiểm gì (theo thứ tự)

1. Lô có 1–7 bản, ít nhất `minAppraisers` bản, số chữ ký bằng số bản (`BadBatch`).
2. Mỗi bản cùng tài sản (`AssetMismatch`) và cùng mã băm mô hình (`ModelMismatch`).
3. Trường số hợp lệ: giá > 0; aiLow ≤ aiEstimate ≤ aiHigh; validUntil > issuedAt (`InvalidAppraisal`). Chưa hết hạn (`Expired`). Không ký trong tương lai (`NotYetIssued`). Hiệu lực không dài quá `maxValidity` (`ValidityTooLong`).
4. `ECDSA.recover` của OpenZeppelin: từ chối chữ ký high-s và chữ ký không đủ 65 byte.
5. Người ký xếp tăng dần theo địa chỉ, nên một người không đếm hai lần (`SignersNotSorted`).
6. Có `APPRAISER_ROLE` và giấy phép còn hạn (`NotAppraiser`, `LicenseExpired`).
7. Nonce chưa dùng (`NonceAlreadyUsed`), rồi đánh dấu đã dùng. Thẩm định viên tự hủy một bản đã ký nhưng chưa nộp bằng `cancelNonce`.
8. Chống quay lui: `issuedAt` không được cũ hơn bản đang ghi (`StaleAppraisal`). Ký cùng giây thì được.
9. Các giá trong lô lệch nhau không quá `maxSpreadBps` (lab: 15%) (`AppraisalsDisagree`). Giá ghi là **trung vị**.
10. Cờ: `flagged = (có giá ngoài [aiLow, aiHigh]) && số người xác nhận ≤ minAppraisers`.
11. **Ý kiến thứ hai nộp riêng.** Nếu bản đang ghi bị gắn cờ và còn hạn, một lô mới thỏa cả ba điều kiện sau thì được cộng số người của bản cũ. Điều kiện: chỉ gồm người **chưa ký** bản cũ; giá khớp bản cũ trong `maxSpreadBps`; bản cũ chưa hết hạn. Sửa này đến từ rà soát bảo mật, xem M-1 ở mục 7.

Hợp đồng ghi lại:

- `Valuation` gồm: trung vị, AI, issuedAt, validUntil (sớm nhất trong lô), số người, cờ, model hash, report hash;
- `valuationCount`;
- sự kiện `AppraisalAccepted` cho từng chữ ký (có cả aiLow / aiHigh để đối chiếu) và `ValuationRecorded` cho cả lô.

### Hàm đọc dùng cho các luồng khác

- `isFresh(asset)`.
- `requireFreshAppraisal(asset)`: revert `NoFreshAppraisal` hoặc `AppraisalFlagged`.
- `deviationBps(asset, totalPrice)`.
- `requirePriceWithinBand(asset, totalPrice, bandBps)`.
- `latestValuation`, `license`, `appraisalDigest`, `domainSeparator`.

### Ma trận vai trò

| Hàm | Ai gọi | Ghi chú |
|---|---|---|
| `addAppraiser`, `removeAppraiser`, `setParams` | `DEFAULT_ADMIN_ROLE` | Trước bàn giao là ví admin, sau bàn giao là AdminTimelock (multisig 2-of-3 rồi chờ 120 s). `handover_targets` trong `backend/app/services/governance.py` đã gồm ValuationOracle. |
| `emergencyRevoke(APPRAISER_ROLE, ví)` | `GUARDIAN_ROLE` = AdminMultisig | Đình chỉ ngay. Guardian không cấp được quyền và không thu hồi được admin (`SeparatedAccessControl`). |
| `cancelNonce` | chính thẩm định viên | Hủy bản đã ký mà chưa nộp. |
| `submitAppraisals` | bất kỳ ai | Kết quả không phụ thuộc người nộp. |
| hàm `view` | bất kỳ ai | |

Admin không thể đồng thời là thẩm định viên: `RoleConflict`, test `test_adminCannotAlsoBeAppraiser`.

## 6. Ai dùng giá thẩm định, và vì sao chọn cách đó

| Luồng | Cách dùng | Mức ràng buộc | Lý do |
|---|---|---|---|
| **Biểu quyết rao bán** (`set_status ForSale`) | Backend tự chèn lệnh `ValuationOracle.requireFreshAppraisal(token)` **trước** `PropertyRecord.setStatus(ForSale)` trong cùng đề xuất (`build_actions`). Timelock gọi lệnh này lúc thực thi: không có giá còn hạn hoặc giá bị gắn cờ thì cả đề xuất revert. | **On-chain**, kiểm vào lúc thực thi chứ không phải lúc đề xuất. Nhờ vậy giá hết hạn trong lúc bỏ phiếu cũng bị chặn. | Đây là quyết định lớn nhất về tài sản. Không cần triển khai lại Governor, Timelock hay PropertyRecord đã có. Đề xuất tạo thẳng trên Governor (không qua backend) thì thiếu lệnh này: xem M-2 ở mục 7. |
| **Bán sơ cấp** (`POST /sales`) | `_valuation_gate`: giá mỗi token × tổng cung so với giá thẩm định. Lệch quá ±20% (`valuation_sale_band`) thì trả 400. Chưa có giá thẩm định thì chỉ cảnh báo. Đặt `valuation_sale_gate = "warn"` để tắt chặn. | **Backend** | PrimarySale đã triển khai và đang giữ tiền của các đợt bán. Đổi sang bản mới gọi oracle on-chain thì phải triển khai lại và di chuyển đợt bán, nên để làm bước sau (`requirePriceWithinBand` đã sẵn cho việc đó). |
| **Thị trường thứ cấp** (`POST /market/listings`) | Trả `valuation_check` (lệch ±30%), **không chặn**. | Cảnh báo | Người bán được tự định giá phần của mình. Thị trường thứ cấp phản ánh cung cầu. Chặn sẽ làm hỏng tính thanh khoản. |
| **Định giá trên token** (`AssetToken.valuation`) | Issuer bấm "Dùng giá này cho token" (`POST /valuation/assets/{id}/sync-token`). Chỉ chép được bản còn hạn, không bị gắn cờ. | Tùy chọn | Thay con số tự khai bằng giá có chữ ký. Quy tắc AML về độ lệch giá dùng con số này. |

## 7. Phân tích an toàn

### Các ca tấn công đã thử (forge, `contracts/test/ValuationOracle.t.sol`)

| Tấn công | Kết quả mong đợi | Test |
|---|---|---|
| Nộp lại cùng lô (replay) | `NonceAlreadyUsed` | `test_attack_replaySameBatch` |
| Dùng chữ ký cho tài sản khác | Người ký khôi phục ra địa chỉ khác, nên `NotAppraiser` | `test_attack_replayOnAnotherAsset` |
| Sửa giá sau khi ký | `NotAppraiser` | `test_attack_tamperedValue`, `testFuzz_anyTamperedFieldBreaksSignature` (sửa bất kỳ trường nào) |
| Hết hạn, ký trong tương lai, hiệu lực quá dài | `Expired` / `NotYetIssued` / `ValidityTooLong` | `test_attack_expired`, `test_attack_issuedInFuture_and_validityTooLong`, `testFuzz_expiryBoundary` |
| Thẩm định viên bị đình chỉ, bị gỡ, hết giấy phép | `NotAppraiser` / `LicenseExpired` | `test_attack_revokedAppraiser_suspendedByMultisigImmediately`, `test_attack_removedAppraiser_and_expiredLicense` |
| Một thành viên HĐQT tự đình chỉ | Không đủ 2-of-3 | `test_attack_singleBoardMemberCannotSuspend` |
| Sai chainId, chain bị fork, oracle khác | Domain khác nên người ký khác | `test_attack_wrongChainId`, `test_attack_chainForkChangesDomain`, `test_attack_signatureForAnotherOracle` |
| Chữ ký biến dạng (high-s, 64 byte) | OpenZeppelin ECDSA revert | `test_attack_malleableSignature_highS` |
| Chạy trước lệnh nộp (front-run) | Trạng thái giống hệt, chỉ đổi người trả gas | `test_attack_frontRunRelay_onlyChangesWhoPaysGas` |
| Tách lô để nộp trước một nửa | Không lọt dưới `minAppraisers` (`BadBatch`). Với min = 1, nửa còn lại vẫn gỡ được cờ. | `test_attack_frontRunWithSubsetOfBatch_cannotDropTheSecondOpinion`, `test_attack_splitBatchFrontRun_secondHalfStillClearsFlag` |
| Một người ký hai lần trong lô, hoặc không xếp thứ tự | `SignersNotSorted` | `test_attack_sameAppraiserTwiceOrUnsorted` |
| Tự gỡ cờ cho chính mình | Không cộng người | `test_secondOpinion_sameAppraiserCannotClearOwnFlag` |
| Quay lui về bản cũ hơn | `StaleAppraisal` | `test_attack_rollbackToOlderAppraisal` |
| Trộn tài sản hoặc mô hình trong lô | `AssetMismatch` / `ModelMismatch` | `test_attack_mixedAssetsInOneBatch`, `test_batchWithDifferentModels_reverts` |
| Khóa lạ ký | Không bao giờ được ghi | `testFuzz_unregisteredKeyNeverRecords` |

Fuzz `testFuzz_medianAndSpread` và `testFuzz_flagRule` kiểm trung vị, ngưỡng lệch và quy tắc gắn cờ với giá ngẫu nhiên.

### Rà soát bảo mật (pashov-solidity-auditor, áp dụng thủ công) và cách xử lý

| # | Phát hiện | Mức | Xử lý |
|---|---|---|---|
| M-1 | **Tách lô chặn việc gỡ cờ.** Với `minAppraisers = 1`, kẻ phá rình mempool và nộp trước một nửa của lô 2 người: bản đó bị gắn cờ. Nửa còn lại khi ấy bị coi là "cũ" (cùng `issuedAt`), hoặc được ghi một mình và lại bị gắn cờ. Lặp lại được mãi. | Trung bình | **Đã sửa.** (a) Chỉ từ chối bản cũ hơn hẳn, cùng giây thì được. (b) Ý kiến thứ hai nộp ở giao dịch khác vẫn được cộng nếu là người khác và giá khớp trong ngưỡng (`ValuationOracle.sol:210`, `:227`). Test `test_attack_splitBatchFrontRun_secondHalfStillClearsFlag` và 3 test chặn lạm dụng (cùng người, giá không khớp, bản cũ hết hạn). |
| M-2 | **Đề xuất rao bán tạo thẳng trên Governor** (bằng `cast`, không qua backend) không có lệnh kiểm tra thẩm định. | Trung bình | **Chấp nhận, có giảm thiểu.** (a) Backend đồng bộ đề xuất từ sự kiện chain và gắn `missing_valuation_guard` (`backend/app/api/governance.py:333`). Trang Biểu quyết hiện cảnh báo đỏ. (b) Multisig là `CANCELLER` trên timelock của mọi tài sản, phủ quyết được trong thời gian khóa (`cancel_proposal`). `scripts/valuation-demo.sh` bước 5 diễn lại ca này. Sửa triệt để: một bản `PropertyRecord` mới tự gọi oracle khi chuyển sang ForSale. Cách này cần triển khai lại factory và deployer, và chỉ áp dụng cho tài sản mới (mục 12). |
| M-3 | **Số AI trong phiếu do thẩm định viên tự ký**, không phải mô hình ký. Một thẩm định viên gian có thể nới khoảng AI để né cờ. | Trung bình | **Chấp nhận, có giảm thiểu.** (a) Sự kiện `AppraisalAccepted` ghi cả aiLow / aiHigh / modelHash. Backend đối chiếu từng chữ ký với các lần chạy mô hình đã lưu, và trang Định giá ghi "số AI không khớp lần chạy nào" (`ai_verified`). (b) Mô hình tất định, mã băm công khai: ai cũng chạy lại để tố cáo. (c) Chữ ký là bằng chứng để multisig đình chỉ ngay. Sửa triệt để: thêm một khóa "AI attester" ký số AI và hợp đồng kiểm cả chữ ký này. Cách này đổi kiểu dữ liệu ký (mục 12). |
| L-1 | Lô trộn các phiên bản mô hình khác nhau mà chỉ ghi mã băm của bản đầu | Thấp | **Đã sửa.** `ModelMismatch` (`ValuationOracle.sol:267`). |
| L-2 | Một thẩm định viên có quyền ký `issuedAt` = bây giờ, làm mọi phiếu ký trước đó (chưa nộp) thành "cũ" | Thấp | Chấp nhận. Chỉ người có giấy phép mới làm được, chữ ký là bằng chứng, các bên ký lại là xong. Đây là cái giá của việc chống quay lui. |
| L-3 | Ví admin vẫn là admin của oracle nếu oracle được thêm vào lab **sau** khi đã bàn giao | Vận hành | Chạy lại bàn giao: `handover_targets` đã gồm ValuationOracle. Trước bàn giao, `POST /valuation/appraisers` cấp quyền bằng ví admin. Sau bàn giao API trả 409 và chỉ sang multisig. |
| I-1 | Lint `block-timestamp` (`:140`): validator lệch được vài giây | Ghi chú | Hiệu lực tính bằng ngày, lệch vài giây không ảnh hưởng. |
| I-2 | Lint `reentrancy-events` ở `emit` sau `ECDSA.recover` | Ghi chú | Báo nhầm: `ecrecover` là precompile `staticcall`, không gọi lại được hợp đồng. Hàm không có lời gọi ngoài nào khác. |
| I-3 | `deviationBps` vẫn trả số khi bản thẩm định đã hết hạn | Ghi chú | Hàm chỉ để xem. `requirePriceWithinBand` kiểm hạn và cờ trước. |

Ngoài hợp đồng, backend còn bảo vệ thêm:

- Chữ ký từ ví ngoài phải khôi phục đúng địa chỉ thẩm định viên, low-s và đủ 65 byte (`POST /valuation/appraisals/{id}/signature`).
- Relay chọn bản mới nhất của mỗi thẩm định viên và xếp theo địa chỉ. Bản hết hạn bị đánh dấu `rejected` thay vì gửi một giao dịch chắc chắn revert.
- Khóa lab của thẩm định viên lấy từ mnemonic công khai của Anvil (chỉ số 12, 13; chỉ số 14 cố ý không đăng ký). Cũng như ví HĐQT, khóa này **chỉ dùng cho lab**.

## 8. Gas đo thật (`scripts/valuation-demo.sh`, ngày 06/12/2026)

| Thao tác | Anvil | Besu QBFT |
|---|---:|---:|
| AI estimate (off-chain) | 0 | 0 |
| relay submitAppraisals (1 thẩm định viên) | 218.221 | 218.233 |
| submitAppraisals bằng cast (ví ngoài, 1 thẩm định viên) | 129.919 | 129.919 |
| relay submitAppraisals (lô 2 thẩm định viên, trung vị) | 169.237 | 169.237 |
| governance execute (guard requireFreshAppraisal + setStatus) | 130.418 | 130.418 |
| multisig execute (đình chỉ thẩm định viên) | 77.398 | 77.398 |
| addAppraiser | 62.794 | 62.794 |

Số liệu lấy từ hai lần chạy lại ngày 06/12/2026 (`GAS_OUT=...`). Chênh 12 gas ở lần relay đầu giữa hai mạng là do calldata khác nhau: chữ ký khác nên đúng một byte 0 thành khác 0 (16 − 4 = 12 gas).

Ghi chú: `forge test --gas-report` cho triển khai ValuationOracle hết 2.808.654 gas (13.898 byte). Một lần relay gồm ecrecover khoảng 3k và 2 slot mới (nonce, `lastSignedIndex`) mỗi chữ ký. Lần ghi đầu cho một tài sản còn khởi tạo slot `Valuation`, nên lần đầu đắt hơn các lần sau. Trên Besu lab (`zeroBaseFee`) phí bằng 0. Ước tính AI chạy offline, 0 gas.

## 9. Kiểm thử

| Bộ test | Kết quả |
|---|---|
| `forge test` | 239 passed (trước PR: 196; thêm 43 test ValuationOracle, gồm tấn công và fuzz) |
| `pytest` trên lab Anvil | 177 passed, 3 skipped (trước PR: 153 passed, 3 skipped; thêm 17 unit + 7 live) |
| `tests/test_valuation_unit.py` (17) | Mã băm artifact khớp file. Nguồn gốc dữ liệu (`synthetic: false`, revision cố định). Số đo và độ phủ khoảng 80/90%. Ridge tốt hơn mốc. Tính chất dự đoán (diện tích tăng thì giá tăng, đóng góp cộng đúng). Kiểm tra đầu vào, luật đọc chữ. Digest EIP-712 tính tay khớp từng byte. Ký / khôi phục, domain. JSON cho ví. Quy đổi VND. |
| `tests/test_valuation_live.py` (7, cần lab) | Ước tính được lưu. Ký bằng khóa lab, nhà đầu tư nộp, phát lại bị chặn (eth_call). Luồng ví ngoài: chữ ký sai người bị 400. Đề xuất rao bán: bị chặn khi gắn cờ, thực thi được sau khi 2 người ký. Chặn giá bán sơ cấp. Multisig đình chỉ: bản ký trước đó không nộp được. Bản hết hạn không được nộp. |
| `scripts/valuation-demo.sh` | Chạy hết trên Anvil và Besu QBFT (log ở mục 8). |
| Frontend | `tsc --noEmit` và `eslint` sạch. Trang Định giá chụp ở 1440 px, không có lỗi console. Đã qua một lượt unslop. |

## 10. Demo

```bash
bash scripts/demo-up.sh                         # Anvil; lab cũ được bổ sung ValuationOracle
bash scripts/valuation-demo.sh                  # 10 bước, có tua thời gian
GAS_OUT=gas.tsv bash scripts/valuation-demo.sh  # giữ bảng gas

# Besu QBFT 4 validator (máy không Docker: native, Java 25+)
BESU_MODE=native BESU_BIN=/path/to/besu CHAIN=besu bash scripts/demo-up.sh
bash scripts/valuation-demo.sh                  # chờ theo giờ thật ~5 phút, bỏ bước hết hạn
```

Vài lệnh tiêu biểu trong script:

```bash
curl -X POST $API/valuation/estimate -d '{"inputs":{"property_type":"apartment","province":"Hồ Chí Minh","district":"Quận 7","area_m2":75,"bedrooms":2}}' …
curl -X POST $API/valuation/appraisals/prepare -d '{"asset_id":…,"ai_valuation_id":…,"appraiser":"0x1CBd…","value_usdc":"…"}' | jq .typed_data > td.json
cast wallet sign --data --from-file td.json --private-key $KEY_APPRAISER_2
cast send $ORACLE "submitAppraisals((address,uint256,uint256,uint256,uint256,bytes32,bytes32,string,uint64,uint64,uint256)[],bytes[])" "[(…)]" "[$SIG]" --private-key $ANY_KEY
cast call $ORACLE "requireFreshAppraisal(address)" $TOKEN      # -> AppraisalFlagged khi chỉ một người ký giá lệch AI
```

Trên giao diện, trang **Định giá** (mọi vai trò) có:

- danh sách tài sản kèm trạng thái;
- bốn ô số: giá on-chain, AI lúc ký, lệch so với AI, hiệu lực;
- form chạy mô hình, thanh khoảng 80/90% có vạch giá thẩm định, biểu đồ đóng góp từng yếu tố;
- ký bằng khóa lab hoặc ví riêng (typed data, MetaMask hoặc dán chữ ký từ `cast`);
- danh sách bản đã ký, nút nộp;
- lịch sử on-chain;
- sổ thẩm định viên;
- thẻ mô hình.

Trang Multisig có thêm ba hành động: đình chỉ (chạy ngay), cấp và gỡ (qua timelock).

## 11. Năm câu hỏi thầy có thể hỏi

**1. Sao không cho AI định giá thẳng lên chain, bỏ thẩm định viên?**
Mô hình sai trung vị khoảng 23% trên dữ liệu chưa thấy, học từ giá rao bán, và không thấy căn nhà thật. Nó không có giấy phép thẩm định giá và không ai chịu trách nhiệm thay nó. Chain cũng không kiểm được mô hình có chạy đúng hay không. Vì vậy AI làm chuông báo: giá lệch khoảng AI thì cần thêm một người, còn quyết định và trách nhiệm thuộc về người có giấy phép (mục 3).

**2. Làm sao biết thẩm định viên ký đúng con số AI, đúng mô hình?**
Chữ ký bao gồm số AI, mã băm mô hình (sha256 của file JSON) và mã băm báo cáo trên IPFS. Mô hình tất định, nên ai cũng chạy lại được. Sự kiện `AppraisalAccepted` ghi đủ số AI, backend đối chiếu với lần chạy đã lưu và đánh dấu chữ ký không khớp. Hợp đồng chưa tự kiểm số AI: đó là M-3, có hướng sửa bằng khóa AI attester.

**3. Nếu khóa của một thẩm định viên bị lộ?**
Multisig 2-of-3 gọi `emergencyRevoke`, chạy ngay, không qua timelock. Mọi phiếu kẻ gian đã ký nhưng chưa nộp đều bị từ chối (`test_attack_revokedAppraiser_suspendedByMultisigImmediately`, live test và bước 9 của demo). Phiếu đã ghi vẫn nằm trong lịch sử, và một lô mới của người khác sẽ ghi đè giá. Thẩm định viên cũng tự hủy được một phiếu chưa nộp bằng `cancelNonce`.

**4. Chặn phát lại và chặn dùng chữ ký sang chỗ khác thế nào?**
Nonce riêng của từng thẩm định viên chặn phát lại. `asset` trong dữ liệu ký chặn dùng sang tài sản khác. Domain EIP-712 (chainId + địa chỉ oracle) chặn dùng sang chain khác, fork hay oracle khác. `validUntil` chặn dùng phiếu quá hạn, `issuedAt` chặn quay lui. OpenZeppelin ECDSA chặn chữ ký biến dạng. Mỗi ý có một test riêng (mục 7).

**5. Vì sao bán sơ cấp chỉ chặn ở backend mà biểu quyết lại chặn on-chain?**
Với biểu quyết, chặn on-chain không phải triển khai lại gì: lệnh kiểm tra nằm ngay trong đề xuất, timelock gọi lúc thực thi. PrimarySale đã triển khai và đang giữ tiền, nên muốn chặn on-chain phải triển khai bản mới và chuyển các đợt bán sang. Hàm `requirePriceWithinBand` đã sẵn cho bước đó. Hiện tại backend chặn lệch ±20%, có thể chuyển sang chế độ chỉ cảnh báo (mục 6, mục 12).

## 12. Quyết định cần chủ repo

1. **Số thẩm định viên tối thiểu.** Lab dùng `minAppraisers = 1` (cộng thêm cơ chế gắn cờ). Thực tế nên dùng 2. Đổi qua `setParams`, sau bàn giao thì đi qua multisig + timelock.
2. **Chế độ chặn bán sơ cấp.** Hiện là `block` với ngưỡng ±20%; thị trường cảnh báo ở ±30%. Muốn giữ hay chuyển sang `warn`?
3. **Tỉ giá VND/mUSDC.** Lab cố định 26.000. Có muốn lấy tỉ giá thật không? Nếu có thì cần một oracle tỉ giá.
4. **Giấy phép dữ liệu CC BY-NC.** Dùng cho đồ án được. Nếu thương mại hóa phải đổi nguồn dữ liệu.
5. **Ridge hay HGB.** HGB chính xác hơn khoảng 3–4 điểm % nhưng mất phần giải thích chính xác và artifact JSON.
6. **Sửa triệt để M-2 và M-3.** M-2: `PropertyRecord` v2 tự gọi oracle, cần triển khai lại factory, chỉ áp dụng cho tài sản mới. M-3: thêm khóa AI attester, đổi kiểu dữ liệu ký. Hai việc này làm trong PR này hay PR sau?

## 13. Tham chiếu file

| File | Nội dung |
|---|---|
| `contracts/src/ValuationOracle.sol:28` | `APPRAISAL_TYPEHASH` |
| `contracts/src/ValuationOracle.sol:136` | `addAppraiser` (admin / AdminTimelock) |
| `contracts/src/ValuationOracle.sol:161` | `cancelNonce` |
| `contracts/src/ValuationOracle.sol:187` | `submitAppraisals`; `:210` và `:227` ý kiến thứ hai; `:234` quy tắc cờ |
| `contracts/src/ValuationOracle.sol:265` | `_accept`: mô hình, chữ ký, thứ tự, vai trò, nonce, chống quay lui (`:277`) |
| `contracts/src/ValuationOracle.sol:301` | `_checkFields` (hạn, trường số) |
| `contracts/src/ValuationOracle.sol:336` | `appraisalDigest` |
| `contracts/src/ValuationOracle.sol:368` | `requireFreshAppraisal` (guard của đề xuất rao bán) |
| `contracts/src/ValuationOracle.sol:382` | `requirePriceWithinBand` |
| `contracts/test/ValuationOracle.t.sol` | 43 test: tấn công, fuzz, đề xuất rao bán từ đầu đến cuối (`:604`), ý kiến thứ hai (`:705`) |
| `contracts/script/DeployValuationOracle.s.sol` | Triển khai và đăng ký 2 thẩm định viên lab |
| `backend/app/services/valuation/features.py:151` | `validate` (đầu vào, tiếng Việt) và `:181` `encode` |
| `backend/app/services/valuation/model.py:22` | `ValuationModel` (sha256, dự đoán, đóng góp, conformal) |
| `backend/app/services/valuation/oracle.py:106` | typed data, `:128` digest, `:190` lịch sử từ sự kiện, `:238` sổ thẩm định viên |
| `backend/app/api/valuation.py:138` | `POST /valuation/estimate`; `:371` prepare; `:384` gắn chữ ký; `:394` ký bằng khóa lab; `:413` relay; `:451` sync-token |
| `backend/app/api/sales.py:107` | `_valuation_gate` (bán sơ cấp ±20%) |
| `backend/app/api/market.py:112` | cảnh báo giá niêm yết |
| `backend/app/services/governance.py:209` | chèn `requireFreshAppraisal` trước ForSale |
| `backend/app/api/governance.py:333` | `missing_valuation_guard` (M-2); `:614` đình chỉ / cấp / gỡ thẩm định viên qua multisig |
| `backend/alembic/versions/0009_valuation.py` | Bảng `ai_valuations`, `appraisals`, unique (oracle, appraiser, nonce) |
| `scripts/train_valuation.py` | Huấn luyện tái lập được (revision cố định) |
| `scripts/valuation-demo.sh` | Demo curl + cast, bảng gas |
| `frontend/src/app/dashboard/valuation/page.tsx` | Trang Định giá |
| `frontend/src/components/valuation/parts.tsx` | Thanh khoảng, đóng góp, thẻ mô hình |
| `docs/valuation-metrics.json` | Số đo đầy đủ: ridge, HGB, mốc |
