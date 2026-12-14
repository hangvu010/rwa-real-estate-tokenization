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
/// the asset's PropertyRecord is Sold: proceeds are funded in mUSDC, holders redeem against the
/// supply snapshot taken at open, and after the deadline leftover mUSDC is swept to the SPV wallet.
///
/// Burn rule: only this contract holds `AssetToken.BURNER_ROLE` and calls `burnFromVault`. There is
/// no manual burn path for holders or the issuer.
contract RedemptionVault is ReentrancyGuard {
    using SafeERC20 for IERC20;

    uint256 public constant ASSET_UNIT = 1e18;
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    uint64 public constant MIN_WINDOW = 1 hours;
    uint64 public constant MAX_WINDOW = 3650 days;
    uint64 public constant MIN_LIQUIDATION_PERIOD = 1 hours;
    uint64 public constant MAX_LIQUIDATION_PERIOD = 3650 days;

    IERC20 public immutable paymentToken;

    struct Buyback {
        address assetToken;
        address issuer;
        uint256 pricePerToken; // raw mUSDC per 1 whole asset token (1e18)
        uint256 maxAmount; // asset token units
        uint256 funded; // mUSDC deposited for this round (never decreases)
        uint256 paidOut; // mUSDC paid to claimers
        uint256 totalTendered;
        uint256 acceptedRatioX18; // min(1e18, maxAmount * 1e18 / totalTendered) after finalize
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
        uint256 paidOut; // mUSDC paid to redeemers
        uint64 deadline;
        bool swept;
    }

    uint256 public nextBuybackId = 1;
    mapping(uint256 => Buyback) public buybacks;
    mapping(uint256 => mapping(address => uint256)) public tendered;
    mapping(uint256 => mapping(address => bool)) public claimed;
    mapping(address => Liquidation) public liquidations;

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
    event LiquidationOpened(
        address indexed assetToken, address indexed propertyRecord, address spv, uint256 totalSupplyAtOpen, uint64 deadline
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
    error BuybackWindowOpen(uint256 id);
    error AlreadyFinalized(uint256 id);
    error NotFinalized(uint256 id);
    error NothingTendered(uint256 id, address holder);
    error AlreadyClaimed(uint256 id, address holder);
    error PropertyNotSold(address propertyRecord);
    error RecordAssetMismatch(address propertyRecord, address assetToken);
    error LiquidationExists(address assetToken);
    error UnknownLiquidation(address assetToken);
    error LiquidationClosed(address assetToken);
    error LiquidationStillOpen(address assetToken);
    error AlreadySwept(address assetToken);
    error ZeroAmount();

    constructor(address paymentToken_) {
        require(paymentToken_ != address(0), "payment=0");
        paymentToken = IERC20(paymentToken_);
    }

    /// @notice mUSDC cost for `amount` asset-token units at `pricePerToken` (ceil, same as PrimarySale).
    function quote(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Ceil);
    }

    function requiredBuybackFunding(uint256 id) public view returns (uint256) {
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        return quote(b.maxAmount, b.pricePerToken);
    }

    function isBuybackFunded(uint256 id) public view returns (bool) {
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        return b.funded >= quote(b.maxAmount, b.pricePerToken);
    }

    // ---------------------------------------------------------------- buyback

    function createBuyback(address assetToken, uint256 pricePerToken, uint256 maxAmount, uint64 start, uint64 end)
        external
        returns (uint256 id)
    {
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, assetToken);
        }
        if (
            assetToken == address(0) || pricePerToken == 0 || maxAmount == 0 || maxAmount % ASSET_UNIT != 0
                || start < block.timestamp || end <= start || end - start < MIN_WINDOW || end - start > MAX_WINDOW
        ) {
            revert InvalidParams();
        }

        id = nextBuybackId++;
        buybacks[id] = Buyback({
            assetToken: assetToken,
            issuer: msg.sender,
            pricePerToken: pricePerToken,
            maxAmount: maxAmount,
            funded: 0,
            paidOut: 0,
            totalTendered: 0,
            acceptedRatioX18: 0,
            start: start,
            end: end,
            finalized: false
        });
        emit BuybackCreated(id, assetToken, msg.sender, pricePerToken, maxAmount, start, end);
    }

    /// @notice Issuer (or anyone the issuer authorized via allowance) deposits mUSDC. Tendering
    /// opens only once `funded >= maxAmount * price` (see `isBuybackFunded`).
    function fundBuyback(uint256 id, uint256 amount) external nonReentrant {
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (amount == 0) revert ZeroAmount();

        paymentToken.safeTransferFrom(msg.sender, address(this), amount);
        b.funded += amount;
        emit BuybackFunded(id, amount, b.funded);
    }

    function tender(uint256 id, uint256 amount) external nonReentrant {
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (!isBuybackFunded(id)) revert BuybackNotFunded(id);
        if (block.timestamp < b.start || block.timestamp > b.end) revert OutsideTenderWindow(id);
        if (amount == 0 || amount % ASSET_UNIT != 0) revert InvalidParams();

        IERC20(b.assetToken).safeTransferFrom(msg.sender, address(this), amount);
        tendered[id][msg.sender] += amount;
        b.totalTendered += amount;
        emit Tendered(id, msg.sender, amount);
    }

    function finalizeBuyback(uint256 id) external {
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (b.finalized) revert AlreadyFinalized(id);
        if (block.timestamp <= b.end) revert BuybackWindowOpen(id);

        b.finalized = true;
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
        Buyback storage b = buybacks[id];
        if (b.assetToken == address(0)) revert UnknownBuyback(id);
        if (!b.finalized) revert NotFinalized(id);
        if (claimed[id][msg.sender]) revert AlreadyClaimed(id, msg.sender);

        uint256 held = tendered[id][msg.sender];
        if (held == 0) revert NothingTendered(id, msg.sender);
        claimed[id][msg.sender] = true;

        uint256 accepted = Math.mulDiv(held, b.acceptedRatioX18, ASSET_UNIT);
        uint256 returnedTokens = held - accepted;
        uint256 paid = quote(accepted, b.pricePerToken);
        // Cap payout to remaining funded (dust from ceil quotes vs floor on claims).
        uint256 remaining = b.funded - b.paidOut;
        if (paid > remaining) paid = remaining;

        // Effects before interactions (CEI): claim flag already set; book the payout next.
        b.paidOut += paid;

        AssetToken asset = AssetToken(b.assetToken);
        if (accepted > 0) {
            // slither-disable-next-line reentrancy-no-eth (burnFromVault is AssetToken with BURNER_ROLE; nonReentrant; paidOut already updated)
            asset.burnFromVault(address(this), accepted);
            emit TokensBurned(b.assetToken, accepted, id);
        }
        if (returnedTokens > 0) {
            IERC20(b.assetToken).safeTransfer(msg.sender, returnedTokens);
        }
        if (paid > 0) {
            paymentToken.safeTransfer(msg.sender, paid);
        }
        emit BuybackClaimed(id, msg.sender, accepted, paid, returnedTokens);
    }

    // ---------------------------------------------------------------- liquidation

    /// @notice Issuer opens redemption after the property is sold on-chain. Snapshots totalSupply
    /// so later burns do not change each holder's share of proceeds.
    function openLiquidation(address assetToken, address propertyRecord, address spvWallet, uint64 deadline)
        external
        returns (bool)
    {
        if (!IAccessControl(assetToken).hasRole(ISSUER_ROLE, msg.sender)) {
            revert NotIssuer(msg.sender, assetToken);
        }
        if (assetToken == address(0) || propertyRecord == address(0) || spvWallet == address(0)) {
            revert InvalidParams();
        }
        if (
            deadline < block.timestamp + MIN_LIQUIDATION_PERIOD
                || deadline > block.timestamp + MAX_LIQUIDATION_PERIOD
        ) {
            revert InvalidParams();
        }
        if (liquidations[assetToken].totalSupplyAtOpen != 0 || liquidations[assetToken].propertyRecord != address(0)) {
            revert LiquidationExists(assetToken);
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
            proceeds: 0,
            paidOut: 0,
            deadline: deadline,
            swept: false
        });
        emit LiquidationOpened(assetToken, propertyRecord, spvWallet, supply, deadline);
        return true;
    }

    function fundLiquidation(address assetToken, uint256 amount) external nonReentrant {
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (amount == 0) revert ZeroAmount();

        paymentToken.safeTransferFrom(msg.sender, address(this), amount);
        liq.proceeds += amount;
        emit LiquidationFunded(assetToken, amount, liq.proceeds);
    }

    /// @notice Investor sends `amount` tokens; vault burns them and pays
    /// `amount / totalSupplyAtOpen * proceeds` mUSDC.
    function redeem(address assetToken, uint256 amount) external nonReentrant {
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (block.timestamp > liq.deadline) revert LiquidationClosed(assetToken);
        if (amount == 0 || amount % ASSET_UNIT != 0) revert InvalidParams();
        if (liq.proceeds == 0 || liq.totalSupplyAtOpen == 0) revert InvalidParams();

        uint256 paid = Math.mulDiv(amount, liq.proceeds, liq.totalSupplyAtOpen);
        uint256 remaining = liq.proceeds - liq.paidOut;
        if (paid > remaining) paid = remaining;

        // Effects before interactions (CEI): book payout, then pull/burn/pay.
        liq.paidOut += paid;

        IERC20(assetToken).safeTransferFrom(msg.sender, address(this), amount);
        // slither-disable-next-line reentrancy-no-eth (trusted AssetToken.burnFromVault; nonReentrant; paidOut already updated)
        AssetToken(assetToken).burnFromVault(address(this), amount);
        emit TokensBurned(assetToken, amount, 0);

        if (paid > 0) paymentToken.safeTransfer(msg.sender, paid);
        emit Redeemed(assetToken, msg.sender, amount, paid);
    }

    /// @notice After deadline, unclaimed proceeds go to the SPV wallet for safekeeping.
    function sweepLiquidation(address assetToken) external nonReentrant {
        Liquidation storage liq = liquidations[assetToken];
        if (liq.propertyRecord == address(0)) revert UnknownLiquidation(assetToken);
        if (liq.swept) revert AlreadySwept(assetToken);
        if (block.timestamp <= liq.deadline) revert LiquidationStillOpen(assetToken);

        liq.swept = true;
        uint256 leftover = liq.proceeds - liq.paidOut;
        if (leftover > 0) {
            paymentToken.safeTransfer(liq.spv, leftover);
        }
        emit LiquidationSwept(assetToken, liq.spv, leftover);
    }
}
