// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {IIdentityRegistry} from "./IIdentityRegistry.sol";
import {AssetToken} from "./AssetToken.sol";
import {ValuationOracle} from "./ValuationOracle.sol";

/// @title OrderSettlement — atomic DvP settlement for off-chain EIP-712 order book (spec F5)
/// @notice Investors sign EIP-712 Order structs off-chain; the backend matches buy/sell pairs and
/// an operator key submits `settle` to atomically swap AssetToken <-> MockUSDC in a single tx.
///
/// Key design rules:
/// - Execution price is fixed to `sell.pricePerToken` (when `buy.pricePerToken >= sell.pricePerToken`).
/// - Platform fee (`feeBps`, default 50 bps = 0.5%, max 500 bps) and TNCN transfer tax
///   (`taxBps`, default 10 bps = 0.1%, max 1000 bps) are deducted from the seller's proceeds.
/// - Price band check enforces `price` within +-`priceBandBps[asset]` (default 2000 bps = +-20%)
///   of `AssetToken.valuationPerToken()`, falling back to `ValuationOracle.latestValuation(asset)`.
///   If both valuations are 0, the band check is skipped and `PriceBandSkipped` is emitted.
/// - Zero custody: funds flow directly between buyer, seller, `feeRecipient`, and `taxWallet`;
///   this contract holds 0 token and 0 mUSDC after every settlement.
contract OrderSettlement is EIP712, SeparatedAccessControl, Pausable, ReentrancyGuard {
    using SafeERC20 for IERC20;

    bytes32 public constant OPERATOR_ROLE = keccak256("OPERATOR_ROLE");

    uint256 public constant ASSET_UNIT = 1e18;
    uint256 public constant BPS = 10_000;
    uint8 public constant SIDE_BUY = 0;
    uint8 public constant SIDE_SELL = 1;

    uint16 public constant DEFAULT_FEE_BPS = 50; // 0.5%
    uint16 public constant MAX_FEE_BPS = 500; // 5%
    uint16 public constant DEFAULT_TAX_BPS = 10; // 0.1% TNCN
    uint16 public constant MAX_TAX_BPS = 1000; // 10%
    uint16 public constant DEFAULT_PRICE_BAND_BPS = 2000; // +-20%
    uint16 public constant MAX_PRICE_BAND_BPS = 10_000; // 100%

    bytes32 public constant ORDER_TYPEHASH = keccak256(
        "Order(address maker,address assetToken,uint8 side,uint256 amount,uint256 pricePerToken,"
        "uint64 expiry,uint256 nonce,uint256 salt)"
    );

    struct Order {
        address maker;
        address assetToken;
        uint8 side;
        uint256 amount;
        uint256 pricePerToken;
        uint64 expiry;
        uint256 nonce;
        uint256 salt;
    }

    IERC20 public immutable paymentToken;
    IIdentityRegistry public immutable identityRegistry;

    address public operator;
    address public feeRecipient;
    uint16 public feeBps;
    address public taxWallet;
    uint16 public taxBps;
    ValuationOracle public valuationOracle;

    mapping(bytes32 => uint256) public filled;
    mapping(bytes32 => bool) public cancelled;
    mapping(address => uint256) public nonces;
    mapping(address => bool) public tradingPaused;
    mapping(address => uint16) private _customPriceBandBps;
    mapping(address => bool) private _hasCustomPriceBand;

    event OrderSettled(
        bytes32 indexed buyHash,
        bytes32 indexed sellHash,
        address indexed assetToken,
        address buyer,
        address seller,
        uint256 fillAmount,
        uint256 price,
        uint256 cost,
        uint256 fee,
        uint256 tax
    );
    event OrderCancelled(bytes32 indexed orderHash, address indexed maker);
    event NonceIncremented(address indexed maker, uint256 newNonce);
    event TradingPausedUpdated(address indexed assetToken, bool paused, address indexed compliance);
    event PriceBandSkipped(address indexed assetToken, uint256 price);
    event OperatorUpdated(address indexed oldOperator, address indexed newOperator);
    event FeeUpdated(address indexed recipient, uint16 feeBps);
    event TaxUpdated(address indexed taxWallet, uint16 taxBps);
    event PriceBandUpdated(address indexed assetToken, uint16 bandBps);
    event ValuationOracleUpdated(address indexed oldOracle, address indexed newOracle);

    error ZeroAddress();
    error NotCompliance(address account);
    error TradingPaused(address assetToken);
    error AssetMismatch();
    error InvalidSide();
    error SelfTrade();
    error BadAmount();
    error BadPrice();
    error PriceCrossMismatch(uint256 buyPrice, uint256 sellPrice);
    error InvalidOrderSignature(address expectedMaker, address recoveredSigner);
    error OrderExpired(bytes32 orderHash, uint64 expiry);
    error InvalidOrderNonce(address maker, uint256 orderNonce, uint256 currentNonce);
    error OrderAlreadyCancelled(bytes32 orderHash);
    error FillExceedsOrder(bytes32 orderHash, uint256 fillAmount, uint256 remaining);
    error OrderPriceOutsideBand(address assetToken, uint256 price, uint256 referencePrice, uint16 bandBps);
    error OracleValuationExpired(address assetToken, uint64 validUntil);
    error OracleValuationFlagged(address assetToken);
    error NotVerified(address account);
    error AccountFrozen(address account);
    error InsufficientPayment(uint256 have, uint256 need);
    error InsufficientPaymentAllowance(uint256 have, uint256 need);
    error InsufficientAssetBalance(uint256 have, uint256 need);
    error InsufficientAssetAllowance(uint256 have, uint256 need);
    error NotMaker(address caller, address maker);
    error FeeTooHigh(uint256 bps, uint256 max);
    error TaxTooHigh(uint256 bps, uint256 max);
    error PriceBandTooHigh(uint256 bps, uint256 max);

    modifier onlyCompliance() {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        _;
    }

    constructor(
        address paymentToken_,
        address identityRegistry_,
        address admin_,
        address operator_,
        address feeRecipient_,
        address taxWallet_,
        address valuationOracle_
    ) EIP712("TTCS-RWA-OrderSettlement", "1") {
        if (
            paymentToken_ == address(0) || identityRegistry_ == address(0) || admin_ == address(0)
                || operator_ == address(0) || feeRecipient_ == address(0) || taxWallet_ == address(0)
        ) revert ZeroAddress();

        paymentToken = IERC20(paymentToken_);
        identityRegistry = IIdentityRegistry(identityRegistry_);

        _grantRole(DEFAULT_ADMIN_ROLE, admin_);
        _grantRole(OPERATOR_ROLE, operator_);

        _setFee(DEFAULT_FEE_BPS, feeRecipient_);
        _setTax(DEFAULT_TAX_BPS, taxWallet_);
        // slither-disable-next-line missing-zero-check (address(0) intentionally disables oracle fallback)
        valuationOracle = ValuationOracle(valuationOracle_);
        if (valuationOracle_ != address(0)) {
            emit ValuationOracleUpdated(address(0), valuationOracle_);
        }
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = OPERATOR_ROLE;
    }

    // ---------------------------------------------------------------- hashing & views

    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }

    function orderStructHash(Order calldata o) public pure returns (bytes32) {
        return keccak256(
            abi.encode(
                ORDER_TYPEHASH,
                o.maker,
                o.assetToken,
                o.side,
                o.amount,
                o.pricePerToken,
                o.expiry,
                o.nonce,
                o.salt
            )
        );
    }

    function hashOrder(Order calldata o) public view returns (bytes32) {
        return _hashTypedDataV4(orderStructHash(o));
    }

    function priceBandBps(address asset) public view returns (uint16) {
        return _hasCustomPriceBand[asset] ? _customPriceBandBps[asset] : DEFAULT_PRICE_BAND_BPS;
    }

    function remainingAmount(Order calldata o) external view returns (uint256) {
        bytes32 orderHash = hashOrder(o);
        if (cancelled[orderHash] || o.nonce != nonces[o.maker] || block.timestamp > o.expiry) return 0;
        uint256 used = filled[orderHash];
        return used >= o.amount ? 0 : o.amount - used;
    }

    function quoteSettlement(uint256 fillAmount, uint256 price)
        external
        view
        returns (uint256 cost, uint256 fee, uint256 tax, uint256 sellerProceeds)
    {
        cost = Math.mulDiv(fillAmount, price, ASSET_UNIT);
        fee = Math.mulDiv(cost, feeBps, BPS);
        tax = Math.mulDiv(cost, taxBps, BPS);
        sellerProceeds = cost - fee - tax;
    }

    // ---------------------------------------------------------------- settlement

    struct SettleContext {
        bytes32 buyHash;
        bytes32 sellHash;
        address asset;
        address buyer;
        address seller;
        uint256 price;
        uint256 cost;
        uint256 fee;
        uint256 tax;
        bool bandSkipped;
    }

    /// @notice Atomically settle a matched buy/sell EIP-712 order pair (operator only).
    function settle(
        Order calldata buy,
        bytes calldata buySig,
        Order calldata sell,
        bytes calldata sellSig,
        uint256 fillAmount
    ) external onlyRole(OPERATOR_ROLE) nonReentrant whenNotPaused {
        _validateOrderPair(buy, sell, fillAmount);
        address asset = buy.assetToken;
        if (tradingPaused[asset]) revert TradingPaused(asset);

        bytes32 buyHash = _verifyAndCheckOrder(buy, buySig, fillAmount);
        bytes32 sellHash = _verifyAndCheckOrder(sell, sellSig, fillAmount);
        uint256 price = sell.pricePerToken;
        uint256 cost = Math.mulDiv(fillAmount, price, ASSET_UNIT);
        if (cost == 0) revert BadAmount();

        SettleContext memory ctx = SettleContext({
            buyHash: buyHash,
            sellHash: sellHash,
            asset: asset,
            buyer: buy.maker,
            seller: sell.maker,
            price: price,
            cost: cost,
            fee: 0,
            tax: 0,
            bandSkipped: false
        });

        ctx.bandSkipped = _checkPriceBand(ctx.asset, ctx.price);
        _checkComplianceAndAllowances(ctx.asset, ctx.buyer, ctx.seller, fillAmount, ctx.cost);

        // Effects before external token transfers.
        filled[ctx.buyHash] += fillAmount;
        filled[ctx.sellHash] += fillAmount;

        (ctx.fee, ctx.tax) = _executeTransfers(ctx.asset, ctx.buyer, ctx.seller, fillAmount, ctx.cost);

        if (ctx.bandSkipped) emit PriceBandSkipped(ctx.asset, ctx.price);
        emit OrderSettled(
            ctx.buyHash,
            ctx.sellHash,
            ctx.asset,
            ctx.buyer,
            ctx.seller,
            fillAmount,
            ctx.price,
            ctx.cost,
            ctx.fee,
            ctx.tax
        );
    }

    function _validateOrderPair(Order calldata buy, Order calldata sell, uint256 fillAmount) internal pure {
        if (buy.assetToken == address(0)) revert ZeroAddress();
        if (buy.assetToken != sell.assetToken) revert AssetMismatch();
        if (buy.side != SIDE_BUY || sell.side != SIDE_SELL) revert InvalidSide();
        if (buy.maker == address(0) || sell.maker == address(0)) revert ZeroAddress();
        if (buy.maker == sell.maker) revert SelfTrade();
        if (fillAmount == 0 || buy.amount == 0 || sell.amount == 0) revert BadAmount();
        if (sell.pricePerToken == 0) revert BadPrice();
        if (buy.pricePerToken < sell.pricePerToken) {
            revert PriceCrossMismatch(buy.pricePerToken, sell.pricePerToken);
        }
    }

    function _verifyAndCheckOrder(Order calldata o, bytes calldata sig, uint256 fillAmount)
        internal
        view
        returns (bytes32 orderHash)
    {
        orderHash = hashOrder(o);
        address signer = ECDSA.recoverCalldata(orderHash, sig);
        if (signer != o.maker) revert InvalidOrderSignature(o.maker, signer);
        if (block.timestamp > o.expiry) revert OrderExpired(orderHash, o.expiry);
        uint256 currentNonce = nonces[o.maker];
        if (o.nonce != currentNonce) revert InvalidOrderNonce(o.maker, o.nonce, currentNonce);
        if (cancelled[orderHash]) revert OrderAlreadyCancelled(orderHash);
        uint256 remaining = o.amount - filled[orderHash];
        if (fillAmount > remaining) revert FillExceedsOrder(orderHash, fillAmount, remaining);
    }

    function _checkPriceBand(address asset, uint256 price) internal view returns (bool skipped) {
        AssetToken token = AssetToken(asset);
        uint256 refPrice = token.valuationPerToken();
        // slither-disable-next-line incorrect-equality (0 means asset valuation is not set yet)
        if (refPrice == 0 && address(valuationOracle) != address(0)) {
            ValuationOracle.Valuation memory v = valuationOracle.latestValuation(asset);
            if (v.valueUSDC > 0) {
                if (v.flagged) revert OracleValuationFlagged(asset);
                if (block.timestamp > v.validUntil) revert OracleValuationExpired(asset, v.validUntil);
                uint256 supply = token.totalSupply();
                if (supply > 0) {
                    refPrice = Math.mulDiv(uint256(v.valueUSDC), ASSET_UNIT, supply);
                }
            }
        }
        // slither-disable-next-line incorrect-equality (0 means neither asset nor oracle has a valuation)
        if (refPrice == 0) return true;

        uint16 band = priceBandBps(asset);
        uint256 diff = price > refPrice ? price - refPrice : refPrice - price;
        uint256 maxDiff = Math.mulDiv(refPrice, band, BPS);
        if (diff > maxDiff) revert OrderPriceOutsideBand(asset, price, refPrice, band);
        return false;
    }

    function _checkComplianceAndAllowances(
        address asset,
        address buyer,
        address seller,
        uint256 fillAmount,
        uint256 cost
    ) internal view {
        AssetToken token = AssetToken(asset);
        IIdentityRegistry reg = token.identityRegistry();
        if (!reg.isVerified(buyer)) revert NotVerified(buyer);
        if (!reg.isVerified(seller)) revert NotVerified(seller);
        if (token.isFrozen(buyer)) revert AccountFrozen(buyer);
        if (token.isFrozen(seller)) revert AccountFrozen(seller);

        uint256 payBal = paymentToken.balanceOf(buyer);
        if (payBal < cost) revert InsufficientPayment(payBal, cost);
        uint256 payAllow = paymentToken.allowance(buyer, address(this));
        if (payAllow < cost) revert InsufficientPaymentAllowance(payAllow, cost);

        uint256 assetBal = IERC20(asset).balanceOf(seller);
        if (assetBal < fillAmount) revert InsufficientAssetBalance(assetBal, fillAmount);
        uint256 assetAllow = IERC20(asset).allowance(seller, address(this));
        if (assetAllow < fillAmount) revert InsufficientAssetAllowance(assetAllow, fillAmount);
    }

    function _executeTransfers(address asset, address buyer, address seller, uint256 fillAmount, uint256 cost)
        internal
        returns (uint256 fee, uint256 tax)
    {
        fee = Math.mulDiv(cost, feeBps, BPS);
        tax = Math.mulDiv(cost, taxBps, BPS);
        uint256 sellerProceeds = cost - fee - tax;

        if (sellerProceeds > 0) {
            // slither-disable-next-line arbitrary-send-erc20 (buyer signed EIP-712 Order and approved this contract)
            paymentToken.safeTransferFrom(buyer, seller, sellerProceeds);
        }
        if (fee > 0) {
            // slither-disable-next-line arbitrary-send-erc20 (buyer signed EIP-712 Order; fee goes to feeRecipient)
            paymentToken.safeTransferFrom(buyer, feeRecipient, fee);
        }
        if (tax > 0) {
            // slither-disable-next-line arbitrary-send-erc20 (buyer signed EIP-712 Order; tax goes to taxWallet)
            paymentToken.safeTransferFrom(buyer, taxWallet, tax);
        }
        // slither-disable-next-line arbitrary-send-erc20 (seller signed EIP-712 Order and approved this contract)
        IERC20(asset).safeTransferFrom(seller, buyer, fillAmount);
    }

    // ---------------------------------------------------------------- user cancel / nonce

    /// @notice Permanently cancel a single signed order on-chain (maker only, works even while paused).
    function cancelOrder(Order calldata o) external {
        if (msg.sender != o.maker) revert NotMaker(msg.sender, o.maker);
        bytes32 orderHash = hashOrder(o);
        if (cancelled[orderHash]) revert OrderAlreadyCancelled(orderHash);
        cancelled[orderHash] = true;
        emit OrderCancelled(orderHash, msg.sender);
    }

    /// @notice Increment caller's nonce, invalidating all previously signed orders of `msg.sender`.
    function incrementNonce() external returns (uint256 newNonce) {
        newNonce = ++nonces[msg.sender];
        emit NonceIncremented(msg.sender, newNonce);
    }

    // ---------------------------------------------------------------- compliance pause controls

    function pause() external onlyCompliance {
        _pause();
    }

    function unpause() external onlyCompliance {
        _unpause();
    }

    function setTradingPaused(address asset, bool paused_) external onlyCompliance {
        if (asset == address(0)) revert ZeroAddress();
        tradingPaused[asset] = paused_;
        emit TradingPausedUpdated(asset, paused_, msg.sender);
    }

    // ---------------------------------------------------------------- admin configuration

    function setOperator(address newOperator) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newOperator == address(0)) revert ZeroAddress();
        _grantRole(OPERATOR_ROLE, newOperator);
    }

    /// @dev Keep `operator` strictly synchronized with `OPERATOR_ROLE` (at most one active operator).
    function _grantRole(bytes32 role, address account) internal override returns (bool granted) {
        if (role == OPERATOR_ROLE) {
            if (account == address(0)) revert ZeroAddress();
            address old = operator;
            granted = super._grantRole(role, account);
            if (granted) {
                if (old != address(0) && old != account) {
                    super._revokeRole(OPERATOR_ROLE, old);
                }
                operator = account;
                emit OperatorUpdated(old, account);
            }
            return granted;
        }
        return super._grantRole(role, account);
    }

    function _revokeRole(bytes32 role, address account) internal override returns (bool revoked) {
        revoked = super._revokeRole(role, account);
        if (revoked && role == OPERATOR_ROLE && operator == account) {
            operator = address(0);
            emit OperatorUpdated(account, address(0));
        }
    }

    function setFee(uint16 feeBps_, address recipient) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setFee(feeBps_, recipient);
    }

    function _setFee(uint16 feeBps_, address recipient) internal {
        if (feeBps_ > MAX_FEE_BPS) revert FeeTooHigh(feeBps_, MAX_FEE_BPS);
        if (recipient == address(0)) revert ZeroAddress();
        feeBps = feeBps_;
        feeRecipient = recipient;
        emit FeeUpdated(recipient, feeBps_);
    }

    function setTax(uint16 taxBps_, address taxWallet_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setTax(taxBps_, taxWallet_);
    }

    function _setTax(uint16 taxBps_, address taxWallet_) internal {
        if (taxBps_ > MAX_TAX_BPS) revert TaxTooHigh(taxBps_, MAX_TAX_BPS);
        if (taxWallet_ == address(0)) revert ZeroAddress();
        taxBps = taxBps_;
        taxWallet = taxWallet_;
        emit TaxUpdated(taxWallet_, taxBps_);
    }

    function setPriceBandBps(address asset, uint16 bandBps_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (asset == address(0)) revert ZeroAddress();
        if (bandBps_ > MAX_PRICE_BAND_BPS) revert PriceBandTooHigh(bandBps_, MAX_PRICE_BAND_BPS);
        _customPriceBandBps[asset] = bandBps_;
        _hasCustomPriceBand[asset] = true;
        emit PriceBandUpdated(asset, bandBps_);
    }

    function setValuationOracle(address newOracle) external onlyRole(DEFAULT_ADMIN_ROLE) {
        address old = address(valuationOracle);
        // slither-disable-next-line missing-zero-check (address(0) disables oracle fallback)
        valuationOracle = ValuationOracle(newOracle);
        emit ValuationOracleUpdated(old, newOracle);
    }
}
