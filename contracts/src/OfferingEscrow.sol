// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {AssetToken} from "./AssetToken.sol";
import {ClaimIdentityRegistry} from "./onchainid/ClaimIdentityRegistry.sol";

/// @title OfferingEscrow — primary offering with escrow, soft/hard cap and refunds (spec F4)
/// @notice Replaces PrimarySale for offering assets (AssetFactory.createOfferingAsset). Investors
/// deposit mUSDC here; nothing is minted and no money reaches the issuer until the offering closes.
/// - Sale window [opensAt, closesAt), announced at least `noticePeriod` ahead (NQ05: 15 days).
/// - Whole tokens only, so escrowed money is always exactly tokens x price.
/// - Per-identity limit by investor tier (TIER claim on ONCHAINID); tier without a limit may not buy.
/// - NQ05 foreign-only toggle per offering: buyers need a foreign RESIDENCY claim.
/// - Foreign cap and maxHolders are checked at subscription time so settlement cannot hit them.
/// - Investors may cancel until 48 hours before close, and at any time while compliance pauses.
/// - Close: sold >= softCap -> Succeeded: the owner's retained tokens are minted with a lock-up, then
///   settle() mints each investor's tokens (domestic first, then foreign, so the foreign share only
///   grows towards its final value) and pays proceeds minus the issuance fee to the SPV. An investor
///   who can no longer receive tokens (frozen, KYC lapsed) is Held: the money stays here until
///   compliance refunds or releases it. sold < softCap -> Failed: every investor claims a full refund.
contract OfferingEscrow is SeparatedAccessControl, ReentrancyGuard {
    using SafeERC20 for IERC20;

    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    uint256 public constant UNIT = 1e18;
    uint256 public constant DEFAULT_PRICE = 50e6; // 50 mUSDC per token (decision 08/12/2026)
    uint64 public constant CANCEL_WINDOW = 48 hours;
    uint16 public constant BPS = 10_000;
    uint16 public constant MAX_FEE_BPS = 1000;

    IERC20 public immutable paymentToken;
    ClaimIdentityRegistry public immutable identityRegistry;
    address public feeRecipient;
    uint64 public noticePeriod = 15 days;

    struct Terms {
        address asset;
        uint256 price; // raw mUSDC per whole token; 0 = DEFAULT_PRICE
        uint256 softCap; // token units (1e18 = 1 token)
        uint256 hardCap;
        uint256 minPurchase;
        uint256 tier1Max; // per identity; 0 = tier may not buy
        uint256 tier2Max;
        uint64 opensAt;
        uint64 closesAt;
        bool foreignOnly; // NQ05 mode
        address proceedsReceiver; // the SPV
        uint16 feeBps; // issuance fee taken from proceeds
        address retainedReceiver;
        uint256 retainedAmount;
        uint64 retainedLockup;
    }

    enum Status {
        None,
        Active,
        Paused,
        Succeeded,
        Failed,
        Cancelled
    }

    enum PositionState {
        None,
        Escrowed,
        Allocated,
        Held,
        Refunded
    }

    struct Position {
        uint256 amount;
        uint256 paid;
        address identity;
        PositionState state;
        bool listed;
    }

    struct Offering {
        Terms terms;
        address creator;
        Status status;
        uint256 sold;
        uint256 foreignSold;
        uint32 investors;
        uint256 cursor;
        bool settled;
    }

    uint256 public offeringCount;
    mapping(uint256 => Offering) private _offerings;
    mapping(uint256 => mapping(address => Position)) private _positions;
    mapping(uint256 => mapping(address => uint256)) public identitySubscribed;
    mapping(uint256 => address[]) private _domestic;
    mapping(uint256 => address[]) private _foreign;
    /// @notice Offering currently attached to an asset (0 = none or the last one failed / was cancelled).
    mapping(address => uint256) public activeOffering;

    event OfferingCreated(uint256 indexed id, address indexed asset, address indexed creator, Terms terms);
    event Subscribed(uint256 indexed id, address indexed investor, uint256 amount, uint256 cost);
    event SubscriptionCancelled(uint256 indexed id, address indexed investor, uint256 amount, uint256 refund);
    event OfferingPaused(uint256 indexed id, address indexed by);
    event OfferingResumed(uint256 indexed id, address indexed by);
    event OfferingCancelled(uint256 indexed id, address indexed by);
    event OfferingFinalized(uint256 indexed id, Status status, uint256 sold);
    event Allocated(uint256 indexed id, address indexed investor, uint256 amount);
    event PositionHeld(uint256 indexed id, address indexed investor, uint256 amount);
    event Refunded(uint256 indexed id, address indexed investor, uint256 amount);
    event ProceedsReleased(uint256 indexed id, address indexed to, uint256 net, uint256 fee);
    event NoticePeriodUpdated(uint64 seconds_);
    event FeeRecipientUpdated(address recipient);

    error NotAssetIssuer();
    error NotOfferingAsset();
    error RegistryMismatch();
    error OfferingAlreadyActive();
    error NotWholeTokens();
    error BadCaps();
    error ExceedsMaxSupply();
    error NoTierAllowed();
    error FeeTooHigh();
    error NoticeTooShort();
    error BadWindow();
    error ForeignOnlyNeedsFullForeignCap();
    error ZeroAddress();
    error NotActive();
    error NotOpen();
    error NotVerified(address investor);
    error BuyerFrozen(address investor);
    error NotForeignResident(address investor);
    error TierNotAllowed();
    error TierLimitExceeded();
    error BelowMinimum();
    error SoldOut();
    error TooManyInvestors();
    error ForeignCapExceeded();
    error CancelWindowClosed();
    error NothingToRefund();
    error NotRefundable();
    error NotEnded();
    error NotSucceeded();
    error AlreadySettled();
    error NotCompliance(address account);
    error NotHeld();
    error RetainedMintFailed();

    constructor(
        address admin,
        address issuer,
        address paymentToken_,
        address identityRegistry_,
        address feeRecipient_
    ) {
        if (
            admin == address(0) || issuer == address(0) || paymentToken_ == address(0)
                || identityRegistry_ == address(0) || feeRecipient_ == address(0)
        ) revert ZeroAddress();
        paymentToken = IERC20(paymentToken_);
        identityRegistry = ClaimIdentityRegistry(identityRegistry_);
        feeRecipient = feeRecipient_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = ISSUER_ROLE;
    }

    modifier onlyCompliance() {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        _;
    }

    // ------------------------------------------------------------ admin

    /// @notice Lab chains may shorten the 15-day notice; production keeps NQ05's 15 days.
    function setNoticePeriod(uint64 seconds_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        noticePeriod = seconds_;
        emit NoticePeriodUpdated(seconds_);
    }

    function setFeeRecipient(address recipient) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (recipient == address(0)) revert ZeroAddress();
        feeRecipient = recipient;
        emit FeeRecipientUpdated(recipient);
    }

    // ------------------------------------------------------------ views

    function terms(uint256 id) external view returns (Terms memory) {
        return _offerings[id].terms;
    }

    function status(uint256 id) external view returns (Status) {
        return _offerings[id].status;
    }

    function sold(uint256 id) external view returns (uint256) {
        return _offerings[id].sold;
    }

    function foreignSold(uint256 id) external view returns (uint256) {
        return _offerings[id].foreignSold;
    }

    function investorCount(uint256 id) external view returns (uint32) {
        return _offerings[id].investors;
    }

    function creatorOf(uint256 id) external view returns (address) {
        return _offerings[id].creator;
    }

    function isSettled(uint256 id) external view returns (bool) {
        return _offerings[id].settled;
    }

    function positionOf(uint256 id, address investor)
        external
        view
        returns (uint256 amount, uint256 paid, PositionState state)
    {
        Position storage p = _positions[id][investor];
        return (p.amount, p.paid, p.state);
    }

    /// @notice Amount still in escrow for this offering (escrowed + held positions).
    function escrowedOf(uint256 id) public view returns (uint256 total) {
        total = _sumEscrowed(id, _domestic[id]) + _sumEscrowed(id, _foreign[id]);
    }

    function _sumEscrowed(uint256 id, address[] storage list) internal view returns (uint256 total) {
        for (uint256 i = 0; i < list.length; i++) {
            Position storage p = _positions[id][list[i]];
            if (p.state == PositionState.Escrowed || p.state == PositionState.Held) total += p.paid;
        }
    }

    // ------------------------------------------------------------ create

    function createOffering(Terms calldata t) external nonReentrant returns (uint256 id) {
        AssetToken token = AssetToken(t.asset);
        if (!hasRole(ISSUER_ROLE, msg.sender) || !token.hasRole(token.ISSUER_ROLE(), msg.sender)) {
            revert NotAssetIssuer();
        }
        if (!token.isOfferingAsset() || !token.hasRole(token.MINTER_ROLE(), address(this))) revert NotOfferingAsset();
        if (address(token.identityRegistry()) != address(identityRegistry)) revert RegistryMismatch();
        if (activeOffering[t.asset] != 0 || token.totalSupply() != 0) revert OfferingAlreadyActive();
        _validate(t, token);

        id = ++offeringCount;
        Offering storage o = _offerings[id];
        o.terms = t;
        if (t.price == 0) o.terms.price = DEFAULT_PRICE;
        o.creator = msg.sender;
        o.status = Status.Active;
        activeOffering[t.asset] = id;
        emit OfferingCreated(id, t.asset, msg.sender, o.terms);
        if (t.foreignOnly && !token.foreignOnly()) token.setForeignOnly(true);
    }

    function _validate(Terms calldata t, AssetToken token) internal view {
        if (
            t.softCap % UNIT != 0 || t.hardCap % UNIT != 0 || t.minPurchase % UNIT != 0 || t.tier1Max % UNIT != 0
                || t.tier2Max % UNIT != 0 || t.retainedAmount % UNIT != 0
        ) revert NotWholeTokens();
        if (t.softCap == 0 || t.softCap > t.hardCap) revert BadCaps();
        if (t.hardCap + t.retainedAmount > token.maxSupply()) revert ExceedsMaxSupply();
        if (t.tier1Max == 0 && t.tier2Max == 0) revert NoTierAllowed();
        if (t.feeBps > MAX_FEE_BPS) revert FeeTooHigh();
        if (t.opensAt < block.timestamp + noticePeriod) revert NoticeTooShort();
        if (t.closesAt <= t.opensAt + CANCEL_WINDOW) revert BadWindow();
        if (t.foreignOnly && token.foreignCapBps() != BPS) revert ForeignOnlyNeedsFullForeignCap();
        if (t.proceedsReceiver == address(0)) revert ZeroAddress();
        if (t.retainedAmount > 0 && t.retainedReceiver == address(0)) revert ZeroAddress();
    }

    // ------------------------------------------------------------ subscribe / cancel

    /// @return accepted tokens actually taken (less than `amount` when it would pass the hard cap).
    function subscribe(uint256 id, uint256 amount) external nonReentrant returns (uint256 accepted) {
        Offering storage o = _offerings[id];
        if (o.status != Status.Active) revert NotActive();
        Terms storage t = o.terms;
        if (block.timestamp < t.opensAt || block.timestamp >= t.closesAt) revert NotOpen();
        if (amount == 0 || amount % UNIT != 0) revert NotWholeTokens();

        bool foreign = _checkInvestor(t, msg.sender);
        accepted = _accept(o, amount);
        Position storage p = _positions[id][msg.sender];
        _checkLimits(id, o, p, msg.sender, accepted, foreign);

        // `accepted` is a whole number of tokens (checked above), so the division is exact.
        // slither-disable-next-line divide-before-multiply
        uint256 cost = (accepted / UNIT) * t.price;
        if (p.amount == 0) o.investors += 1;
        if (!p.listed) {
            p.listed = true;
            p.identity = identityRegistry.identity(msg.sender);
            if (foreign) _foreign[id].push(msg.sender);
            else _domestic[id].push(msg.sender);
        }
        p.amount += accepted;
        p.paid += cost;
        p.state = PositionState.Escrowed;
        identitySubscribed[id][p.identity] += accepted;
        o.sold += accepted;
        if (foreign) o.foreignSold += accepted;

        paymentToken.safeTransferFrom(msg.sender, address(this), cost);
        emit Subscribed(id, msg.sender, accepted, cost);
    }

    function _checkInvestor(Terms storage t, address who) internal view returns (bool foreign) {
        if (!identityRegistry.isVerified(who)) revert NotVerified(who);
        if (AssetToken(t.asset).isFrozen(who)) revert BuyerFrozen(who);
        foreign = identityRegistry.isForeign(who);
        if (t.foreignOnly && !foreign) revert NotForeignResident(who);
    }

    function _accept(Offering storage o, uint256 amount) internal view returns (uint256 accepted) {
        uint256 remaining = o.terms.hardCap - o.sold;
        if (remaining == 0) revert SoldOut();
        accepted = amount < remaining ? amount : remaining;
        if (accepted < o.terms.minPurchase && accepted != remaining) revert BelowMinimum();
    }

    function _checkLimits(
        uint256 id,
        Offering storage o,
        Position storage p,
        address who,
        uint256 accepted,
        bool foreign
    ) internal view {
        Terms storage t = o.terms;
        uint8 tier = identityRegistry.investorTier(who);
        uint256 limit = tier == 1 ? t.tier1Max : tier >= 2 ? t.tier2Max : 0;
        if (limit == 0) revert TierNotAllowed();
        address ident = p.listed ? p.identity : identityRegistry.identity(who);
        if (identitySubscribed[id][ident] + accepted > limit) revert TierLimitExceeded();

        AssetToken token = AssetToken(t.asset);
        uint32 maxHolders = token.maxHolders();
        if (p.amount == 0 && maxHolders != 0) {
            uint256 holders = uint256(o.investors) + 1 + (t.retainedAmount > 0 ? 1 : 0);
            if (holders > maxHolders) revert TooManyInvestors();
        }
        uint16 capBps = token.foreignCapBps();
        if (foreign && capBps != BPS) {
            // Supply after a successful close is at least retained + softCap.
            uint256 cap = ((t.retainedAmount + t.softCap) * capBps) / BPS;
            if (o.foreignSold + accepted > cap) revert ForeignCapExceeded();
        }
    }

    /// @notice Withdraw the whole subscription: until 48 h before close, or any time while paused.
    function cancelSubscription(uint256 id) external nonReentrant {
        Offering storage o = _offerings[id];
        if (o.status == Status.Active) {
            if (block.timestamp >= o.terms.closesAt - CANCEL_WINDOW) revert CancelWindowClosed();
        } else if (o.status != Status.Paused) {
            revert NotActive();
        }
        Position storage p = _positions[id][msg.sender];
        if (p.state != PositionState.Escrowed || p.amount == 0) revert NothingToRefund();
        uint256 amount = p.amount;
        uint256 refund = p.paid;
        o.sold -= amount;
        if (_isForeignListed(id, msg.sender)) o.foreignSold -= amount;
        identitySubscribed[id][p.identity] -= amount;
        o.investors -= 1;
        p.amount = 0;
        p.paid = 0;
        p.state = PositionState.None;
        paymentToken.safeTransfer(msg.sender, refund);
        emit SubscriptionCancelled(id, msg.sender, amount, refund);
    }

    function _isForeignListed(uint256 id, address who) internal view returns (bool) {
        address[] storage list = _foreign[id];
        for (uint256 i = 0; i < list.length; i++) {
            if (list[i] == who) return true;
        }
        return false;
    }

    // ------------------------------------------------------------ compliance / issuer controls

    function pause(uint256 id) external onlyCompliance {
        Offering storage o = _offerings[id];
        if (o.status != Status.Active) revert NotActive();
        o.status = Status.Paused;
        emit OfferingPaused(id, msg.sender);
    }

    function resume(uint256 id) external onlyCompliance {
        Offering storage o = _offerings[id];
        if (o.status != Status.Paused) revert NotActive();
        o.status = Status.Active;
        emit OfferingResumed(id, msg.sender);
    }

    /// @notice Issuer (or platform admin) withdraws the offering: same as failure, 100 % refund.
    function cancelOffering(uint256 id) external {
        Offering storage o = _offerings[id];
        AssetToken token = AssetToken(o.terms.asset);
        bool allowed = msg.sender == o.creator || hasRole(DEFAULT_ADMIN_ROLE, msg.sender)
            || (address(token) != address(0) && token.hasRole(token.ISSUER_ROLE(), msg.sender));
        if (!allowed) revert NotAssetIssuer();
        if (o.status != Status.Active && o.status != Status.Paused) revert NotActive();
        o.status = Status.Cancelled;
        activeOffering[o.terms.asset] = 0;
        emit OfferingCancelled(id, msg.sender);
    }

    // ------------------------------------------------------------ close

    /// @notice Anyone may close once the window ended or the hard cap is reached.
    function finalize(uint256 id) external nonReentrant {
        Offering storage o = _offerings[id];
        if (o.status != Status.Active) revert NotActive();
        Terms storage t = o.terms;
        if (block.timestamp < t.closesAt && o.sold < t.hardCap) revert NotEnded();
        if (o.sold >= t.softCap) {
            o.status = Status.Succeeded;
            if (t.retainedAmount > 0) {
                uint64 until = uint64(block.timestamp) + t.retainedLockup;
                try AssetToken(t.asset).mintWithLock(t.retainedReceiver, t.retainedAmount, until) {}
                catch {
                    revert RetainedMintFailed();
                }
            }
        } else {
            o.status = Status.Failed;
            activeOffering[t.asset] = 0;
        }
        emit OfferingFinalized(id, o.status, o.sold);
    }

    /// @notice Mint tokens to up to `maxCount` investors (domestic list first) and release their money.
    /// @return processed entries visited in this call.
    function settle(uint256 id, uint256 maxCount) external nonReentrant returns (uint256 processed) {
        Offering storage o = _offerings[id];
        if (o.status != Status.Succeeded) revert NotSucceeded();
        if (o.settled) revert AlreadySettled();
        address[] storage dom = _domestic[id];
        address[] storage fgn = _foreign[id];
        uint256 total = dom.length + fgn.length;
        uint256 released;
        while (processed < maxCount && o.cursor < total) {
            uint256 c = o.cursor;
            address inv = c < dom.length ? dom[c] : fgn[c - dom.length];
            o.cursor = c + 1;
            processed++;
            // nonReentrant; the cursor moves before the call; the callee is the offering's own AssetToken.
            // slither-disable-next-line reentrancy-no-eth
            released += _allocate(id, o, inv);
        }
        if (o.cursor == total) o.settled = true;
        _release(id, o, released);
    }

    function _allocate(uint256 id, Offering storage o, address inv) internal returns (uint256 released) {
        Position storage p = _positions[id][inv];
        if (p.state != PositionState.Escrowed || p.amount == 0) return 0;
        // Callee is the factory-made AssetToken; every caller of _allocate is nonReentrant.
        // slither-disable-next-line reentrancy-no-eth
        try AssetToken(o.terms.asset).mint(inv, p.amount) {
            p.state = PositionState.Allocated;
            emit Allocated(id, inv, p.amount);
            return p.paid;
        } catch {
            p.state = PositionState.Held;
            emit PositionHeld(id, inv, p.amount);
            return 0;
        }
    }

    /// @notice Compliance decides a held position: refund it, or mint now (reverts if still blocked).
    function resolveHeld(uint256 id, address investor, bool refund) external nonReentrant onlyCompliance {
        Offering storage o = _offerings[id];
        Position storage p = _positions[id][investor];
        if (p.state != PositionState.Held) revert NotHeld();
        if (refund) {
            p.state = PositionState.Refunded;
            paymentToken.safeTransfer(investor, p.paid);
            emit Refunded(id, investor, p.paid);
        } else {
            p.state = PositionState.Allocated;
            AssetToken(o.terms.asset).mint(investor, p.amount);
            emit Allocated(id, investor, p.amount);
            _release(id, o, p.paid);
        }
    }

    function claimRefund(uint256 id) external nonReentrant {
        Offering storage o = _offerings[id];
        if (o.status != Status.Failed && o.status != Status.Cancelled) revert NotRefundable();
        Position storage p = _positions[id][msg.sender];
        if (p.state != PositionState.Escrowed || p.paid == 0) revert NothingToRefund();
        p.state = PositionState.Refunded;
        paymentToken.safeTransfer(msg.sender, p.paid);
        emit Refunded(id, msg.sender, p.paid);
    }

    function _release(uint256 id, Offering storage o, uint256 gross) internal {
        if (gross == 0) return;
        uint256 fee = (gross * o.terms.feeBps) / BPS;
        uint256 net = gross - fee;
        paymentToken.safeTransfer(o.terms.proceedsReceiver, net);
        if (fee > 0) paymentToken.safeTransfer(feeRecipient, fee);
        emit ProceedsReleased(id, o.terms.proceedsReceiver, net, fee);
    }
}
