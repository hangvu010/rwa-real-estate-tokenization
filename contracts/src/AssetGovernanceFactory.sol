// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IERC20Metadata} from "@openzeppelin/contracts/token/ERC20/extensions/IERC20Metadata.sol";
import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {AssetFactory} from "./AssetFactory.sol";
import {AssetGovernor} from "./AssetGovernor.sol";
import {AssetToken} from "./AssetToken.sol";
import {GovernorDeployer, TimelockDeployer} from "./GovernanceDeployers.sol";

/// @title AssetGovernanceFactory — tạo bộ quản trị (Governor + Timelock + PropertyRecord) cho từng tài sản
/// @notice Issuer của tài sản (hoặc admin) bật biểu quyết cho tài sản một lần. Thông số biểu quyết
/// (độ trễ, thời gian bỏ phiếu, ngưỡng đề xuất, quorum, thời gian khóa) lấy từ cấu hình chung của
/// factory do admin đặt, nên issuer không tự hạ được quorum cho tài sản của mình.
/// Timelock của tài sản: PROPOSER/CANCELLER = governor, EXECUTOR = mọi người (sau thời gian khóa),
/// CANCELLER thêm `guardian` (multisig admin) để chặn một đề xuất trái luật trong thời gian khóa;
/// không còn admin nào (factory tự bỏ quyền) nên chỉ chính timelock (qua biểu quyết) đổi được vai trò.
contract AssetGovernanceFactory is SeparatedAccessControl {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    /// @notice A timelock with no delay would let a passed proposal run before holders can react.
    uint256 public constant MIN_TIMELOCK_DELAY = 60;
    uint256 public constant MAX_TIMELOCK_DELAY = 30 days;

    struct Config {
        uint48 votingDelay; // khối, từ lúc đề xuất tới lúc mở bỏ phiếu (snapshot = khối đề xuất + delay)
        uint32 votingPeriod; // khối mở bỏ phiếu
        uint256 proposalThreshold; // số token (18 decimals) tối thiểu để tạo đề xuất
        uint256 quorumPercent; // % nguồn cung có quyền biểu quyết
        uint256 timelockDelay; // giây chờ sau khi xếp hàng
    }

    struct Governance {
        address governor;
        address timelock;
        address record;
    }

    AssetFactory public immutable assetFactory;
    GovernorDeployer public immutable governorDeployer;
    TimelockDeployer public immutable timelockDeployer;

    Config public config;
    address public guardian;
    /// @notice Secondary Marketplace wired into every new AssetGovernor (escrow votes for sellers).
    /// Zero = governors keep legacy behaviour until admin calls AssetGovernor.setMarketplace.
    address public marketplace;
    mapping(address => Governance) public governanceOf;
    address[] public governedAssets;

    event GovernanceCreated(
        address indexed asset, address governor, address timelock, address record, address indexed createdBy
    );
    event ConfigUpdated(
        uint48 votingDelay, uint32 votingPeriod, uint256 proposalThreshold, uint256 quorumPercent, uint256 timelockDelay
    );
    event GuardianUpdated(address guardian);
    event MarketplaceUpdated(address marketplace);

    error NotAnAsset(address asset);
    error NotAssetIssuer(address caller, address asset);
    error GovernanceExists(address asset);
    error InvalidConfig();

    constructor(
        address admin,
        AssetFactory assetFactory_,
        GovernorDeployer governorDeployer_,
        TimelockDeployer timelockDeployer_,
        Config memory config_,
        // slither-disable-next-line missing-zero-check (guardian = 0: no extra canceller)
        address guardian_
    ) {
        require(admin != address(0), "admin=0");
        require(
            address(assetFactory_) != address(0) && address(governorDeployer_) != address(0)
                && address(timelockDeployer_) != address(0),
            "zero"
        );
        assetFactory = assetFactory_;
        governorDeployer = governorDeployer_;
        timelockDeployer = timelockDeployer_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _setConfig(config_);
        guardian = guardian_;
        emit GuardianUpdated(guardian_);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](0);
    }

    function setConfig(Config calldata config_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setConfig(config_);
    }

    // slither-disable-next-line missing-zero-check (guardian = 0 removes the extra canceller)
    function setGuardian(address guardian_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        guardian = guardian_;
        emit GuardianUpdated(guardian_);
    }

    /// @notice Marketplace address copied onto each new governor at createGovernance time.
    function setMarketplace(address marketplace_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        // slither-disable-next-line missing-zero-check (address(0) disables auto-wiring)
        marketplace = marketplace_;
        emit MarketplaceUpdated(marketplace_);
    }

    function _setConfig(Config memory c) internal {
        if (
            c.votingPeriod == 0 || c.quorumPercent == 0 || c.quorumPercent > 100 || c.timelockDelay < MIN_TIMELOCK_DELAY
                || c.timelockDelay > MAX_TIMELOCK_DELAY
        ) {
            revert InvalidConfig();
        }
        config = c;
        emit ConfigUpdated(c.votingDelay, c.votingPeriod, c.proposalThreshold, c.quorumPercent, c.timelockDelay);
    }

    function governedCount() external view returns (uint256) {
        return governedAssets.length;
    }

    // slither-disable-next-line reentrancy-benign,reentrancy-events,reentrancy-no-eth (callees are the immutable deployers and a factory-made asset; docs/slither.md)
    function createGovernance(address asset) external returns (address governor, address timelock, address record) {
        if (!assetFactory.isAsset(asset)) revert NotAnAsset(asset);
        if (!IAccessControl(asset).hasRole(ISSUER_ROLE, msg.sender) && !hasRole(DEFAULT_ADMIN_ROLE, msg.sender)) {
            revert NotAssetIssuer(msg.sender, asset);
        }
        if (governanceOf[asset].governor != address(0)) revert GovernanceExists(asset);

        Config memory c = config;
        timelock = timelockDeployer.deployTimelock(c.timelockDelay, address(this));
        governor = governorDeployer.deploy(
            string.concat(IERC20Metadata(asset).symbol(), " Governor"),
            AssetToken(asset),
            TimelockController(payable(timelock)),
            c.votingDelay,
            c.votingPeriod,
            c.proposalThreshold,
            c.quorumPercent
        );
        record = timelockDeployer.deployRecord(asset, timelock);

        TimelockController tl = TimelockController(payable(timelock));
        tl.grantRole(tl.PROPOSER_ROLE(), governor);
        tl.grantRole(tl.CANCELLER_ROLE(), governor);
        if (guardian != address(0)) tl.grantRole(tl.CANCELLER_ROLE(), guardian);
        tl.renounceRole(tl.DEFAULT_ADMIN_ROLE(), address(this));

        // Effects before external call (CEI): record governance mapping, then wire marketplace.
        governanceOf[asset] = Governance(governor, timelock, record);
        governedAssets.push(asset);

        // P2-04: wire escrow votes so listed tokens still count for the seller.
        if (marketplace != address(0)) {
            AssetGovernor(payable(governor)).setMarketplace(marketplace);
        }

        emit GovernanceCreated(asset, governor, timelock, record, msg.sender);
    }
}
