// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {AssetToken} from "./AssetToken.sol";
import {PropertyRecord} from "./PropertyRecord.sol";

/// @title RedemptionVault — buyback and liquidation exits for RWA holders (spec F8, F3 step 5)
/// @notice One shared vault for every AssetToken. Issuer opens a buyback window (price, cap, dates),
/// funds mUSDC up front, investors tender tokens, and after the window a pro-rata accept ratio is
/// fixed; claim pays mUSDC, burns accepted tokens, and returns the rest. Liquidation opens only when
/// the asset's registered PropertyRecord is Sold: proceeds are funded in mUSDC at open (and optionally
/// topped up before the first redeem), holders redeem against the supply snapshot, and after the
/// deadline leftover mUSDC is swept to SPV.
///
/// Burn rule: only this contract holds `AssetToken.BURNER_ROLE` and calls `burnFromVault`. There is
/// no manual burn path for holders or the issuer.
contract RedemptionVault is ReentrancyGuard {
    using SafeERC20 for IERC20;

    uint256 public constant ASSET_UNIT = 1e18;
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    bytes32 public constant DEFAULT_ADMIN_ROLE = 0x00;
    uint64 public constant MIN_WINDOW = 1 hours;
    uint64 public constant MAX_WINDOW = 3650 days;
    uint64 public constant MIN_LIQUIDATION_PERIOD = 1 hours;
    uint64 public constant MAX_LIQUIDATION_PERIOD = 3650 days;

    IERC20 public immutable paymentToken;
    /// @notice May register the canonical PropertyRecord for an asset (also: asset DEFAULT_ADMIN).
    address public immutable admin;

    struct Buyback {
        address assetToken;
        address issuer;
        uint256 pricePerToken; // raw mUSDC per 1 whole asset token (1e18)
        uint256 maxAmount; // asset token units (whole tokens)
        uint256 funded; // mUSDC deposited (never decreases)
        uint256 paidOut; // mUSDC paid to claimers only
        uint256 surplusReclaimed; // mUSDC returned to issuer
        uint256 totalTendered;
        uint256 claimedTendered; // sum of tendered amounts already claimed
        uint256 acceptedRatioX18; // after finalize
        uint64 start;
        uint64 end;
        bool finalized;
    }

    struct Liquidation {
        address assetToken;
        address propertyRecord;
        address spv;
        uint256 totalSupplyAtOpen;
        uint256 proceeds; // mUSDC funded
        uint256 paidOut; // mUSDC paid to redeemers only
        uint256 sweptAmount; // mUSDC swept to SPV
        uint64 deadline;
        bool swept;
    }

    uint256 public nextBuybackId = 1;
    mapping(uint256 => Buyback) private _buybacks;
    mapping(uint256 => mapping(address => uint256)) public tendered;
    mapping(uint256 => mapping(address => bool)) public claimed;
    mapping(address => Liquidation) public liquidations;
    /// @notice Canonical PropertyRecord per asset (set once by vault admin or asset DEFAULT_ADMIN).
    mapping(address => address) public propertyRecordOf;
    /// @notice Buybacks created but not yet finalized for this asset.
    mapping(address => uint256) public activeBuybacks;
    /// @notice Asset tokens currently escrowed in this vault for buyback tenders (not yet claimed).
    mapping(address => uint256) public buybackTokensInVault;

    event BuybackCreated(
        uint256 indexed id,
        address indexed assetToken,
        address indexed issuer,
        uint256 pricePerToken,
        uint256 maxAmount,
        uint64 start,
        uint64 end
    );
    event BuybackFunded(uint256 indexed id, uint256 amount, uint256 totalFunded);
    event Tendered(uint256 indexed id, address indexed holder, uint256 amount);
    event BuybackFinalized(uint256 indexed id, uint256 totalTendered, uint256 acceptedRatioX18);
    event BuybackClaimed(
        uint256 indexed id, address indexed holder, uint256 accepted, uint256 paid, uint256 returnedTokens
    );
    event BuybackSurplusReclaimed(uint256 indexed id, address indexed issuer, uint256 amount);
    event PropertyRecordRegistered(address indexed assetToken, address indexed propertyRecord, address indexed registrar);
    event LiquidationOpened(
        address indexed assetToken,
        address indexed propertyRecord,
        address spv,
        uint256 totalSupplyAtOpen,
        uint256 proceeds,
        uint64 deadline
    );
    event LiquidationFunded(address indexed assetToken, uint256 amount, uint256 totalProceeds);
    event Redeemed(address indexed assetToken, address indexed holder, uint256 amount, uint256 paid);
    event LiquidationSwept(address indexed assetToken, address indexed spv, uint256 amount);
    event TokensBurned(address indexed assetToken, uint256 amount, uint256 indexed buybackId);

    error NotIssuer(address caller, address assetToken);
    error InvalidParams();
    error UnknownBuyback(uint256 id);
    error BuybackNotFunded(uint256 id);
    error OutsideTenderWindow(uint256 id);
    error BuybackFundingClosed(uint256 id);
    error BuybackWindowOpen(uint256 id);
    error AlreadyFinalized(uint256 id);
    error NotFinalized(uint256 id);
    error NothingTendered(uint256 id, address holder);
    error AlreadyClaimed(uint256 id, address holder);
    error NoSurplus(uint256 id);
    error PropertyNotSold(address propertyRecord);
    error RecordAssetMismatch(address propertyRecord, address assetToken);
    error UntrustedPropertyRecord(address assetToken, address propertyRecord);
    error RecordAlreadyRegistered(address assetToken);
    error NotRecordRegistrar(address caller, address assetToken);
    error LiquidationExists(address assetToken);
    error UnknownLiquidation(address assetToken);
    error LiquidationClosed(address assetToken);
    error LiquidationStillOpen(address assetToken);
    error AlreadySwept(address assetToken);
    error LiquidationFundingLocked(address assetToken);
    error BuybackStillOpen(address assetToken);
    error ZeroAmount();
    error ZeroPayout();

    constructor(address paymentToken_, address admin_) {
        if (paymentToken_ == address(0) || admin_ == address(0)) revert InvalidParams();
        paymentToken = IERC20(paymentToken_);
        admin = admin_;
    }

    /// @notice mUSDC cost for funding (ceil) — same convention as PrimarySale.
    function quote(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Ceil);
    }

    /// @notice mUSDC payout for an accepted amount (floor) so early claimers cannot skim dust.
    function quoteFloor(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Floor);
    }

    function requiredBuybackFunding(uint256 id) public view returns (uint256) {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        return quote(b.maxAmount, b.pricePerToken);
    }

    function isBuybackFunded(uint256 id) public view returns (bool) {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        return b.funded >= quote(b.maxAmount, b.pricePerToken);
    }

    /// @notice Accounting fields for a buyback (split from status to avoid stack-too-deep getters).
    function buybackFunds(uint256 id)
        external
        view
        returns (
            address assetToken,
            address issuer,
            uint256 pricePerToken,
            uint256 maxAmount,
            uint256 funded,
            uint256 paidOut,
            uint256 surplusReclaimed
        )
    {
        Buyback storage b = _buybacks[id];
        return (b.assetToken, b.issuer, b.pricePerToken, b.maxAmount, b.funded, b.paidOut, b.surplusReclaimed);
    }

    function buybackStatus(uint256 id)
        external
        view
        returns (
            uint256 totalTendered,
            uint256 claimedTendered,
            uint256 acceptedRatioX18,
            uint64 start,
            uint64 end,
            bool finalized
        )
    {
        Buyback storage b = _buybacks[id];
        return (b.totalTendered, b.claimedTendered, b.acceptedRatioX18, b.start, b.end, b.finalized);
    }

    /// @notice Bind the canonical PropertyRecord for an asset (once).
    /// Only the vault `admin` or the asset's DEFAULT_ADMIN_ROLE — never the unverified record.governance().
    function registerPropertyRecord(address assetToken, address propertyRecord) external {
        if (assetToken == address(0) || propertyRecord == address(0)) revert InvalidParams();
        if (propertyRecordOf[assetToken] != address(0)) revert RecordAlreadyRegistered(assetToken);

        PropertyRecord record = PropertyRecord(propertyRecord);
        if (record.asset() != assetToken) revert RecordAssetMismatch(propertyRecord, assetToken);

        bool allowed =
            msg.sender == admin || IAccessControl(assetToken).hasRole(DEFAULT_ADMIN_ROLE, msg.sender);
        if (!allowed) revert NotRecordRegistrar(msg.sender, assetToken);

        propertyRecordOf[assetToken] = propertyRecord;
        emit PropertyRecordRegistered(assetToken, propertyRecord, msg.sender);
    }

    // ---------------------------------------------------------------- buyback

    function createBuyback(address assetToken, uint256 pricePerToken, uint256 maxAmount, uint64 start, uint64 end)
        external
        returns (uint256 id)
    {
        if (assetToken == address(0)) revert InvalidParams();
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, assetToken);
        }
        if (liquidations[assetToken].propertyRecord != address(0)) revert LiquidationExists(assetToken);
        if (
            pricePerToken == 0 || maxAmount == 0 || maxAmount % ASSET_UNIT != 0 || start < block.timestamp
                || end <= start || end - start < MIN_WINDOW || end - start > MAX_WINDOW
        ) {
            revert InvalidParams();
        }

        id = nextBuybackId++;
        _buybacks[id] = Buyback({
            assetToken: assetToken,
            issuer: msg.sender,
            pricePerToken: pricePerToken,
            maxAmount: maxAmount,
            funded: 0,
            paidOut: 0,
            surplusReclaimed: 0,
            totalTendered: 0,
            claimedTendered: 0,
            acceptedRatioX18: 0,
            start: start,
            end: end,
            finalized: false
        });
        activeBuybacks[assetToken] += 1;
        emit BuybackCreated(id, assetToken, msg.sender, pricePerToken, maxAmount, start, end);
    }

    /// @notice Deposit mUSDC for a buyback. Tendering opens only once fully funded. Closed after `end`.
    function fundBuyback(uint256 id, uint256 amount) external nonReentrant {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (block.timestamp > b.end) revert BuybackFundingClosed(id);
        if (amount == 0) revert ZeroAmount();

        paymentToken.safeTransferFrom(msg.sender, address(this), amount);
        b.funded += amount;
        emit BuybackFunded(id, amount, b.funded);
    }

    function tender(uint256 id, uint256 amount) external nonReentrant {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (!isBuybackFunded(id)) revert BuybackNotFunded(id);
        if (block.timestamp < b.start || block.timestamp > b.end) revert OutsideTenderWindow(id);
        if (amount == 0 || amount % ASSET_UNIT != 0) revert InvalidParams();

        IERC20(b.assetToken).safeTransferFrom(msg.sender, address(this), amount);
        tendered[id][msg.sender] += amount;
        b.totalTendered += amount;
        buybackTokensInVault[b.assetToken] += amount;
        emit Tendered(id, msg.sender, amount);
    }

    function finalizeBuyback(uint256 id) external {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (block.timestamp <= b.end) revert BuybackWindowOpen(id);

        b.finalized = true;
        activeBuybacks[b.assetToken] -= 1;
        if (b.totalTendered == 0) {
            b.acceptedRatioX18 = 0;
        } else if (b.totalTendered <= b.maxAmount) {
            b.acceptedRatioX18 = ASSET_UNIT;
        } else {
            b.acceptedRatioX18 = Math.mulDiv(b.maxAmount, ASSET_UNIT, b.totalTendered);
        }
        emit BuybackFinalized(id, b.totalTendered, b.acceptedRatioX18);
    }

    function claimBuyback(uint256 id) external nonReentrant {
        _claimBuyback(id, msg.sender);
    }

    /// @notice Anyone may settle a holder's finalized tender (prevents DoS of openLiquidation).
    function claimBuybackFor(uint256 id, address holder) external nonReentrant {
        if (holder == address(0)) revert InvalidParams();
        _claimBuyback(id, holder);
    }

    function _claimBuyback(uint256 id, address holder) internal {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (!b.finalized) revert NotFinalized(id);
        if (claimed[id][holder]) revert AlreadyClaimed(id, holder);

        uint256 held = tendered[id][holder];
        if (held == 0) revert NothingTendered(id, holder);
        claimed[id][holder] = true;

        // Floor to whole tokens so returned dust stays tenderable/redeemable later.
        uint256 accepted = Math.mulDiv(held, b.acceptedRatioX18, ASSET_UNIT);
        // slither-disable-next-line divide-before-multiply (intentional floor to ASSET_UNIT)
        accepted = (accepted / ASSET_UNIT) * ASSET_UNIT;
        uint256 returnedTokens = held - accepted;
        uint256 paid = quoteFloor(accepted, b.pricePerToken);
        uint256 remaining = b.funded - b.paidOut - b.surplusReclaimed;
        if (paid > remaining) paid = remaining;

        b.paidOut += paid;
        b.claimedTendered += held;
        buybackTokensInVault[b.assetToken] -= held;

        AssetToken asset = AssetToken(b.assetToken);
        if (accepted > 0) {
            // slither-disable-next-line reentrancy-no-eth (AssetToken.burnFromVault; nonReentrant; paidOut booked)
            asset.burnFromVault(address(this), accepted);
            emit TokensBurned(b.assetToken, accepted, id);
        }
        if (returnedTokens > 0) {
            // Settlement path skips pause so returns work during a trading halt.
            // slither-disable-next-line reentrancy-no-eth (AssetToken.settlementTransfer; nonReentrant)
            asset.settlementTransfer(holder, returnedTokens);
        }
        if (paid > 0) {
            paymentToken.safeTransfer(holder, paid);
        }
        emit BuybackClaimed(id, holder, accepted, paid, returnedTokens);
    }

    /// @notice Return unused buyback mUSDC to the issuer. Callable multiple times as claims settle;
    /// after all tenders are claimed, rounding dust becomes fully reclaimable.
    function reclaimBuybackSurplus(uint256 id) external nonReentrant {
        Buyback storage b = _buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (!b.finalized) revert NotFinalized(id);

        uint256 unclaimed = b.totalTendered - b.claimedTendered;
        uint256 maxRemainingAccepted = 0;
        if (unclaimed > 0) {
            maxRemainingAccepted = Math.mulDiv(unclaimed, b.acceptedRatioX18, ASSET_UNIT);
            // slither-disable-next-line divide-before-multiply (intentional floor to ASSET_UNIT)
            maxRemainingAccepted = (maxRemainingAccepted / ASSET_UNIT) * ASSET_UNIT;
        }
        uint256 owed = quoteFloor(maxRemainingAccepted, b.pricePerToken);
        uint256 available = b.funded - b.paidOut - b.surplusReclaimed;
        if (available <= owed) revert NoSurplus(id);
        uint256 surplus = available - owed;

        b.surplusReclaimed += surplus;
        paymentToken.safeTransfer(b.issuer, surplus);
        emit BuybackSurplusReclaimed(id, b.issuer, surplus);
    }

    // ---------------------------------------------------------------- liquidation

    /// @notice Issuer opens redemption after the registered PropertyRecord is Sold. Pulls `proceeds`
    /// mUSDC immediately so redeem ratios are fixed from the first second (no multi-tranche front-run).
    /// Blocked while buyback tokens or unfinalized buybacks remain for this asset.
    function openLiquidation(
        address assetToken,
        address propertyRecord,
        address spvWallet,
        uint64 deadline,
        uint256 proceeds
    ) external nonReentrant returns (bool) {
        if (assetToken == address(0)) revert InvalidParams();
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, assetToken);
        }
        if (propertyRecord == address(0) || spvWallet == address(0) || proceeds == 0) revert InvalidParams();
        if (
            deadline < block.timestamp + MIN_LIQUIDATION_PERIOD
                || deadline > block.timestamp + MAX_LIQUIDATION_PERIOD
        ) {
            revert InvalidParams();
        }
        if (liquidations[assetToken].propertyRecord != address(0)) revert LiquidationExists(assetToken);
        if (activeBuybacks[assetToken] != 0 || buybackTokensInVault[assetToken] != 0) {
            revert BuybackStillOpen(assetToken);
        }

        address trusted = propertyRecordOf[assetToken];
        if (trusted == address(0) || trusted != propertyRecord) {
            revert UntrustedPropertyRecord(assetToken, propertyRecord);
        }

        PropertyRecord record = PropertyRecord(propertyRecord);
        if (record.asset() != assetToken) revert RecordAssetMismatch(propertyRecord, assetToken);
        if (record.status() != PropertyRecord.Status.Sold) revert PropertyNotSold(propertyRecord);

        uint256 supply = IERC20(assetToken).totalSupply();
        if (supply == 0) revert InvalidParams();

        liquidations[assetToken] = Liquidation({
            assetToken: assetToken,
            propertyRecord: propertyRecord,
            spv: spvWallet,
            totalSupplyAtOpen: supply,
            proceeds: proceeds,
            paidOut: 0,
            sweptAmount: 0,
            deadline: deadline,
            swept: false
        });
        paymentToken.safeTransferFrom(msg.sender, address(this), proceeds);
        emit LiquidationOpened(assetToken, propertyRecord, spvWallet, supply, proceeds, deadline);
        emit LiquidationFunded(assetToken, proceeds, proceeds);
        return true;
    }

    /// @notice Optional top-up before any redeem. Locked after the deadline or after the first redeem.
    function fundLiquidation(address assetToken, uint256 amount) external nonReentrant {
        if (assetToken == address(0)) revert InvalidParams();
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, assetToken);
        }
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (block.timestamp > liq.deadline || liq.paidOut != 0) revert LiquidationFundingLocked(assetToken);
        if (amount == 0) revert ZeroAmount();

        paymentToken.safeTransferFrom(msg.sender, address(this), amount);
        liq.proceeds += amount;
        emit LiquidationFunded(assetToken, amount, liq.proceeds);
    }

    /// @notice Burns `amount` from the investor (via allowance) and pays
    /// `amount / totalSupplyAtOpen * proceeds` mUSDC. Works while the token is paused.
    function redeem(address assetToken, uint256 amount) external nonReentrant {
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (block.timestamp > liq.deadline) revert LiquidationClosed(assetToken);
        if (amount == 0 || amount % ASSET_UNIT != 0) revert InvalidParams();
        if (liq.proceeds == 0 || liq.totalSupplyAtOpen == 0) revert InvalidParams();

        uint256 paid = Math.mulDiv(amount, liq.proceeds, liq.totalSupplyAtOpen);
        uint256 remaining = liq.proceeds - liq.paidOut - liq.sweptAmount;
        if (paid > remaining) paid = remaining;
        if (paid == 0) revert ZeroPayout();

        liq.paidOut += paid;

        // Burn directly from the holder (spends allowance, skips pause) — no intermediate transfer.
        // slither-disable-next-line reentrancy-no-eth (AssetToken.burnFromVault; nonReentrant; paidOut booked)
        AssetToken(assetToken).burnFromVault(msg.sender, amount);
        emit TokensBurned(assetToken, amount, 0);

        paymentToken.safeTransfer(msg.sender, paid);
        emit Redeemed(assetToken, msg.sender, amount, paid);
    }

    /// @notice After deadline, unclaimed proceeds go to the SPV wallet for safekeeping.
    function sweepLiquidation(address assetToken) external nonReentrant {
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (block.timestamp <= liq.deadline) revert LiquidationStillOpen(assetToken);

        liq.swept = true;
        uint256 leftover = liq.proceeds - liq.paidOut - liq.sweptAmount;
        liq.sweptAmount += leftover;
        if (leftover > 0) {
            paymentToken.safeTransfer(liq.spv, leftover);
        }
        emit LiquidationSwept(assetToken, liq.spv, leftover);
    }
}
