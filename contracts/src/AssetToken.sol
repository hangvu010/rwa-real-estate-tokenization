// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IIdentityRegistry} from "./IIdentityRegistry.sol";
import {IERC5805} from "@openzeppelin/contracts/interfaces/IERC5805.sol";
import {Checkpoints} from "@openzeppelin/contracts/utils/structs/Checkpoints.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";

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
/// - foreignOnly: NQ05 mode (default false, toggled only by compliance). When enabled,
///   transfers, mints, and forcedTransfer require the receiver to be a foreign resident
///   (IdentityRegistry.isForeign), except burns (to == address(0)) and deposits from a
///   foreign holder into a compliance-approved `trustedEscrow` (e.g. Marketplace) while
///   keeping the escrow's own IdentityRegistry nationality unchanged.
/// Compliance forcedTransfer bypasses all other rules (recovery must always work)
/// while still respecting foreignOnly and keeping holder/foreign accounting exact.
///
/// Holder governance (docs/quan-tri-timelock-multisig.md): the token is its own vote source
/// (IERC5805, block-number clock). Voting power = balance, checkpointed on every transfer, so
/// AssetGovernor reads votes at the proposal snapshot block (no flash-loan, no "vote, transfer,
/// vote again"). Every holder is self-delegated automatically (no extra delegate tx, and no
/// delegation to a wallet that never passed KYC). Wallets holding ISSUER_ROLE (issuer inventory,
/// unsold tokens) have no voting power and are left out of the votable supply used for quorum,
/// the same rule as the issuer exclusion in Merkle dividends.
///
/// Emergency stop: PAUSER_ROLE (the admin multisig after handover) may pause at once; only
/// DEFAULT_ADMIN_ROLE (the admin timelock after handover) may unpause, so resuming is deliberate.
contract AssetToken is ERC20, SeparatedAccessControl, Pausable, IERC5805 {
    using Checkpoints for Checkpoints.Trace208;

    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");
    /// @notice Offering assets only: held by the OfferingEscrow, the one contract allowed to mint.
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");
    /// @notice Held only by RedemptionVault: the sole contract allowed to burn (buyback / liquidation).
    bytes32 public constant BURNER_ROLE = keccak256("BURNER_ROLE");

    IIdentityRegistry public immutable identityRegistry;
    string public metadataURI;
    /// @notice sha256 of the exact metadata bytes addressed by `metadataURI`.
    bytes32 public metadataHash;
    mapping(address => bool) private _frozen;
    bool private _forcing;
    /// @dev Set only inside burnFromVault so settlement burns skip pause (trading may be halted
    /// during liquidation) while still going through `_update` for holder/foreign/vote accounting.
    bool private _burning;

    uint16 public constant BPS = 10_000;
    uint64 public constant MAX_LOCKUP = 3650 days;

    uint16 public foreignCapBps = 3000;
    uint32 public maxHolders = 50;
    uint64 public lockupPeriod;
    /// @notice NQ05 mode: when enabled, only foreign residents (identityRegistry.isForeign) may receive tokens.
    bool public foreignOnly;
    /// @notice Secondary-market escrow contracts approved by compliance to hold listed foreign tokens under NQ05.
    mapping(address => bool) public trustedEscrow;

    /// @notice Appraised value of the whole property in raw mUSDC (6 decimals). 0 = not valued yet.
    uint256 public valuation;
    uint64 public valuationUpdatedAt;

    /// @notice Mint rules (spec F3). 0 = legacy asset: the issuer mints freely (old flow, removed when
    /// sales v2 lands). Set once, by the factory that deployed the token, before anything is minted;
    /// from then on only MINTER_ROLE (the OfferingEscrow) mints and totalSupply never exceeds it.
    uint256 public maxSupply;
    /// @dev The AssetFactory that created this token; the only caller of initSupplyRules.
    address public immutable deployer;

    uint256 public holderCount;
    uint256 public foreignHeld;
    /// @dev Nationality last used to count this holder's balance in `foreignHeld`.
    mapping(address => bool) private _countedForeign;
    mapping(address => uint256) private _lockedAmount;
    mapping(address => uint64) private _lockedUntil;

    /// @dev Voting power per holder and votable supply, one checkpoint per block that changed them.
    mapping(address => Checkpoints.Trace208) private _voteCheckpoints;
    Checkpoints.Trace208 private _votableSupplyCheckpoints;

    event Frozen(address indexed account, bool status);
    event MetadataURIUpdated(string uri);
    event MetadataUpdated(string uri, bytes32 contentHash);
    event ForcedTransfer(address indexed from, address indexed to, uint256 amount);
    event ComplianceRulesUpdated(uint16 foreignCapBps, uint32 maxHolders, uint64 lockupPeriod);
    event ForeignOnlyUpdated(bool foreignOnly, address indexed actor);
    event TrustedEscrowUpdated(address indexed escrow, bool allowed, address indexed actor);
    event SupplyRulesSet(uint256 maxSupply, address minter);
    event TokensLockedUntil(address indexed holder, uint256 lockedAmount, uint64 until);
    event ForeignStatusSynced(address indexed holder, bool foreign);
    event ValuationUpdated(uint256 oldValuation, uint256 newValuation, address indexed issuer);

    error NotVerified(address account);
    error AccountFrozen(address account);
    error NotCompliance(address account);
    error NotForeignResident(address account);
    error ForeignCapExceeded(uint256 foreignAfter, uint256 cap);
    error MaxHoldersReached(uint256 maxHolders);
    error TokensLocked(address holder, uint256 lockedUntil);
    error InvalidRule();
    error InvalidValuation();
    error SelfDelegationOnly();
    error MaxSupplyExceeded(uint256 supplyAfter, uint256 maxSupply);
    error NotDeployer();
    error SupplyRulesAlreadySet();
    error NotOfferingAsset();
    error ERC5805FutureLookup(uint256 timepoint, uint48 clock);

    constructor(
        string memory name_,
        string memory symbol_,
        address admin,
        address issuer,
        address identityRegistry_,
        string memory metadataURI_,
        bytes32 metadataHash_,
        address pauser
    ) ERC20(name_, symbol_) {
        require(admin != address(0) && issuer != address(0), "role=0");
        require(identityRegistry_ != address(0), "registry=0");

        identityRegistry = IIdentityRegistry(identityRegistry_);
        deployer = msg.sender;
        metadataURI = metadataURI_;
        metadataHash = metadataHash_;

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
        // Optional: the factory passes the admin multisig as emergency role holder: it can pause at
        // once and pull a leaked operational key (emergencyRevoke); granting still needs the timelock.
        if (pauser != address(0)) {
            _grantRole(PAUSER_ROLE, pauser);
            _grantRole(GUARDIAN_ROLE, pauser);
        }
    }

    modifier onlyCompliance() {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        _;
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](3);
        roles[0] = ISSUER_ROLE;
        roles[1] = MINTER_ROLE;
        roles[2] = BURNER_ROLE;
    }

    /// @notice Burn `amount` from `from`. Only `BURNER_ROLE` (RedemptionVault). No public/manual burn.
    /// @dev Design (F3 step 5 / F8): burns always target address(0), which already skips receiver
    /// compliance in `_update`. Pause is bypassed so redeem/claim still works after an emergency
    /// trading halt. When `from != msg.sender`, spends ERC-20 allowance (so redeem burns straight
    /// from the holder without a pause-sensitive transferInto vault). KYC/freeze/lockup on `from`
    /// are skipped because the vault already gated entry (tender) or the holder explicitly approved
    /// the burn (redeem). Holder, foreignHeld and vote checkpoints still update via `_update`.
    function burnFromVault(address from, uint256 amount) external onlyRole(BURNER_ROLE) {
        if (from != msg.sender) {
            _spendAllowance(from, msg.sender, amount);
        }
        _burning = true;
        _burn(from, amount);
        _burning = false;
    }

    /// @notice Move tokens from the vault (msg.sender) to `to` while skipping pause — used to return
    /// unaccepted buyback tenders during a trading halt. Only `BURNER_ROLE`.
    /// Uses `_transfer` so `to == address(0)` reverts (burns must go through `burnFromVault`).
    function settlementTransfer(address to, uint256 amount) external onlyRole(BURNER_ROLE) {
        _burning = true;
        _transfer(msg.sender, to, amount);
        _burning = false;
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

    /// @notice Turn this token into an offering asset: fixed maxSupply, minting only by `minter`.
    function initSupplyRules(uint256 maxSupply_, address minter) external {
        if (msg.sender != deployer) revert NotDeployer();
        if (maxSupply != 0) revert SupplyRulesAlreadySet();
        require(maxSupply_ > 0 && minter != address(0) && totalSupply() == 0, "bad supply rules");
        maxSupply = maxSupply_;
        _grantRole(MINTER_ROLE, minter);
        emit SupplyRulesSet(maxSupply_, minter);
    }

    function isOfferingAsset() public view returns (bool) {
        return maxSupply != 0;
    }

    /// @notice Legacy assets: ISSUER_ROLE mints. Offering assets: only MINTER_ROLE, up to maxSupply.
    function mint(address to, uint256 amount) external {
        if (isOfferingAsset()) {
            _mintCapped(to, amount);
        } else {
            _checkRole(ISSUER_ROLE);
            _mint(to, amount);
        }
    }

    /// @notice Offering escrow mints the owner's retained tokens locked until `until` (owner lock-up).
    function mintWithLock(address to, uint256 amount, uint64 until) external {
        if (!isOfferingAsset()) revert NotOfferingAsset();
        _mintCapped(to, amount);
        if (lockupPeriod == 0) {
            if (block.timestamp >= _lockedUntil[to]) _lockedAmount[to] = amount;
            else _lockedAmount[to] += amount;
        }
        if (until > _lockedUntil[to]) _lockedUntil[to] = until;
        emit TokensLockedUntil(to, _lockedAmount[to], _lockedUntil[to]);
    }

    function _mintCapped(address to, uint256 amount) internal {
        _checkRole(MINTER_ROLE);
        uint256 after_ = totalSupply() + amount;
        if (after_ > maxSupply) revert MaxSupplyExceeded(after_, maxSupply);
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
    function setComplianceRules(uint16 capBps, uint32 maxHolders_, uint64 lockupSeconds) external onlyCompliance {
        if (capBps > BPS || lockupSeconds > MAX_LOCKUP) revert InvalidRule();
        foreignCapBps = capBps;
        maxHolders = maxHolders_;
        lockupPeriod = lockupSeconds;
        emit ComplianceRulesUpdated(capBps, maxHolders_, lockupSeconds);
    }

    /// @notice Compliance toggles NQ05 foreign-only mode.
    function setForeignOnly(bool enabled) external onlyCompliance {
        if (foreignOnly == enabled) return;
        foreignOnly = enabled;
        emit ForeignOnlyUpdated(enabled, msg.sender);
    }

    /// @notice Compliance approves or revokes a secondary-market escrow (e.g. Marketplace) that may
    /// hold tokens listed by foreign holders while `foreignOnly` is active, without marking the escrow
    /// foreign in the shared IdentityRegistry.
    function setTrustedEscrow(address escrow, bool allowed) external onlyCompliance {
        if (escrow == address(0)) revert InvalidRule();
        if (allowed && escrow.code.length == 0) revert InvalidRule();
        if (trustedEscrow[escrow] == allowed) return;
        trustedEscrow[escrow] = allowed;
        emit TrustedEscrowUpdated(escrow, allowed, msg.sender);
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

    /// @notice Emergency stop: PAUSER_ROLE (fast path, no timelock) or the admin.
    /// Reverts like onlyRole(DEFAULT_ADMIN_ROLE) for anyone else.
    function pause() external {
        if (!hasRole(PAUSER_ROLE, msg.sender)) _checkRole(DEFAULT_ADMIN_ROLE);
        _pause();
    }

    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _unpause();
    }

    /// @notice Compliance recovery (ERC-3643 agent) — bypasses whitelist/frozen/pause/cap/lockup checks,
    /// but still enforces NQ05 foreignOnly when enabled.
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

    /// @dev Compliance gate: verified + not frozen + not paused + rules (skipped during forcedTransfer,
    /// burnFromVault, and settlementTransfer via `_burning`) plus NQ05 foreignOnly check (enforced on
    /// transfers, mints, and forcedTransfer; burns and foreign-seller deposits into a compliance-approved
    /// `trustedEscrow` are exempt).
    function _update(address from, address to, uint256 amount) internal override {
        bool forcing = _forcing;
        bool burning = _burning;
        if (!forcing && !burning) {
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
        if (foreignOnly && to != address(0) && !identityRegistry.isForeign(to)) {
            if (!(from != address(0) && trustedEscrow[to] && identityRegistry.isForeign(from))) {
                revert NotForeignResident(to);
            }
        }

        _syncForeign(from);
        _syncForeign(to);
        bool moving = amount > 0 && from != to;
        bool newHolder = moving && to != address(0) && balanceOf(to) == 0;

        super._update(from, to, amount);
        if (moving) _moveVotingPower(from, to, amount);

        if (moving && from != address(0) && balanceOf(from) == 0) holderCount -= 1;
        if (newHolder) holderCount += 1;

        bool fromForeign = from != address(0) && _countedForeign[from];
        bool toForeign = to != address(0) && _countedForeign[to];
        if (fromForeign) foreignHeld -= amount;
        if (toForeign) foreignHeld += amount;

        if (from != address(0) && _lockedAmount[from] > balanceOf(from)) {
            _lockedAmount[from] = balanceOf(from);
        }

        if (!forcing && !burning) {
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

    // ---------------------------------------------------------------- votes (IERC5805)

    /// @notice Issuer wallets (unsold inventory) do not vote and are not part of the votable supply.
    function hasVotingRights(address account) public view returns (bool) {
        return account != address(0) && !hasRole(ISSUER_ROLE, account);
    }

    function clock() public view returns (uint48) {
        return SafeCast.toUint48(block.number);
    }

    // solhint-disable-next-line func-name-mixedcase
    function CLOCK_MODE() public pure returns (string memory) {
        return "mode=blocknumber&from=default";
    }

    function getVotes(address account) external view returns (uint256) {
        return _voteCheckpoints[account].latest();
    }

    function getPastVotes(address account, uint256 timepoint) external view returns (uint256) {
        return _voteCheckpoints[account].upperLookupRecent(_validateTimepoint(timepoint));
    }

    /// @notice Votable supply (totalSupply minus issuer-held tokens) at a past block; used for quorum.
    function getPastTotalSupply(uint256 timepoint) external view returns (uint256) {
        return _votableSupplyCheckpoints.upperLookupRecent(_validateTimepoint(timepoint));
    }

    function votableSupply() external view returns (uint256) {
        return _votableSupplyCheckpoints.latest();
    }

    /// @notice Every holder is its own delegate (identity-bound votes, ERC-3643 style).
    function delegates(address account) external view returns (address) {
        return hasVotingRights(account) ? account : address(0);
    }

    function delegate(address) external pure {
        revert SelfDelegationOnly();
    }

    function delegateBySig(address, uint256, uint256, uint8, bytes32, bytes32) external pure {
        revert SelfDelegationOnly();
    }

    function _validateTimepoint(uint256 timepoint) internal view returns (uint48) {
        uint48 current = clock();
        if (timepoint >= current) revert ERC5805FutureLookup(timepoint, current);
        return SafeCast.toUint48(timepoint);
    }

    function _moveVotingPower(address from, address to, uint256 amount) internal {
        bool fromVotes = hasVotingRights(from);
        bool toVotes = hasVotingRights(to);
        if (fromVotes) _writeVotes(from, false, amount);
        if (toVotes) _writeVotes(to, true, amount);
        if (toVotes && !fromVotes) _writeSupply(true, amount);
        else if (fromVotes && !toVotes) _writeSupply(false, amount);
    }

    function _writeVotes(address account, bool add, uint256 amount) internal {
        Checkpoints.Trace208 storage ckpt = _voteCheckpoints[account];
        uint256 oldVotes = ckpt.latest();
        uint256 newVotes = add ? oldVotes + amount : oldVotes - amount;
        ckpt.push(clock(), SafeCast.toUint208(newVotes));
        emit DelegateVotesChanged(account, oldVotes, newVotes);
    }

    function _writeSupply(bool add, uint256 amount) internal {
        uint256 old = _votableSupplyCheckpoints.latest();
        _votableSupplyCheckpoints.push(clock(), SafeCast.toUint208(add ? old + amount : old - amount));
    }

    /// @dev Granting ISSUER_ROLE removes that wallet's voting power; revoking gives it back.
    function _grantRole(bytes32 role, address account) internal override returns (bool granted) {
        bool hadRights = hasVotingRights(account);
        granted = super._grantRole(role, account);
        if (granted && role == ISSUER_ROLE && hadRights) {
            uint256 bal = balanceOf(account);
            if (bal > 0) {
                _writeVotes(account, false, bal);
                _writeSupply(false, bal);
            }
        }
    }

    function _revokeRole(bytes32 role, address account) internal override returns (bool revoked) {
        revoked = super._revokeRole(role, account);
        if (revoked && role == ISSUER_ROLE && hasVotingRights(account)) {
            uint256 bal = balanceOf(account);
            if (bal > 0) {
                _writeVotes(account, true, bal);
                _writeSupply(true, bal);
            }
        }
    }
}
