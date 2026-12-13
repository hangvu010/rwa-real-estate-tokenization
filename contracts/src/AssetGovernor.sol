// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Governor} from "@openzeppelin/contracts/governance/Governor.sol";
import {GovernorSettings} from "@openzeppelin/contracts/governance/extensions/GovernorSettings.sol";
import {GovernorCountingSimple} from "@openzeppelin/contracts/governance/extensions/GovernorCountingSimple.sol";
import {GovernorVotes} from "@openzeppelin/contracts/governance/extensions/GovernorVotes.sol";
import {
    GovernorVotesQuorumFraction
} from "@openzeppelin/contracts/governance/extensions/GovernorVotesQuorumFraction.sol";
import {GovernorTimelockControl} from "@openzeppelin/contracts/governance/extensions/GovernorTimelockControl.sol";
import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {IVotes} from "@openzeppelin/contracts/governance/utils/IVotes.sol";
import {AssetToken} from "./AssetToken.sol";
import {IIdentityRegistry} from "./IIdentityRegistry.sol";

/// @dev Minimal surface so AssetGovernor does not depend on the full Marketplace ABI.
interface IMarketplaceEscrowVotes {
    function escrowedVotesOf(address asset, address seller, uint256 timepoint) external view returns (uint256);
}

/// @title AssetGovernor — biểu quyết của người giữ token cho MỘT bất động sản
/// @notice OpenZeppelin Governor, mỗi tài sản một bộ (governor + timelock + PropertyRecord):
/// - Phiếu bầu = số dư token tại khối snapshot của đề xuất (AssetToken là nguồn phiếu IERC5805,
///   tự ủy quyền cho chính mình). Mua thêm hay chuyển token sau snapshot không đổi số phiếu.
/// - Chỉ ví đã KYC (IdentityRegistry.isVerified) và không bị đóng băng với tài sản này mới được
///   đề xuất / bỏ phiếu; điều kiện tuân thủ xét tại thời điểm hành động.
/// - Ví issuer (giữ hàng tồn chưa bán) không có phiếu, nhưng được quyền tạo đề xuất (đơn vị phát
///   hành / quản lý trình phương án để người giữ token quyết), không cần đạt ngưỡng phiếu.
/// - Quorum = phần trăm của "nguồn cung có quyền biểu quyết" (không tính token issuer giữ).
/// - Đề xuất thông qua phải xếp hàng (queue) vào TimelockController và chỉ thực thi sau minDelay.
/// - Token đang escrow trên Marketplace (nếu `marketplace` đã cấu hình) vẫn tính phiếu cho người bán.
contract AssetGovernor is
    Governor,
    GovernorSettings,
    GovernorCountingSimple,
    GovernorVotes,
    GovernorVotesQuorumFraction,
    GovernorTimelockControl
{
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    /// @dev Business proposal templates (P2-07). `propose` leaves template at OTHER (0).
    uint8 public constant TEMPLATE_OTHER = 0;
    uint8 public constant TEMPLATE_SELL_ASSET = 1;
    uint8 public constant TEMPLATE_MAJOR_RENOVATION = 2;
    uint8 public constant TEMPLATE_CHANGE_MANAGER = 3;
    uint8 public constant TEMPLATE_CHANGE_RENT = 4;
    uint8 public constant TEMPLATE_ACCEPT_BUYBACK = 5;
    uint8 public constant TEMPLATE_NEW_ISSUANCE = 6;

    AssetToken public immutable asset;
    IIdentityRegistry public immutable identityRegistry;

    /// @notice Optional Marketplace whose escrowed balances still count for the seller's votes.
    /// Zero = legacy behaviour (escrowed tokens do not add seller votes).
    address public marketplace;
    /// @notice AssetGovernanceFactory that deployed this governor (may call setMarketplace).
    address public immutable marketplaceSetter;

    /// @notice Template recorded by `proposeTyped` (0 = OTHER / legacy `propose`).
    mapping(uint256 proposalId => uint8 template) public proposalTemplate;
    /// @notice True for ACCEPT_BUYBACK proposals: any address with ISSUER_ROLE cannot vote (COI).
    /// @dev Does not cover secondary wallets that lack ISSUER_ROLE.
    mapping(uint256 proposalId => bool excluded) public proposalIssuerVoteExcluded;

    error VoterNotVerified(address account);
    error VoterFrozen(address account);
    error NoVotingPower(address account, uint256 snapshot);
    error NotAssetAdmin(address account);
    error UnknownProposalTemplate(uint8 template);
    error IssuerVoteExcluded(address account);

    event MarketplaceUpdated(address indexed marketplace);
    event ProposalTyped(uint256 indexed proposalId, uint8 template);

    constructor(
        string memory name_,
        AssetToken asset_,
        TimelockController timelock_,
        uint48 votingDelay_,
        uint32 votingPeriod_,
        uint256 proposalThreshold_,
        uint256 quorumPercent_,
        address marketplaceSetter_
    )
        Governor(name_)
        GovernorSettings(votingDelay_, votingPeriod_, proposalThreshold_)
        GovernorVotes(IVotes(address(asset_)))
        GovernorVotesQuorumFraction(quorumPercent_)
        GovernorTimelockControl(timelock_)
    {
        asset = asset_;
        identityRegistry = asset_.identityRegistry();
        require(marketplaceSetter_ != address(0), "setter=0");
        marketplaceSetter = marketplaceSetter_;
    }

    /// @notice Ví có đủ điều kiện tuân thủ để tham gia biểu quyết lúc này không.
    function isEligible(address account) public view returns (bool) {
        return identityRegistry.isVerified(account) && !asset.isFrozen(account);
    }

    function _requireEligible(address account) internal view {
        if (!identityRegistry.isVerified(account)) revert VoterNotVerified(account);
        if (asset.isFrozen(account)) revert VoterFrozen(account);
    }

    /// @dev Issuer có thể trình đề xuất không cần ngưỡng phiếu; người giữ token phải KYC,
    /// không bị đóng băng và đạt proposalThreshold (kiểm trong Governor.propose).
    function propose(
        address[] memory targets,
        uint256[] memory values,
        bytes[] memory calldatas,
        string memory description
    ) public override returns (uint256) {
        address proposer = _msgSender();
        _requireEligible(proposer);
        if (asset.hasRole(ISSUER_ROLE, proposer)) {
            if (!_isValidDescriptionForProposer(proposer, description)) revert GovernorRestrictedProposer(proposer);
            return _propose(targets, values, calldatas, description, proposer);
        }
        return super.propose(targets, values, calldatas, description);
    }

    /// @notice Same as `propose`, but records a business template for threshold / COI rules.
    /// @dev Template 0 (OTHER) is allowed; values above NEW_ISSUANCE revert.
    function proposeTyped(
        uint8 template,
        address[] memory targets,
        uint256[] memory values,
        bytes[] memory calldatas,
        string memory description
    ) public returns (uint256 proposalId) {
        if (template > TEMPLATE_NEW_ISSUANCE) revert UnknownProposalTemplate(template);
        proposalId = propose(targets, values, calldatas, description);
        proposalTemplate[proposalId] = template;
        // Any ACCEPT_BUYBACK excludes ISSUER_ROLE votes (conflict of interest with issuer inventory).
        if (template == TEMPLATE_ACCEPT_BUYBACK) {
            proposalIssuerVoteExcluded[proposalId] = true;
        }
        emit ProposalTyped(proposalId, template);
    }

    /// @notice Wire the secondary Marketplace so escrowed tokens still vote for the seller.
    /// Callable by AssetToken DEFAULT_ADMIN_ROLE or the factory that deployed this governor.
    /// Unset (address(0)) keeps legacy behaviour (escrow does not add seller votes).
    function setMarketplace(address marketplace_) external {
        if (msg.sender != marketplaceSetter && !asset.hasRole(asset.DEFAULT_ADMIN_ROLE(), msg.sender)) {
            revert NotAssetAdmin(msg.sender);
        }
        // slither-disable-next-line missing-zero-check (address(0) intentionally clears escrow vote wiring)
        marketplace = marketplace_;
        emit MarketplaceUpdated(marketplace_);
    }

    /// @dev Ví không đủ điều kiện tuân thủ có 0 phiếu (cả khi tính ngưỡng đề xuất).
    /// Phiếu = số dư token tại snapshot + token đang escrow trên Marketplace (nếu đã cấu hình).
    /// Escrow votes are attributed to the seller wallet (AssetToken is self-delegation only).
    function _getVotes(address account, uint256 timepoint, bytes memory params)
        internal
        view
        override(Governor, GovernorVotes)
        returns (uint256)
    {
        if (!isEligible(account)) return 0;
        uint256 votes = super._getVotes(account, timepoint, params);
        address market = marketplace;
        if (market != address(0)) {
            votes += IMarketplaceEscrowVotes(market).escrowedVotesOf(address(asset), account, timepoint);
        }
        return votes;
    }

    /// @dev Từ chối rõ ràng thay vì ghi một phiếu 0: ví chưa KYC, bị đóng băng, hoặc không có
    /// token tại snapshot (ví dụ nhận token sau khi đề xuất mở).
    /// ACCEPT_BUYBACK: mọi ví giữ ISSUER_ROLE bị loại (xung đột lợi ích với hàng tồn issuer).
    function _castVote(uint256 proposalId, address account, uint8 support, string memory reason, bytes memory params)
        internal
        override
        returns (uint256)
    {
        _requireEligible(account);
        if (proposalIssuerVoteExcluded[proposalId] && asset.hasRole(ISSUER_ROLE, account)) {
            revert IssuerVoteExcluded(account);
        }
        uint256 snapshot = proposalSnapshot(proposalId);
        if (state(proposalId) == ProposalState.Active && _getVotes(account, snapshot, params) == 0) {
            revert NoVotingPower(account, snapshot);
        }
        return super._castVote(proposalId, account, support, reason, params);
    }

    /// @dev SELL_ASSET: forVotes * 3 >= (forVotes + againstVotes) * 2 (≥ 66.7%, integer so 66.6% fails).
    /// Other templates keep GovernorCountingSimple (forVotes > againstVotes).
    function _voteSucceeded(uint256 proposalId)
        internal
        view
        override(Governor, GovernorCountingSimple)
        returns (bool)
    {
        (uint256 againstVotes, uint256 forVotes,) = proposalVotes(proposalId);
        if (proposalTemplate[proposalId] == TEMPLATE_SELL_ASSET) {
            uint256 total = forVotes + againstVotes;
            if (total == 0) return false;
            return forVotes * 3 >= total * 2;
        }
        return forVotes > againstVotes;
    }

    // ------------------------------------------------------------ required overrides

    function votingDelay() public view override(Governor, GovernorSettings) returns (uint256) {
        return super.votingDelay();
    }

    function votingPeriod() public view override(Governor, GovernorSettings) returns (uint256) {
        return super.votingPeriod();
    }

    function quorum(uint256 blockNumber) public view override(Governor, GovernorVotesQuorumFraction) returns (uint256) {
        return super.quorum(blockNumber);
    }

    function state(uint256 proposalId) public view override(Governor, GovernorTimelockControl) returns (ProposalState) {
        return super.state(proposalId);
    }

    function proposalNeedsQueuing(uint256 proposalId)
        public
        view
        override(Governor, GovernorTimelockControl)
        returns (bool)
    {
        return super.proposalNeedsQueuing(proposalId);
    }

    function proposalThreshold() public view override(Governor, GovernorSettings) returns (uint256) {
        return super.proposalThreshold();
    }

    function _queueOperations(
        uint256 proposalId,
        address[] memory targets,
        uint256[] memory values,
        bytes[] memory calldatas,
        bytes32 descriptionHash
    ) internal override(Governor, GovernorTimelockControl) returns (uint48) {
        return super._queueOperations(proposalId, targets, values, calldatas, descriptionHash);
    }

    function _executeOperations(
        uint256 proposalId,
        address[] memory targets,
        uint256[] memory values,
        bytes[] memory calldatas,
        bytes32 descriptionHash
    ) internal override(Governor, GovernorTimelockControl) {
        super._executeOperations(proposalId, targets, values, calldatas, descriptionHash);
    }

    function _cancel(
        address[] memory targets,
        uint256[] memory values,
        bytes[] memory calldatas,
        bytes32 descriptionHash
    ) internal override(Governor, GovernorTimelockControl) returns (uint256) {
        return super._cancel(targets, values, calldatas, descriptionHash);
    }

    function _executor() internal view override(Governor, GovernorTimelockControl) returns (address) {
        return super._executor();
    }
}
