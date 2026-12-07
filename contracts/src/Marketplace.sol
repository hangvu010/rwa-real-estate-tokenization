// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {AssetToken} from "./AssetToken.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title Marketplace — fixed-price secondary market for AssetToken
/// @notice Allowance-based settlement, not escrow.
///
/// AssetToken._update requires both the sender and the receiver to be KYC-verified
/// and unfrozen. An escrow would move tokens to this contract, so the marketplace
/// address itself would have to be whitelisted (and must never be frozen) or every
/// list/fill would revert NotVerified. Pulling with transferFrom(seller, buyer)
/// keeps the compliance check on the two real accounts and still swaps token and
/// MockUSDC in one transaction. The seller must approve this contract; a later
/// revoke or freeze makes the fill revert rather than moving already-escrowed tokens.
///
/// `pricePerToken` is MockUSDC raw units (6 decimals) for 1 whole asset token (1e18 raw).
contract Marketplace is ReentrancyGuard {
    using SafeERC20 for IERC20;

    uint256 public constant ASSET_UNIT = 1e18;

    IERC20 public immutable paymentToken;
    IdentityRegistry public immutable identityRegistry;

    struct Listing {
        address seller;
        address assetToken;
        uint256 amountRemaining;
        uint256 pricePerToken;
        bool active;
    }

    uint256 public nextListingId;
    mapping(uint256 => Listing) public listings;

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

    error NotVerified(address account);
    error AccountFrozen(address account);
    error NotSeller();
    error ListingInactive();
    error BadAmount();
    error InsufficientPayment(uint256 have, uint256 need);
    error InsufficientAllowance(uint256 have, uint256 need);
    error InsufficientAssetBalance(uint256 have, uint256 need);
    error InsufficientAssetAllowance(uint256 have, uint256 need);

    constructor(address paymentToken_, address identityRegistry_) {
        require(paymentToken_ != address(0) && identityRegistry_ != address(0), "addr=0");
        paymentToken = IERC20(paymentToken_);
        identityRegistry = IdentityRegistry(identityRegistry_);
    }

    /// @notice USDC raw units a buyer pays for `amount` raw asset tokens (rounds up).
    function quote(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Ceil);
    }

    function list(address assetToken, uint256 amount, uint256 pricePerToken) external returns (uint256 id) {
        if (assetToken == address(0) || amount == 0 || pricePerToken == 0) revert BadAmount();
        if (!identityRegistry.isVerified(msg.sender)) revert NotVerified(msg.sender);
        if (AssetToken(assetToken).isFrozen(msg.sender)) revert AccountFrozen(msg.sender);

        uint256 balance = IERC20(assetToken).balanceOf(msg.sender);
        if (balance < amount) revert InsufficientAssetBalance(balance, amount);
        uint256 allowance = IERC20(assetToken).allowance(msg.sender, address(this));
        if (allowance < amount) revert InsufficientAssetAllowance(allowance, amount);

        id = ++nextListingId;
        listings[id] = Listing({
            seller: msg.sender,
            assetToken: assetToken,
            amountRemaining: amount,
            pricePerToken: pricePerToken,
            active: true
        });
        emit Listed(id, msg.sender, assetToken, amount, pricePerToken);
    }

    /// @notice Buy `amount` raw units (full or partial). Token and USDC move in this tx.
    function buy(uint256 id, uint256 amount) external nonReentrant {
        Listing storage listing = listings[id];
        if (!listing.active) revert ListingInactive();
        if (amount == 0 || amount > listing.amountRemaining) revert BadAmount();

        address seller = listing.seller;
        address asset = listing.assetToken;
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

        uint256 assetBal = IERC20(asset).balanceOf(seller);
        if (assetBal < amount) revert InsufficientAssetBalance(assetBal, amount);
        uint256 assetAllow = IERC20(asset).allowance(seller, address(this));
        if (assetAllow < amount) revert InsufficientAssetAllowance(assetAllow, amount);

        listing.amountRemaining -= amount;
        if (listing.amountRemaining == 0) listing.active = false;
        uint256 remaining = listing.amountRemaining;

        paymentToken.safeTransferFrom(msg.sender, seller, cost);
        // slither-disable-next-line arbitrary-send-erc20 (seller = listing.seller, who listed and approved; docs/slither.md)
        IERC20(asset).safeTransferFrom(seller, msg.sender, amount);

        emit Purchased(id, msg.sender, amount, cost, remaining);
    }

    function cancel(uint256 id) external {
        Listing storage listing = listings[id];
        if (!listing.active) revert ListingInactive();
        if (msg.sender != listing.seller) revert NotSeller();
        uint256 remaining = listing.amountRemaining;
        listing.active = false;
        listing.amountRemaining = 0;
        emit Cancelled(id, msg.sender, remaining);
    }
}
