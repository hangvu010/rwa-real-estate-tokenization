// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";
import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";

/// @title ValuationOracle — định giá bất động sản do thẩm định viên có giấy phép ký (EIP-712)
/// @notice Mô hình AI (offline, backend) chỉ đưa ra một con số tham chiếu kèm khoảng dự đoán.
/// Giá trị được ghi on-chain là giá do thẩm định viên con người ký, theo kiểu dữ liệu Appraisal:
/// - Sổ thẩm định viên: APPRAISER_ROLE + giấy phép (mã, hạn). Cấp/gỡ bằng DEFAULT_ADMIN_ROLE, tức
///   AdminTimelock sau khi bàn giao (multisig 2-of-3 + 120 s). Đình chỉ khẩn cấp:
///   GUARDIAN_ROLE (AdminMultisig) gọi emergencyRevoke(APPRAISER_ROLE, ví) — chạy ngay.
/// - Ai cũng nộp hộ được (relay): hợp đồng kiểm chữ ký, nonce, hạn hiệu lực, thẩm định viên còn
///   quyền và giấy phép còn hạn. Kết quả không phụ thuộc người nộp, nên chạy trước (front-run) một
///   lệnh nộp chỉ đổi người trả gas.
/// - Cần ít nhất `minAppraisers` thẩm định viên khác nhau cho cùng một tài sản trong một lệnh; giá
///   ghi lại là trung vị; các giá phải lệch nhau không quá `maxSpreadBps`.
/// - Đối chiếu AI: nếu trung vị nằm ngoài khoảng dự đoán của AI mà số thẩm định viên chưa vượt
///   `minAppraisers`, bản định giá bị gắn cờ (flagged). Bản bị gắn cờ không đủ điều kiện cho đề xuất
///   rao bán (requireFreshAppraisal) cho tới khi có thêm một thẩm định viên độc lập xác nhận.
///   AI là "chuông báo" đòi thêm ý kiến con người, không phải quyền phủ quyết.
contract ValuationOracle is EIP712, SeparatedAccessControl {
    using SafeCast for uint256;

    bytes32 public constant APPRAISER_ROLE = keccak256("APPRAISER_ROLE");
    bytes32 public constant APPRAISAL_TYPEHASH = keccak256(
        "Appraisal(address asset,uint256 valueUSDC,uint256 aiEstimateUSDC,uint256 aiLowUSDC,uint256 aiHighUSDC,"
        "bytes32 modelHash,bytes32 reportHash,string reportCid,uint64 issuedAt,uint64 validUntil,uint256 nonce)"
    );
    uint256 public constant MAX_BATCH = 7;
    uint256 public constant BPS = 10_000;

    /// @dev Một bản thẩm định đã ký. valueUSDC và các số AI tính bằng đơn vị nhỏ nhất của mUSDC
    /// (6 chữ số thập phân), cho cả bất động sản. reportHash = sha256 file báo cáo; reportCid = CID IPFS.
    struct Appraisal {
        address asset;
        uint256 valueUSDC;
        uint256 aiEstimateUSDC;
        uint256 aiLowUSDC;
        uint256 aiHighUSDC;
        bytes32 modelHash;
        bytes32 reportHash;
        string reportCid;
        uint64 issuedAt;
        uint64 validUntil;
        uint256 nonce;
    }

    struct License {
        string licenseId;
        uint64 licensedUntil;
    }

    struct Valuation {
        uint128 valueUSDC; // trung vị các giá thẩm định
        uint128 aiEstimateUSDC; // trung vị số AI các thẩm định viên đã tham chiếu
        uint64 issuedAt; // muộn nhất trong lô
        uint64 validUntil; // sớm nhất trong lô
        uint64 recordedAt;
        uint16 appraisers;
        bool flagged;
        bytes32 modelHash;
        bytes32 reportHash; // 1 bản: reportHash; nhiều bản: keccak256 các reportHash theo thứ tự
    }

    uint256 public minAppraisers;
    uint256 public maxSpreadBps;
    uint256 public maxValidity;

    mapping(address => License) private _licenses;
    mapping(address => mapping(uint256 => bool)) public nonceUsed;
    mapping(address => Valuation) private _latest;
    mapping(address => uint256) public valuationCount;
    /// @dev asset => appraiser => số thứ tự bản định giá gần nhất người đó có chữ ký trong đó.
    mapping(address => mapping(address => uint256)) public lastSignedIndex;

    event AppraiserAdded(address indexed appraiser, string licenseId, uint64 licensedUntil);
    event AppraiserRemoved(address indexed appraiser);
    event ParamsChanged(uint256 minAppraisers, uint256 maxSpreadBps, uint256 maxValidity);
    event NonceCancelled(address indexed appraiser, uint256 nonce);
    event AppraisalAccepted(
        address indexed asset,
        address indexed appraiser,
        uint256 nonce,
        uint256 valueUSDC,
        uint256 aiEstimateUSDC,
        uint256 aiLowUSDC,
        uint256 aiHighUSDC,
        bytes32 modelHash,
        bytes32 reportHash,
        string reportCid
    );
    event ValuationRecorded(
        address indexed asset,
        uint256 indexed index,
        uint256 valueUSDC,
        uint256 aiEstimateUSDC,
        uint256 appraisers,
        bool flagged,
        uint64 validUntil,
        address relayer
    );

    error BadBatch(uint256 appraisals, uint256 signatures, uint256 minAppraisers);
    error AssetMismatch(uint256 index);
    error InvalidAppraisal(uint256 index);
    error Expired(uint256 index, uint64 validUntil);
    error NotYetIssued(uint256 index, uint64 issuedAt);
    error ValidityTooLong(uint256 index);
    error NotAppraiser(address signer);
    error LicenseExpired(address appraiser, uint64 licensedUntil);
    error SignersNotSorted(uint256 index);
    error NonceAlreadyUsed(address appraiser, uint256 nonce);
    error StaleAppraisal(uint256 index, uint64 issuedAt, uint64 latestIssuedAt);
    error AppraisalsDisagree(uint256 minValue, uint256 maxValue, uint256 maxSpreadBps);
    error ModelMismatch(uint256 index);
    error InvalidParams();
    error NoFreshAppraisal(address asset);
    error AppraisalFlagged(address asset);
    error PriceOutsideBand(address asset, uint256 price, uint256 appraised, uint256 bandBps);

    constructor(address admin, address guardian, uint256 minAppraisers_, uint256 maxSpreadBps_, uint256 maxValidity_)
        EIP712("ValuationOracle", "1")
    {
        require(admin != address(0), "admin=0");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        if (guardian != address(0)) _grantRole(GUARDIAN_ROLE, guardian);
        _setParams(minAppraisers_, maxSpreadBps_, maxValidity_);
    }

    // ------------------------------------------------------------------ registry (admin / guardian)

    /// @notice Cấp quyền thẩm định viên kèm giấy phép. Sau bàn giao: chỉ AdminTimelock (đường chậm).
    function addAppraiser(address appraiser, string calldata licenseId, uint64 licensedUntil)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
    {
        if (appraiser == address(0) || licensedUntil <= block.timestamp || bytes(licenseId).length == 0) {
            revert InvalidParams();
        }
        _licenses[appraiser] = License(licenseId, licensedUntil);
        _grantRole(APPRAISER_ROLE, appraiser);
        emit AppraiserAdded(appraiser, licenseId, licensedUntil);
    }

    function removeAppraiser(address appraiser) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _revokeRole(APPRAISER_ROLE, appraiser);
        emit AppraiserRemoved(appraiser);
    }

    function setParams(uint256 minAppraisers_, uint256 maxSpreadBps_, uint256 maxValidity_)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
    {
        _setParams(minAppraisers_, maxSpreadBps_, maxValidity_);
    }

    /// @notice Thẩm định viên hủy một bản đã ký nhưng chưa ai nộp (ví dụ phát hiện sai số liệu).
    function cancelNonce(uint256 nonce) external {
        if (nonceUsed[msg.sender][nonce]) revert NonceAlreadyUsed(msg.sender, nonce);
        nonceUsed[msg.sender][nonce] = true;
        emit NonceCancelled(msg.sender, nonce);
    }

    function _setParams(uint256 minAppraisers_, uint256 maxSpreadBps_, uint256 maxValidity_) internal {
        if (minAppraisers_ == 0 || minAppraisers_ > MAX_BATCH || maxSpreadBps_ > BPS || maxValidity_ == 0) {
            revert InvalidParams();
        }
        if (maxValidity_ > 3 * 365 days) revert InvalidParams();
        minAppraisers = minAppraisers_;
        maxSpreadBps = maxSpreadBps_;
        maxValidity = maxValidity_;
        emit ParamsChanged(minAppraisers_, maxSpreadBps_, maxValidity_);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = APPRAISER_ROLE;
    }

    // ------------------------------------------------------------------ relay

    /// @notice Nộp một lô bản thẩm định đã ký cho cùng một tài sản (ai nộp cũng được).
    /// Chữ ký xếp theo địa chỉ người ký tăng dần (chống một người ký đếm hai lần).
    function submitAppraisals(Appraisal[] calldata appraisals, bytes[] calldata signatures)
        external
        returns (uint256 index)
    {
        uint256 n = appraisals.length;
        if (n == 0 || n != signatures.length || n < minAppraisers || n > MAX_BATCH) {
            revert BadBatch(n, signatures.length, minAppraisers);
        }
        address asset = appraisals[0].asset;
        Valuation storage prev = _latest[asset];
        index = valuationCount[asset] + 1;
        Batch memory b = Batch({
            asset: asset,
            latestIssued: prev.issuedAt,
            index: index,
            values: new uint256[](n),
            ais: new uint256[](n),
            reports: new bytes32[](n),
            modelHash: appraisals[0].modelHash,
            issuedAt: 0,
            validUntil: type(uint64).max,
            outside: false,
            // Bản đang ghi bị gắn cờ và còn hạn: lô này có thể là "ý kiến thứ hai" nộp riêng.
            secondOpinion: prev.flagged && isFresh(asset),
            prev: address(0)
        });
        for (uint256 i = 0; i < n; i++) {
            _accept(appraisals[i], signatures[i], i, b);
        }
        _sort(b.values);
        if ((b.values[n - 1] - b.values[0]) * BPS > maxSpreadBps * b.values[0]) {
            revert AppraisalsDisagree(b.values[0], b.values[n - 1], maxSpreadBps);
        }
        _sort(b.ais);
        uint256 value = _median(b.values);
        uint256 ai = _median(b.ais);
        uint256 support = n;
        // Ý kiến thứ hai đến trong giao dịch khác (ví dụ ai đó tách lô để nộp trước một nửa): các
        // thẩm định viên mới, khác hẳn người đã ký bản bị gắn cờ, ra giá khớp bản đó trong ngưỡng
        // maxSpreadBps -> cộng số người xác nhận. Nhờ vậy tách lô không chặn được việc gỡ cờ.
        if (b.secondOpinion) {
            uint256 pv = prev.valueUSDC;
            uint256 lo = b.values[0] < pv ? b.values[0] : pv;
            uint256 hi = b.values[n - 1] > pv ? b.values[n - 1] : pv;
            if ((hi - lo) * BPS <= maxSpreadBps * lo) support += prev.appraisers;
        }
        // Gắn cờ khi có thẩm định viên ra giá ngoài khoảng AI mà chưa có thêm ý kiến thứ hai.
        bool flagged = b.outside && support <= minAppraisers;
        valuationCount[asset] = index;
        _latest[asset] = Valuation({
            valueUSDC: value.toUint128(),
            aiEstimateUSDC: ai.toUint128(),
            issuedAt: b.issuedAt,
            validUntil: b.validUntil,
            recordedAt: uint64(block.timestamp),
            appraisers: uint16(support),
            flagged: flagged,
            modelHash: b.modelHash,
            reportHash: n == 1 ? b.reports[0] : keccak256(abi.encodePacked(b.reports))
        });
        emit ValuationRecorded(asset, index, value, ai, support, flagged, b.validUntil, msg.sender);
    }

    struct Batch {
        address asset;
        uint64 latestIssued;
        uint256 index;
        uint256[] values;
        uint256[] ais;
        bytes32[] reports;
        bytes32 modelHash;
        uint64 issuedAt;
        uint64 validUntil;
        bool outside;
        bool secondOpinion;
        address prev;
    }

    function _accept(Appraisal calldata a, bytes calldata signature, uint256 i, Batch memory b) internal {
        if (a.asset != b.asset) revert AssetMismatch(i);
        if (a.modelHash != b.modelHash) revert ModelMismatch(i);
        _checkFields(a, i);
        address signer = ECDSA.recover(appraisalDigest(a), signature);
        if (signer <= b.prev) revert SignersNotSorted(i);
        b.prev = signer;
        _checkAppraiser(signer);
        if (nonceUsed[signer][a.nonce]) revert NonceAlreadyUsed(signer, a.nonce);
        nonceUsed[signer][a.nonce] = true;
        // Chống "quay lui": không nộp một bản cũ hơn bản đang ghi (kể cả bản của người khác).
        // Cùng thời điểm ký thì được (hai thẩm định viên ký cùng giây, nộp ở hai giao dịch).
        if (a.issuedAt < b.latestIssued) revert StaleAppraisal(i, a.issuedAt, b.latestIssued);
        // Người đã ký bản đang bị gắn cờ thì không tự làm "ý kiến thứ hai" cho chính mình.
        // slither-disable-next-line incorrect-equality (exact sequence check is intended)
        if (lastSignedIndex[b.asset][signer] == b.index - 1) b.secondOpinion = false;
        lastSignedIndex[b.asset][signer] = b.index;
        b.values[i] = a.valueUSDC;
        b.ais[i] = a.aiEstimateUSDC;
        b.reports[i] = a.reportHash;
        if (a.valueUSDC < a.aiLowUSDC || a.valueUSDC > a.aiHighUSDC) b.outside = true;
        if (a.issuedAt > b.issuedAt) b.issuedAt = a.issuedAt;
        if (a.validUntil < b.validUntil) b.validUntil = a.validUntil;
        emit AppraisalAccepted(
            b.asset,
            signer,
            a.nonce,
            a.valueUSDC,
            a.aiEstimateUSDC,
            a.aiLowUSDC,
            a.aiHighUSDC,
            a.modelHash,
            a.reportHash,
            a.reportCid
        );
    }

    function _checkFields(Appraisal calldata a, uint256 i) internal view {
        if (
            a.asset == address(0) || a.valueUSDC == 0 || a.aiLowUSDC > a.aiEstimateUSDC
                || a.aiEstimateUSDC > a.aiHighUSDC || a.aiEstimateUSDC == 0 || a.validUntil <= a.issuedAt
        ) revert InvalidAppraisal(i);
        if (block.timestamp > a.validUntil) revert Expired(i, a.validUntil);
        if (a.issuedAt > block.timestamp) revert NotYetIssued(i, a.issuedAt);
        if (a.validUntil - a.issuedAt > maxValidity) revert ValidityTooLong(i);
    }

    function _checkAppraiser(address signer) internal view {
        if (!hasRole(APPRAISER_ROLE, signer)) revert NotAppraiser(signer);
        uint64 until = _licenses[signer].licensedUntil;
        if (until < block.timestamp) revert LicenseExpired(signer, until);
    }

    function _sort(uint256[] memory a) internal pure {
        for (uint256 i = 1; i < a.length; i++) {
            uint256 v = a[i];
            uint256 j = i;
            while (j > 0 && a[j - 1] > v) {
                a[j] = a[j - 1];
                j--;
            }
            a[j] = v;
        }
    }

    function _median(uint256[] memory sorted) internal pure returns (uint256) {
        uint256 n = sorted.length;
        // slither-disable-next-line weak-prng,incorrect-equality (parity of a length, not randomness)
        return n % 2 == 1 ? sorted[n / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2;
    }

    // ------------------------------------------------------------------ views

    function appraisalDigest(Appraisal calldata a) public view returns (bytes32) {
        bytes memory head = abi.encode(
            APPRAISAL_TYPEHASH, a.asset, a.valueUSDC, a.aiEstimateUSDC, a.aiLowUSDC, a.aiHighUSDC, a.modelHash
        );
        bytes memory tail = abi.encode(a.reportHash, keccak256(bytes(a.reportCid)), a.issuedAt, a.validUntil, a.nonce);
        return _hashTypedDataV4(keccak256(bytes.concat(head, tail)));
    }

    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }

    function license(address appraiser)
        external
        view
        returns (string memory licenseId, uint64 licensedUntil, bool active)
    {
        License storage l = _licenses[appraiser];
        return (l.licenseId, l.licensedUntil, hasRole(APPRAISER_ROLE, appraiser) && l.licensedUntil >= block.timestamp);
    }

    function latestValuation(address asset) external view returns (Valuation memory) {
        return _latest[asset];
    }

    function isFresh(address asset) public view returns (bool) {
        Valuation storage v = _latest[asset];
        return v.valueUSDC != 0 && block.timestamp <= v.validUntil;
    }

    /// @notice Dùng làm hành động đầu tiên của đề xuất rao bán: timelock gọi hàm này lúc thực thi,
    /// nên đề xuất chỉ chạy được khi tài sản có bản thẩm định còn hạn và không bị gắn cờ.
    function requireFreshAppraisal(address asset) external view returns (uint256 valueUSDC) {
        if (!isFresh(asset)) revert NoFreshAppraisal(asset);
        if (_latest[asset].flagged) revert AppraisalFlagged(asset);
        return _latest[asset].valueUSDC;
    }

    /// @notice Giá toàn bộ tài sản `totalPriceUSDC` lệch giá thẩm định bao nhiêu (bps).
    function deviationBps(address asset, uint256 totalPriceUSDC) public view returns (uint256) {
        uint256 v = _latest[asset].valueUSDC;
        // slither-disable-next-line incorrect-equality (0 = no valuation recorded)
        if (v == 0) revert NoFreshAppraisal(asset);
        uint256 diff = totalPriceUSDC > v ? totalPriceUSDC - v : v - totalPriceUSDC;
        return diff * BPS / v;
    }

    function requirePriceWithinBand(address asset, uint256 totalPriceUSDC, uint256 bandBps) external view {
        if (!isFresh(asset)) revert NoFreshAppraisal(asset);
        if (_latest[asset].flagged) revert AppraisalFlagged(asset);
        if (deviationBps(asset, totalPriceUSDC) > bandBps) {
            revert PriceOutsideBand(asset, totalPriceUSDC, _latest[asset].valueUSDC, bandBps);
        }
    }
}
