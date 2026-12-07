// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {AssetToken} from "./AssetToken.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title Marketplace — fixed-price secondary market for AssetToken, with escrow
/// @notice `list` moves the tokens into this contract; `buy` pays the seller (minus the fee) and
/// delivers from escrow in the same transaction (atomic DvP); `cancel` returns what is left.
///
/// Compliance: AssetToken._update checks sender and receiver on every move, so this contract must
/// be on the IdentityRegistry whitelist (Compliance adds it at deploy) and never frozen. The
/// buyer and the seller are still checked here on every fill (KYC + not frozen), and the token
/// itself still enforces pause, freeze, lock-up, holder limit and the foreign-ownership cap on the
/// escrow -> buyer leg. Locked (lock-up) tokens cannot be listed: the escrow transfer reverts.
///
/// Fee: `feeBps` of the payment (rounded down), capped at MAX_FEE_BPS, set by DEFAULT_ADMIN_ROLE and
/// paid to `feeRecipient` out of the seller's proceeds. The rate is fixed per listing when it is
/// created, so a later fee change never alters an order already on the book.
///
/// `pricePerToken` is MockUSDC raw units (6 decimals) for 1 whole asset token (1e18 raw).
contract Marketplace is AccessControl, ReentrancyGuard {
    using SafeERC20 for IERC20;

    uint256 public constant ASSET_UNIT = 1e18;
    uint256 public constant BPS = 10_000;
    uint16 public constant MAX_FEE_BPS = 500; // 5 %

    IERC20 public immutable paymentToken;
    IdentityRegistry public immutable identityRegistry;

    struct Listing {
        address seller;
        address assetToken;
        uint256 amountRemaining;
        uint256 pricePerToken;
        bool active;
        uint16 feeBps;
    }

    uint256 public nextListingId;
    mapping(uint256 => Listing) public listings;
    /// @notice Tokens held in escrow per AssetToken (sum of active listings' amountRemaining).
    mapping(address => uint256) public escrowed;

    address public feeRecipient;
    uint16 public feeBps;

    event Listed(
        uint256 indexed listingId,
        address indexed seller,
        address indexed assetToken,
        uint256 amount,
        uint256 pricePerToken
    );
    event Purchased(
        uint256 indexed listingId,
        address indexed buyer,
        uint256 amount,
        uint256 cost,
        uint256 remaining
    );
    event Cancelled(uint256 indexed listingId, address indexed seller, uint256 remaining);
    event FeeCharged(uint256 indexed listingId, address indexed recipient, uint256 fee);
    event FeeUpdated(address indexed recipient, uint16 feeBps);

    error NotVerified(address account);
    error AccountFrozen(address account);
    error MarketplaceNotVerified();
    error NotSeller();
    error SelfTrade();
    error ListingInactive();
    error BadAmount();
    error FeeTooHigh(uint256 bps, uint256 max);
    error BadFeeRecipient();
    error EscrowMismatch(uint256 received, uint256 expected);
    error InsufficientPayment(uint256 have, uint256 need);
    error InsufficientAllowance(uint256 have, uint256 need);
    error InsufficientAssetBalance(uint256 have, uint256 need);
    error InsufficientAssetAllowance(uint256 have, uint256 need);

    constructor(address paymentToken_, address identityRegistry_, address admin_, address feeRecipient_, uint16 feeBps_) {
        require(paymentToken_ != address(0) && identityRegistry_ != address(0) && admin_ != address(0), "addr=0");
        paymentToken = IERC20(paymentToken_);
        identityRegistry = IdentityRegistry(identityRegistry_);
        _grantRole(DEFAULT_ADMIN_ROLE, admin_);
        _setFee(feeBps_, feeRecipient_);
    }

    // ---------------------------------------------------------------- fee

    function setFee(uint16 feeBps_, address recipient) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _setFee(feeBps_, recipient);
    }

    function _setFee(uint16 feeBps_, address recipient) internal {
        if (feeBps_ > MAX_FEE_BPS) revert FeeTooHigh(feeBps_, MAX_FEE_BPS);
        if (recipient == address(0)) revert BadFeeRecipient();
        feeBps = feeBps_;
        feeRecipient = recipient;
        emit FeeUpdated(recipient, feeBps_);
    }

    /// @notice Fee on a payment of `cost` at `bps` (rounded down, in the seller's favour).
    function feeOf(uint256 cost, uint256 bps) public pure returns (uint256) {
        return cost * bps / BPS;
    }

    /// @notice USDC raw units a buyer pays for `amount` raw asset tokens (rounds up).
    function quote(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Ceil);
    }

    // ---------------------------------------------------------------- orders

    /// @notice Escrow `amount` raw tokens and open a listing. Needs `approve(marketplace, amount)`.
    function list(address assetToken, uint256 amount, uint256 pricePerToken) external nonReentrant returns (uint256 id) {
        if (assetToken == address(0) || amount == 0 || pricePerToken == 0) revert BadAmount();
        if (!identityRegistry.isVerified(address(this))) revert MarketplaceNotVerified();
        if (!identityRegistry.isVerified(msg.sender)) revert NotVerified(msg.sender);
        if (AssetToken(assetToken).isFrozen(msg.sender)) revert AccountFrozen(msg.sender);

        IERC20 asset = IERC20(assetToken);
        uint256 balance = asset.balanceOf(msg.sender);
        if (balance < amount) revert InsufficientAssetBalance(balance, amount);
        uint256 allowance = asset.allowance(msg.sender, address(this));
        if (allowance < amount) revert InsufficientAssetAllowance(allowance, amount);

        id = ++nextListingId;
        listings[id] = Listing({
            seller: msg.sender,
            assetToken: assetToken,
            amountRemaining: amount,
            pricePerToken: pricePerToken,
            active: true,
            feeBps: feeBps
        });
        escrowed[assetToken] += amount;
        emit Listed(id, msg.sender, assetToken, amount, pricePerToken);

        uint256 before = asset.balanceOf(address(this));
        asset.safeTransferFrom(msg.sender, address(this), amount);
        uint256 received = asset.balanceOf(address(this)) - before;
        if (received != amount) revert EscrowMismatch(received, amount);
    }

    /// @notice Buy `amount` raw units (full or partial). Payment and delivery happen in this tx.
    function buy(uint256 id, uint256 amount) external nonReentrant {
        Listing storage listing = listings[id];
        if (!listing.active) revert ListingInactive();
        if (amount == 0 || amount > listing.amountRemaining) revert BadAmount();

        address seller = listing.seller;
        address asset = listing.assetToken;
        if (msg.sender == seller) revert SelfTrade();
        if (!identityRegistry.isVerified(msg.sender)) revert NotVerified(msg.sender);
        if (!identityRegistry.isVerified(seller)) revert NotVerified(seller);
        if (AssetToken(asset).isFrozen(msg.sender)) revert AccountFrozen(msg.sender);
        if (AssetToken(asset).isFrozen(seller)) revert AccountFrozen(seller);

        uint256 cost = quote(amount, listing.pricePerToken);
        if (cost == 0) revert BadAmount();
        uint256 payBal = paymentToken.balanceOf(msg.sender);
        if (payBal < cost) revert InsufficientPayment(payBal, cost);
        uint256 payAllow = paymentToken.allowance(msg.sender, address(this));
        if (payAllow < cost) revert InsufficientAllowance(payAllow, cost);
        uint256 fee = feeOf(cost, listing.feeBps);
        address recipient = feeRecipient;

        listing.amountRemaining -= amount;
        if (listing.amountRemaining == 0) listing.active = false;
        uint256 remaining = listing.amountRemaining;
        escrowed[asset] -= amount;

        paymentToken.safeTransferFrom(msg.sender, seller, cost - fee);
        if (fee > 0) {
            paymentToken.safeTransferFrom(msg.sender, recipient, fee);
            emit FeeCharged(id, recipient, fee);
        }
        IERC20(asset).safeTransfer(msg.sender, amount);

        emit Purchased(id, msg.sender, amount, cost, remaining);
    }

    /// @notice Close the listing and return the unsold tokens to the seller. The token's own rules
    /// still apply to the return leg (a frozen or de-whitelisted seller waits for Compliance).
    function cancel(uint256 id) external nonReentrant {
        Listing storage listing = listings[id];
        if (!listing.active) revert ListingInactive();
        if (msg.sender != listing.seller) revert NotSeller();
        uint256 remaining = listing.amountRemaining;
        address asset = listing.assetToken;
        listing.active = false;
        listing.amountRemaining = 0;
        escrowed[asset] -= remaining;
        emit Cancelled(id, msg.sender, remaining);
        IERC20(asset).safeTransfer(msg.sender, remaining);
    }
}
