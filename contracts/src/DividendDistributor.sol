// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {MerkleProof} from "@openzeppelin/contracts/utils/cryptography/MerkleProof.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @dev The part of AssetToken this contract reads (freeze list of that asset).
interface IFreezableAsset {
    function isFrozen(address account) external view returns (bool);
}

/// @title DividendDistributor — chia cổ tức kiểu "pull" bằng Merkle proof
/// @notice Một hợp đồng dùng chung cho mọi AssetToken (giống PrimarySale/DocumentRegistry).
/// 1. Backend chụp snapshot số dư token tại `snapshotBlock`, chia `total` mUSDC theo tỉ lệ và
///    dựng cây Merkle với lá = keccak256(bytes.concat(keccak256(abi.encode(account, amount))))
///    (chuẩn OpenZeppelin StandardMerkleTree, băm 2 lần để chống second-preimage).
/// 2. Issuer (giữ ISSUER_ROLE trên chính AssetToken đó) gọi createDistribution: hợp đồng kéo
///    đủ `total` mUSDC vào (transferFrom) và chỉ lưu merkleRoot 32 byte, không lưu danh sách.
/// 3. Mỗi nhà đầu tư tự claim kèm proof. Chỉ ví đã KYC (IdentityRegistry.isVerified) và không
///    bị đóng băng với tài sản đó mới nhận được; ví bị chặn vẫn giữ quyền nhận nếu được gỡ chặn
///    trước hạn. Mỗi (đợt, ví) chỉ claim được một lần.
/// 4. Sau `deadline`, issuer thu hồi phần chưa ai nhận (reclaim) về ví đã nạp tiền.
/// Hợp đồng không có admin: không ai rút được tiền của đợt khác hay đổi root sau khi tạo.
/// Mỗi đợt có sổ riêng (`claimed <= total`), nên một root sai chỉ ảnh hưởng chính đợt đó.
contract DividendDistributor is ReentrancyGuard {
    using SafeERC20 for IERC20;

    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    uint64 public constant MIN_CLAIM_PERIOD = 1 hours;
    uint64 public constant MAX_CLAIM_PERIOD = 3650 days;

    IERC20 public immutable paymentToken;
    IdentityRegistry public immutable identityRegistry;

    struct Distribution {
        address assetToken;
        address issuer; // ví đã nạp tiền, nhận lại phần dư khi reclaim
        bytes32 merkleRoot;
        uint256 total; // mUSDC đã nạp = tổng các lá
        uint256 claimed; // mUSDC đã được nhận
        uint64 snapshotBlock;
        uint64 deadline; // unix time, claim được khi block.timestamp <= deadline
        bool reclaimed;
    }

    /// @notice Id đợt tiếp theo; id bắt đầu từ 1 (0 = không tồn tại).
    uint256 public nextDistributionId = 1;
    mapping(uint256 => Distribution) public distributions;
    mapping(uint256 => mapping(address => bool)) private _claimed;

    event DistributionCreated(
        uint256 indexed distributionId,
        address indexed assetToken,
        address indexed issuer,
        bytes32 merkleRoot,
        uint256 total,
        uint64 snapshotBlock,
        uint64 deadline
    );
    event Claimed(uint256 indexed distributionId, address indexed account, uint256 amount);
    event Reclaimed(uint256 indexed distributionId, address indexed issuer, uint256 amount);

    error NotIssuer(address signer, address assetToken);
    error EmptyDistribution();
    error ZeroMerkleRoot();
    error InvalidSnapshot(uint256 snapshotBlock);
    error InvalidDeadline(uint64 deadline);
    error UnknownDistribution(uint256 distributionId);
    error ClaimClosed(uint256 distributionId, uint64 deadline);
    error AlreadyClaimed(uint256 distributionId, address account);
    error NotVerified(address account);
    error AccountFrozen(address account);
    error InvalidProof();
    error ExceedsDistribution(uint256 distributionId);
    error ClaimStillOpen(uint256 distributionId, uint64 deadline);
    error AlreadyReclaimed(uint256 distributionId);

    constructor(address paymentToken_, address identityRegistry_) {
        require(paymentToken_ != address(0), "payment=0");
        require(identityRegistry_ != address(0), "registry=0");
        paymentToken = IERC20(paymentToken_);
        identityRegistry = IdentityRegistry(identityRegistry_);
    }

    /// @notice Issuer nạp `total` mUSDC (cần approve trước) và công bố root của cây phân bổ.
    /// @param snapshotBlock khối đã chụp số dư; phải là khối đã qua (< block.number).
    function createDistribution(
        address assetToken,
        bytes32 merkleRoot,
        uint256 total,
        uint64 snapshotBlock,
        uint64 deadline
    ) external nonReentrant returns (uint256 id) {
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) revert NotIssuer(msg.sender, assetToken);
        if (total == 0) revert EmptyDistribution();
        if (merkleRoot == bytes32(0)) revert ZeroMerkleRoot();
        if (snapshotBlock >= block.number) revert InvalidSnapshot(snapshotBlock);
        if (deadline < block.timestamp + MIN_CLAIM_PERIOD || deadline > block.timestamp + MAX_CLAIM_PERIOD) {
            revert InvalidDeadline(deadline);
        }

        id = nextDistributionId++;
        distributions[id] = Distribution({
            assetToken: assetToken,
            issuer: msg.sender,
            merkleRoot: merkleRoot,
            total: total,
            claimed: 0,
            snapshotBlock: snapshotBlock,
            deadline: deadline,
            reclaimed: false
        });
        paymentToken.safeTransferFrom(msg.sender, address(this), total);
        emit DistributionCreated(id, assetToken, msg.sender, merkleRoot, total, snapshotBlock, deadline);
    }

    /// @notice Nhận cổ tức của `account` trong đợt `id`. Ai gọi cũng được (ví dụ backend trả gas
    /// hộ), nhưng tiền luôn chuyển tới chính `account` nằm trong lá.
    function claim(uint256 id, address account, uint256 amount, bytes32[] calldata proof) external nonReentrant {
        Distribution storage d = distributions[id];
        if (d.assetToken == address(0)) revert UnknownDistribution(id);
        if (block.timestamp > d.deadline) revert ClaimClosed(id, d.deadline);
        if (_claimed[id][account]) revert AlreadyClaimed(id, account);
        if (!identityRegistry.isVerified(account)) revert NotVerified(account);
        if (IFreezableAsset(d.assetToken).isFrozen(account)) revert AccountFrozen(account);

        bytes32 leaf = keccak256(bytes.concat(keccak256(abi.encode(account, amount))));
        if (!MerkleProof.verifyCalldata(proof, d.merkleRoot, leaf)) revert InvalidProof();
        // Phòng thủ: root lỗi cũng không thể rút quá số đã nạp cho đợt này.
        if (d.claimed + amount > d.total) revert ExceedsDistribution(id);

        _claimed[id][account] = true;
        d.claimed += amount;
        paymentToken.safeTransfer(account, amount);
        emit Claimed(id, account, amount);
    }

    /// @notice Sau hạn, issuer của tài sản thu hồi phần chưa nhận về ví đã nạp tiền.
    function reclaim(uint256 id) external nonReentrant returns (uint256 amount) {
        Distribution storage d = distributions[id];
        if (d.assetToken == address(0)) revert UnknownDistribution(id);
        if (msg.sender != d.issuer && !IAccessControl(d.assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, d.assetToken);
        }
        if (block.timestamp <= d.deadline) revert ClaimStillOpen(id, d.deadline);
        if (d.reclaimed) revert AlreadyReclaimed(id);

        d.reclaimed = true;
        amount = d.total - d.claimed;
        if (amount > 0) paymentToken.safeTransfer(d.issuer, amount);
        emit Reclaimed(id, d.issuer, amount);
    }

    function isClaimed(uint256 id, address account) external view returns (bool) {
        return _claimed[id][account];
    }

    /// @notice mUSDC còn nằm trong đợt (chưa nhận, chưa thu hồi).
    function remaining(uint256 id) external view returns (uint256) {
        Distribution storage d = distributions[id];
        return d.reclaimed ? 0 : d.total - d.claimed;
    }

    /// @notice Kiểm tra proof mà không gửi giao dịch (UI/cast dùng để thử trước).
    function verifyClaim(uint256 id, address account, uint256 amount, bytes32[] calldata proof)
        external
        view
        returns (bool)
    {
        bytes32 leaf = keccak256(bytes.concat(keccak256(abi.encode(account, amount))));
        return MerkleProof.verifyCalldata(proof, distributions[id].merkleRoot, leaf);
    }
}
