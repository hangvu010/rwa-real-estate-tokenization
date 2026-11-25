// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title AssetToken — compliance-gated ERC-20 for one real-estate asset
/// @notice Roles: DEFAULT_ADMIN_ROLE grants/revokes ISSUER_ROLE and may pause.
/// Compliance (freeze, forced recovery) is whoever holds COMPLIANCE_ROLE in the
/// shared IdentityRegistry, so the admin manages compliance in one place and
/// cannot freeze or move balances itself.
///
/// On-chain compliance rules (simplified model of Vietnamese real-estate law,
/// set per asset by compliance):
/// - foreignCapBps: total balance of foreign investors (IdentityRegistry.isForeign)
///   may not exceed this share of totalSupply. Default 3000 = 30%, mirroring the
///   apartment-building cap in Luật Nhà ở 2023 (Art. 19). Only transfers that
///   increase foreign holdings are checked; a later burn or nationality change
///   can leave the asset above the cap, which then only blocks new foreign buys.
/// - maxHolders: max number of addresses with a non-zero balance (issuer wallet
///   included). 0 = unlimited. Lowering it below the current count only blocks
///   new holders.
/// - lockupPeriod: tokens received in the primary market (mint, or a transfer
///   from an ISSUER_ROLE wallet such as PrimarySale) cannot leave the buyer's
///   wallet until the lock-up ends. A new primary purchase during the lock-up adds
///   to the locked amount and restarts the timer for the whole locked amount.
/// Compliance forcedTransfer bypasses all rules (recovery must always work) but
/// still keeps holder/foreign accounting exact.
contract AssetToken is ERC20, SeparatedAccessControl, Pausable {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    IdentityRegistry public immutable identityRegistry;
    string public metadataURI;
    /// @notice sha256 of the exact metadata bytes addressed by `metadataURI`.
    bytes32 public metadataHash;
    mapping(address => bool) private _frozen;
    bool private _forcing;

    uint16 public constant BPS = 10_000;
    uint64 public constant MAX_LOCKUP = 3650 days;

    uint16 public foreignCapBps = 3000;
    uint32 public maxHolders = 50;
    uint64 public lockupPeriod;

    /// @notice Appraised value of the whole property in raw mUSDC (6 decimals). 0 = not valued yet.
    uint256 public valuation;
    uint64 public valuationUpdatedAt;

    uint256 public holderCount;
    uint256 public foreignHeld;
    /// @dev Nationality last used to count this holder's balance in `foreignHeld`.
    mapping(address => bool) private _countedForeign;
    mapping(address => uint256) private _lockedAmount;
    mapping(address => uint64) private _lockedUntil;

    event Frozen(address indexed account, bool status);
    event MetadataURIUpdated(string uri);
    event MetadataUpdated(string uri, bytes32 contentHash);
    event ForcedTransfer(address indexed from, address indexed to, uint256 amount);
    event ComplianceRulesUpdated(uint16 foreignCapBps, uint32 maxHolders, uint64 lockupPeriod);
    event TokensLockedUntil(address indexed holder, uint256 lockedAmount, uint64 until);
    event ForeignStatusSynced(address indexed holder, bool foreign);
    event ValuationUpdated(uint256 oldValuation, uint256 newValuation, address indexed issuer);

    error NotVerified(address account);
    error AccountFrozen(address account);
    error NotCompliance(address account);
    error ForeignCapExceeded(uint256 foreignAfter, uint256 cap);
    error MaxHoldersReached(uint256 maxHolders);
    error TokensLocked(address holder, uint256 lockedUntil);
    error InvalidRule();
    error InvalidValuation();

    constructor(
        string memory name_,
        string memory symbol_,
        address admin,
        address issuer,
        address identityRegistry_,
        string memory metadataURI_,
        bytes32 metadataHash_
    ) ERC20(name_, symbol_) {
        require(admin != address(0) && issuer != address(0), "role=0");
        require(identityRegistry_ != address(0), "registry=0");

        identityRegistry = IdentityRegistry(identityRegistry_);
        metadataURI = metadataURI_;
        metadataHash = metadataHash_;

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
    }

    modifier onlyCompliance() {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        _;
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = ISSUER_ROLE;
    }

    function setMetadataURI(string calldata uri) external onlyRole(ISSUER_ROLE) {
        metadataURI = uri;
        emit MetadataURIUpdated(uri);
    }

    /// @notice Issuer publishes a new metadata CID and the sha256 of those exact bytes.
    function setMetadata(string calldata uri, bytes32 contentHash) external onlyRole(ISSUER_ROLE) {
        metadataURI = uri;
        metadataHash = contentHash;
        emit MetadataURIUpdated(uri);
        emit MetadataUpdated(uri, contentHash);
    }

    /// @notice Issuer records a new appraisal of the whole property (raw mUSDC). Only the
    /// figure lives on-chain; the appraisal report itself is a document pinned to IPFS.
    function updateValuation(uint256 newValuation) external onlyRole(ISSUER_ROLE) {
        if (newValuation == 0) revert InvalidValuation();
        uint256 old = valuation;
        valuation = newValuation;
        valuationUpdatedAt = uint64(block.timestamp);
        emit ValuationUpdated(old, newValuation, msg.sender);
    }

    /// @notice Valuation per whole token (raw mUSDC per 1e18 units); 0 before valuation or mint.
    function valuationPerToken() external view returns (uint256) {
        uint256 supply = totalSupply();
        return supply == 0 ? 0 : (valuation * 1e18) / supply;
    }

    function mint(address to, uint256 amount) external onlyRole(ISSUER_ROLE) {
        _mint(to, amount);
    }

    function setFrozen(address account, bool frozen) external onlyCompliance {
        _frozen[account] = frozen;
        emit Frozen(account, frozen);
    }

    function isFrozen(address account) external view returns (bool) {
        return _frozen[account];
    }

    // ---------------------------------------------------------------- rules

    /// @notice Compliance sets the per-asset rules. capBps <= 10000, maxHolders 0 = unlimited.
    function setComplianceRules(uint16 capBps, uint32 maxHolders_, uint64 lockupSeconds)
        external
        onlyCompliance
    {
        if (capBps > BPS || lockupSeconds > MAX_LOCKUP) revert InvalidRule();
        foreignCapBps = capBps;
        maxHolders = maxHolders_;
        lockupPeriod = lockupSeconds;
        emit ComplianceRulesUpdated(capBps, maxHolders_, lockupSeconds);
    }

    /// @notice Re-count `account` after compliance changed its nationality. Anyone may call.
    function syncForeignStatus(address account) external {
        _syncForeign(account);
    }

    /// @notice Max foreign holding allowed right now (raw units).
    function foreignCap() public view returns (uint256) {
        return (totalSupply() * foreignCapBps) / BPS;
    }

    /// @notice Current foreign share of supply in basis points.
    function foreignShareBps() external view returns (uint256) {
        uint256 supply = totalSupply();
        return supply == 0 ? 0 : (foreignHeld * BPS) / supply;
    }

    function lockedBalanceOf(address account) public view returns (uint256) {
        if (block.timestamp >= _lockedUntil[account]) return 0;
        uint256 locked = _lockedAmount[account];
        uint256 bal = balanceOf(account);
        return locked < bal ? locked : bal;
    }

    function lockedUntil(address account) external view returns (uint64) {
        return block.timestamp >= _lockedUntil[account] ? 0 : _lockedUntil[account];
    }

    /// @notice Free balance the holder can move now.
    function transferableBalanceOf(address account) external view returns (uint256) {
        return balanceOf(account) - lockedBalanceOf(account);
    }

    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _pause();
    }

    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _unpause();
    }

    /// @notice Compliance recovery (ERC-3643 agent) — bypasses whitelist/frozen/pause checks.
    function forcedTransfer(address from, address to, uint256 amount) external onlyCompliance {
        _forcing = true;
        _update(from, to, amount);
        _forcing = false;
        emit ForcedTransfer(from, to, amount);
    }

    function _syncForeign(address account) internal {
        if (account == address(0)) return;
        bool foreign = identityRegistry.isForeign(account);
        if (foreign == _countedForeign[account]) return;
        uint256 bal = balanceOf(account);
        if (foreign) foreignHeld += bal;
        else foreignHeld -= bal;
        _countedForeign[account] = foreign;
        emit ForeignStatusSynced(account, foreign);
    }

    function _isPrimary(address from) internal view returns (bool) {
        return from == address(0) || hasRole(ISSUER_ROLE, from);
    }

    /// @dev Compliance gate: verified + not frozen + not paused + rules (skipped during forcedTransfer).
    function _update(address from, address to, uint256 amount) internal override {
        bool forcing = _forcing;
        if (!forcing) {
            _requireNotPaused();
            if (from != address(0)) {
                if (_frozen[from]) revert AccountFrozen(from);
                if (!identityRegistry.isVerified(from)) revert NotVerified(from);
                uint256 locked = lockedBalanceOf(from);
                uint256 bal = balanceOf(from);
                if (locked > 0 && bal >= amount && bal - amount < locked) {
                    revert TokensLocked(from, _lockedUntil[from]);
                }
            }
            if (to != address(0)) {
                if (_frozen[to]) revert AccountFrozen(to);
                if (!identityRegistry.isVerified(to)) revert NotVerified(to);
            }
        }

        _syncForeign(from);
        _syncForeign(to);
        bool moving = amount > 0 && from != to;
        bool newHolder = moving && to != address(0) && balanceOf(to) == 0;

        super._update(from, to, amount);

        if (moving && from != address(0) && balanceOf(from) == 0) holderCount -= 1;
        if (newHolder) holderCount += 1;

        bool fromForeign = from != address(0) && _countedForeign[from];
        bool toForeign = to != address(0) && _countedForeign[to];
        if (fromForeign) foreignHeld -= amount;
        if (toForeign) foreignHeld += amount;

        if (from != address(0) && _lockedAmount[from] > balanceOf(from)) {
            _lockedAmount[from] = balanceOf(from);
        }

        if (!forcing) {
            if (newHolder && maxHolders != 0 && holderCount > maxHolders) revert MaxHoldersReached(maxHolders);
            if (toForeign && !fromForeign) {
                uint256 cap = foreignCap();
                if (foreignHeld > cap) revert ForeignCapExceeded(foreignHeld, cap);
            }
            if (lockupPeriod > 0 && moving && to != address(0) && _isPrimary(from) && !hasRole(ISSUER_ROLE, to)) {
                uint64 until = uint64(block.timestamp) + lockupPeriod;
                if (block.timestamp >= _lockedUntil[to]) _lockedAmount[to] = amount;
                else _lockedAmount[to] += amount;
                _lockedUntil[to] = until;
                emit TokensLockedUntil(to, _lockedAmount[to], until);
            }
        }
    }
}
