# Chữ ký số EIP-712 trên hồ sơ pháp lý — TTCS-RWA

Tài liệu này giải thích **chi tiết** cơ chế ký hồ sơ pháp lý theo chuẩn EIP-712 đã cài trong dự án:
từ khóa/địa chỉ Ethereum, cách băm dữ liệu có cấu trúc, chữ ký ECDSA (r, s, v), đến các lớp chống
giả mạo/phát lại, chi phí gas đo thực tế và so sánh với các cách ký khác. Mọi con số minh họa đều
có thể tái tạo bằng `scripts/eip712_demo.py`.

> Chạy minh họa: `.venv/bin/python scripts/eip712_demo.py` (không cần chain; nếu lab đang chạy thì
> bước 10 tự đối chiếu digest Python với hợp đồng `DocumentRegistry`).

---

## 1. Bài toán

Mỗi tài sản (AssetToken) có **hồ sơ pháp lý** (.docx sinh tự động, lưu IPFS). Trước đây hệ thống chỉ
lưu `CID` + `SHA-256` của tệp: chứng minh được *tệp không đổi*, nhưng **không chứng minh ai đã chịu
trách nhiệm** về nội dung. EIP-712 bổ sung lớp đó:

| Bước | Ai ký | Struct | Ý nghĩa |
|---|---|---|---|
| 1 | Issuer (giữ `ISSUER_ROLE` trên chính AssetToken) | `DocumentAttestation`, `purpose = ISSUER_ATTEST` | "Tôi phát hành và xác nhận tệp có hash X" |
| 2 | Compliance (`COMPLIANCE_ROLE` trong IdentityRegistry) | `DocumentAttestation`, `purpose = COMPLIANCE_REVIEW` | "Tôi đã thẩm định đúng tệp X" (chỉ sau khi Issuer ký) |
| 3 | Nhà đầu tư đã KYC | `PurchaseAck` | "Tôi đã đọc hồ sơ X, đồng ý mua `amount` token giá `pricePerToken`" |

Ràng buộc nghiệp vụ (backend, cờ `DOC_SIGNING_GATE=true` mặc định):
- **Mở bán sơ cấp** chỉ được khi hồ sơ pháp lý mới nhất có đủ 2 chữ ký (Issuer + Compliance).
- **Mua sơ cấp** chỉ được khi có `PurchaseAck` hợp lệ, đã ghi on-chain, đúng số lượng, đúng giá,
  đúng hash hồ sơ hiện hành, còn hạn và chưa dùng (mỗi ack dùng một lần).

## 2. Khóa và địa chỉ (secp256k1 + keccak256)

- **Khóa bí mật** `d`: số nguyên 256 bit, `1 ≤ d < n`, với `n` là bậc của nhóm trên đường cong
  **secp256k1** (`y² = x³ + 7` trên trường hữu hạn `p = 2²⁵⁶ − 2³² − 977`).
- **Khóa công khai** `Q = d·G` (nhân vô hướng điểm sinh `G`), 64 byte `X‖Y`. Tính xuôi dễ, tính
  ngược `d` từ `Q` là bài toán logarit rời rạc trên đường cong elliptic — không khả thi.
- **Địa chỉ** = 20 byte cuối của `keccak256(X‖Y)`. Viết hoa/thường theo EIP-55 làm checksum.

Ví dụ (khóa lab Anvil #1 — khóa *công khai*, chỉ dùng thử nghiệm):
```
keccak256(Q)[12:] = 0x70997970C51812dc3A010C7d01b50e0d17dc79C8
```

**Lưu ý:** Ethereum dùng **Keccak-256** (bản gốc trước khi chuẩn hóa), *khác* SHA3-256 của NIST.
Còn **hash của tệp hồ sơ là SHA-256** (giống metadata IPFS, ai cũng kiểm chứng bằng `sha256sum`);
EIP-712 coi nó đơn giản là một trường `bytes32`. Tài liệu/giao diện cũ ghi nhầm "Keccak-256" cho
hash tệp — đã sửa thành SHA-256.

## 3. EIP-712: băm dữ liệu có cấu trúc

Vấn đề của `eth_sign`/`personal_sign`: ví chỉ hiện một chuỗi hex vô nghĩa → người dùng "ký mù",
và cùng chữ ký có thể bị đem dùng ở hợp đồng/chuỗi khác. EIP-712 định nghĩa cách băm **có kiểu**
để (1) ví hiển thị rõ từng trường và (2) chữ ký gắn chặt vào *một* hợp đồng trên *một* chuỗi.

### 3.1 typeHash
```
DocumentAttestation(address assetToken,bytes32 documentHash,string cid,bytes32 docType,bytes32 purpose,uint256 nonce,uint256 deadline)
PurchaseAck(address assetToken,bytes32 documentHash,string cid,uint256 amount,uint256 pricePerToken,uint256 nonce,uint256 deadline)
```
`typeHash = keccak256(chuỗi kiểu trên)` (không khoảng trắng thừa, đúng thứ tự trường).
Trong hợp đồng là hằng `DOCUMENT_ATTESTATION_TYPEHASH`, `PURCHASE_ACK_TYPEHASH`.

### 3.2 hashStruct
```
hashStruct(s) = keccak256( typeHash ‖ enc(assetToken) ‖ enc(documentHash) ‖ keccak256(cid)
                           ‖ docType ‖ purpose ‖ enc(nonce) ‖ enc(deadline) )
```
- Kiểu tĩnh (`address`, `uint256`, `bytes32`) mã hóa thành 32 byte như `abi.encode`.
- Kiểu động (`string`, `bytes`) được thay bằng `keccak256` của nội dung → cố định 32 byte.
- `docType`, `purpose` là `keccak256("LEGAL_DEED")`, `keccak256("ISSUER_ATTEST")`… (nhãn ngắn gọn,
  so sánh rẻ trên chuỗi).

Solidity (`DocumentRegistry.hashAttestation`):
```solidity
keccak256(abi.encode(DOCUMENT_ATTESTATION_TYPEHASH, a.assetToken, a.documentHash,
    keccak256(bytes(a.cid)), a.docType, a.purpose, a.nonce, a.deadline))
```

### 3.3 domainSeparator
```
EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)
domain = { name: "TTCS-RWA-DocumentRegistry", version: "1", chainId, verifyingContract }
domainSeparator = keccak256(typeHash(EIP712Domain) ‖ keccak256(name) ‖ keccak256(version)
                            ‖ chainId ‖ verifyingContract)
```
OpenZeppelin `EIP712` tính sẵn và cache giá trị này trong constructor; nếu chuỗi bị fork
(`block.chainid` đổi) nó tự tính lại.

### 3.4 Digest 0x1901
```
digest = keccak256( 0x19 ‖ 0x01 ‖ domainSeparator ‖ hashStruct(message) )
```
- `0x19` khiến chuỗi byte này không bao giờ là một giao dịch RLP hợp lệ (giao dịch không thể bắt
  đầu bằng 0x19) → không thể lừa ký giao dịch.
- `0x01` là "version byte" của EIP-191 dành cho dữ liệu có cấu trúc EIP-712.
- Trong hợp đồng: `_hashTypedDataV4(structHash)`; trong Python: `eth_account.messages.encode_typed_data`.
  Backend tự viết lại phép băm theo spec (`services/eip712.parts`) và test đối chiếu cả hai, đồng
  thời test live so với `hashAttestation` của hợp đồng (bước 10 của demo: ✓ khớp).

## 4. Chữ ký ECDSA: r, s, v và ecrecover

Ký digest `z` bằng khóa `d`:
1. Chọn nonce ngẫu nhiên `k` (thực tế: RFC 6979 — sinh tất định từ `d` và `z`, tránh lộ khóa
   khi `k` lặp).
2. `R = k·G`, `r = R.x mod n`.
3. `s = k⁻¹ (z + r·d) mod n`.
4. `v = 27 + (R.y lẻ ? 1 : 0)` — bit phụ cho biết chọn điểm `R` nào trong 2 điểm có cùng `x`.

Chữ ký 65 byte = `r (32) ‖ s (32) ‖ v (1)`.

**ecrecover** làm ngược: từ `(z, r, s, v)` dựng lại `R`, tính `Q = r⁻¹(s·R − z·G)` rồi lấy địa chỉ.
Nhờ đó hợp đồng **không cần lưu khóa công khai**: chỉ cần so địa chỉ khôi phục được với vai trò
yêu cầu (`hasRole(ISSUER_ROLE)`, `isCompliance`, `isVerified`). Precompile `ecrecover` (địa chỉ
0x01) tốn 3.000 gas; `ECDSA.recover` của OZ tổng cộng ≈ 3.776 gas (đo bằng Foundry).

Nếu dữ liệu bị đổi dù 1 bit (ví dụ tệp .docx bị sửa → SHA-256 khác → digest khác), ecrecover
**vẫn trả về một địa chỉ**, nhưng là địa chỉ ngẫu nhiên không ai nắm khóa → không khớp vai trò →
hợp đồng revert `NotIssuer`/`NotCompliance`/`NotVerified`. Demo bước 7 minh họa điều này.

## 5. Malleability (tính dễ biến dạng chữ ký)

Với mỗi chữ ký hợp lệ `(r, s, v)`, cặp `(r, n − s, v')` (đảo `v` 27↔28) cũng thỏa phương trình
ECDSA → *hai* chữ ký khác nhau cho cùng một thông điệp. Nếu hệ thống dùng chữ ký làm khóa định
danh (ví dụ "chữ ký này đã dùng chưa"), kẻ tấn công có thể tạo bản "song sinh" để vượt kiểm tra.

Phòng thủ:
- **OZ `ECDSA.recover`** từ chối `s > n/2` (`ECDSAInvalidSignatureS`) và độ dài ≠ 65 byte
  (`ECDSAInvalidSignatureLength`) — theo EIP-2. Test Foundry `test_rejectsMalleableSignature`.
- **Backend** (`eip712.recover`) cũng từ chối `s > n/2` và `v ∉ {27, 28}`.
- Thiết kế không dùng chữ ký làm khóa: chống phát lại bằng **nonce**, ack định danh bằng **digest**
  (digest không đổi giữa hai bản song sinh) → kể cả khi có malleability cũng không lợi dụng được.

## 6. Nonce, phát lại (replay), deadline, domain

| Mối đe dọa | Biện pháp |
|---|---|
| Nộp lại cùng chữ ký lần 2 | `nonce` trong message phải bằng `nonces(signer)`; `_useCheckedNonce` tăng nonce → lần 2 revert `InvalidAccountNonce`. Nonce dùng chung cho mọi loại struct của cùng người ký. |
| Chữ ký "để dành" dùng sau nhiều tháng | `deadline` (mặc định +15 phút): `block.timestamp > deadline` → `SignatureExpired`. Backend lấy `max(giờ hệ thống, timestamp block mới nhất)` vì Anvil có thể bị tua giờ (`evm_increaseTime`). |
| Dùng chữ ký ở chuỗi khác (Anvil ↔ Besu ↔ mainnet) | `chainId` trong domain → digest khác. |
| Dùng chữ ký ở hợp đồng khác / bản deploy khác | `verifyingContract` trong domain. Test `test_otherDeploymentRejects`. |
| Dùng chữ ký Issuer cho mục đích Compliance | `purpose` nằm trong message; hợp đồng kiểm tra vai trò theo đúng `purpose`. |
| Dùng ack của tài sản/hồ sơ/giá khác | `assetToken`, `documentHash`, `amount`, `pricePerToken` đều nằm trong digest; backend so khớp khi mua. |
| Dùng 1 ack cho nhiều lần mua | Backend đánh dấu `status = used`, kiểm tra `ackOf(digest).buyer` on-chain. |

Hợp đồng **không dùng `msg.sender`** để phân quyền: chữ ký chính là quyền hạn. Vì vậy bất kỳ ai
(relayer, backend) cũng nộp được giao dịch — người ký không cần ETH để trả gas (mô hình
"meta-transaction"). Test `test_issuerThenComplianceFullyAttested` (người nộp là ví lạ).

## 7. Luồng trong hệ thống

```
Issuer bấm "Ký xác nhận" ─► GET  /assets/{id}/documents/{cid}/typed-data?purpose=issuer_attest
                         ─► POST /assets/{id}/documents/{cid}/sign
   backend: kiểm vai trò → tải lại tệp từ IPFS, SHA-256 phải khớp DB (chống tráo tệp)
          → dựng typed data → ký (khóa lab) hoặc nhận chữ ký từ ví (signature + deadline)
          → verify off-chain → DocumentRegistry.attest(struct, sig) → AuditSign ghi tx
Compliance bấm "Ký thẩm định" (chỉ sau Issuer) → như trên, purpose=compliance_review
Issuer "Mở bán"  ─► backend: require_signed_deed_for_sale (đủ 2 chữ ký on-chain)
Nhà đầu tư "Mua" ─► modal hiển thị typed data PurchaseAck → POST /sales/{id}/ack
                    → DocumentRegistry.acknowledge → OTP → buy (consume_purchase_ack)
```

Bảng `document_signatures` (Alembic 0004) lưu: người ký, địa chỉ, purpose, hash, CID, digest,
chữ ký, typed data JSON đầy đủ, nonce, deadline, (amount, price cho ack), `signed_via` (lab|wallet),
trạng thái (verified → onchain → used) và tx hash. Ai cũng có thể lấy typed data JSON này,
tự băm lại và ecrecover để kiểm chứng độc lập — không cần tin backend.

Giao diện: cột "Chữ ký EIP-712" với huy hiệu Issuer/Compliance trên trang tài sản; trình xem
.docx hiển thị danh sách người ký kèm r/s/v, digest, nonce, tx; hộp thoại xác nhận mua hiển thị
domain, verifyingContract, documentHash, nonce, deadline, digest trước bước OTP.

## 8. Chi phí gas (đo thực tế)

| Thao tác | Foundry (`test_gasReport`, chỉ phần thực thi) | Lab Anvil — `gasUsed` từ receipt |
|---|---|---|
| `attest` (Issuer) | ≈ 114.449 | 92.224 – 109.324 |
| `attest` (Compliance) | (cùng hàm) | 91.996 – 109.072 |
| `acknowledge` (PurchaseAck) | ≈ 200.642 | 178.153 – 195.265 |
| `ECDSA.recover` | ≈ 3.776 | — |

Giải thích chênh lệch:
- Receipt gồm cả 21.000 gas cơ bản và calldata, nhưng hàm trong Foundry đo với storage "lạnh"
  hoàn toàn (mọi slot lần đầu ghi), nên tổng có thể cao hơn.
- Khoảng dao động ~17.000 gas trên lab chính là **SSTORE nonce 0 → 1** (ghi slot mới 20.000 gas)
  so với nonce đã ≠ 0 (5.000 gas): lần ký đầu tiên của một ví đắt hơn các lần sau.
- `acknowledge` đắt hơn vì lưu `AckRecord` 6 trường (≈ 5 slot) so với `Attestation` gói gọn 2 slot.
- Trên Besu (gas price 0 trong lab) chi phí này không tốn tiền, nhưng trên mạng công khai mỗi
  chữ ký on-chain cỡ 0,1–0,2 triệu gas.

## 9. So sánh với các cách ký khác

| Tiêu chí | **EIP-712 (đã cài)** | Ký giao dịch (AuditSign hiện có) | `eth_sign` / `personal_sign` | PKI / chữ ký số X.509 (Luật Giao dịch điện tử) |
|---|---|---|---|---|
| Ký cái gì | Dữ liệu có cấu trúc (hash tệp, CID, mục đích, giá…) | Giao dịch (to, data, nonce, gas…) | Chuỗi byte tùy ý | Hash tài liệu (PAdES/XAdES/CAdES) |
| Người ký thấy gì | Từng trường có tên | Calldata hex | Hex mù / chuỗi văn bản | Tài liệu trong phần mềm ký |
| Gắn với chuỗi/hợp đồng | Có (domain) | Có (chainId, to) | Không (dễ replay) | Không áp dụng |
| Cần gas để ký | Không (ký off-chain; ai nộp cũng được) | Có, người ký phải trả | Không | Không |
| Danh tính | Địa chỉ ví + vai trò on-chain (KYC trong IdentityRegistry) | Địa chỉ ví | Địa chỉ ví | Chứng thư do CA được cấp phép cấp, gắn với pháp nhân/cá nhân thật |
| Giá trị pháp lý ở VN | Bằng chứng kỹ thuật, chưa phải "chữ ký số" theo nghĩa luật | Như bên cạnh | Như bên cạnh | Có (chữ ký số được công nhận) |
| Thu hồi | Gỡ vai trò on-chain | — | — | CRL/OCSP |

Ghi chú: AuditSign hiện có vẫn được giữ — mỗi lần ký EIP-712 được nộp bằng một giao dịch
(`attestDocument`, `reviewDocument`, `acknowledgePurchase`) và tx đó được ghi vào AuditSign,
nên ta có **hai lớp**: chữ ký trên *nội dung* (EIP-712) và chữ ký trên *hành động* (giao dịch).
Trong thực tế triển khai, có thể kết hợp: Issuer ký X.509 vào .docx (giá trị pháp lý), đồng thời
ký EIP-712 trên hash để hợp đồng kiểm tra tự động.

## 10. Giới hạn hiện tại

- Môi trường lab: **backend giữ khóa** ví lab và ký thay người dùng (đúng cho demo, không đúng cho
  sản phẩm). API đã nhận chữ ký từ ví ngoài (`signature` + `deadline`) — test live có ký bằng ví,
  nhưng giao diện chưa tích hợp MetaMask (`eth_signTypedData_v4`).
- Chữ ký **không nhúng vào tệp .docx** (sửa tệp sẽ đổi hash); bằng chứng nằm on-chain + DB.
- Chỉ **mua sơ cấp** bị chặn bởi PurchaseAck; giao dịch thứ cấp (market) chưa yêu cầu ack.
- Đợt bán đã mở trước khi có tính năng: muốn mua phải ký hồ sơ trước (cờ `DOC_SIGNING_GATE=false`
  để tắt chặn khi cần).
- Lab cũ cần chạy lại `demo-up` để deploy `DocumentRegistry` (tự phát hiện, không mất dữ liệu)
  và nâng DB lên migration 0004.

## 11. Tệp liên quan

- Hợp đồng: `contracts/src/DocumentRegistry.sol`, test `contracts/test/DocumentRegistry.t.sol`,
  deploy `contracts/script/Deploy.s.sol`, `contracts/script/DeployDocumentRegistry.s.sol`.
- Backend: `backend/app/services/eip712.py`, `backend/app/api/signatures.py`,
  `backend/alembic/versions/0004_document_signatures.py`, test `backend/tests/test_eip712_*.py`.
- Frontend: `frontend/src/components/ui/PurchaseAckModal.tsx`, `frontend/src/components/ui/DocSignatures.tsx`,
  `frontend/src/app/dashboard/assets/[id]/page.tsx`.
- Minh họa: `scripts/eip712_demo.py`.
