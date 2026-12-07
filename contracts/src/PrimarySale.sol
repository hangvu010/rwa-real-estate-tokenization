// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {AssetToken} from "./AssetToken.sol";

/// @title PrimarySale — issuer sells inventory of any AssetToken for MockUSDC
/// @notice Allowance-based, same reason as Marketplace: AssetToken checks the
/// real sender and receiver. The issuer approves this contract; buy() pulls
/// tokens from the issuer and USDC from the investor in one transaction.
/// One deployed sale contract serves every property (the week-1 stub was bound
/// to a single placeholder token).
///
/// `pricePerToken` is MockUSDC raw units (6 decimals) for 1 whole asset token (1e18).
contract PrimarySale is SeparatedAccessControl, ReentrancyGuard {
    using SafeERC20 for IERC20;

    uint256 public constant ASSET_UNIT = 1e18;
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    IERC20 public immutable paymentToken;

    struct Sale {
        address seller;
        uint256 pricePerToken;
        address proceedsReceiver;
        uint256 inventory;
        bool open;
    }

    mapping(address asset => Sale) public sales;

    event SaleOpened(
        address indexed asset,
        address indexed seller,
        uint256 inventory,
        uint256 pricePerToken,
        address proceedsReceiver
    );
    event SaleClosed(address indexed asset, address indexed seller);
    event Purchased(address indexed asset, address indexed buyer, uint256 amount, uint256 cost, uint256 inventory);

    error SaleClosedErr();
    error BadAmount();
    error NotSeller();
    error InsufficientPayment(uint256 have, uint256 need);
    error InsufficientAllowance(uint256 have, uint256 need);
    error InsufficientAssetBalance(uint256 have, uint256 need);
    error InsufficientAssetAllowance(uint256 have, uint256 need);
    error SellerFrozen(address seller);
    error SellerNotVerified(address seller);
    error BuyerFrozen(address buyer);
    error SaleAlreadyOpen();

    constructor(address admin, address issuer, address paymentToken_) {
        require(admin != address(0) && issuer != address(0) && paymentToken_ != address(0), "addr=0");
        paymentToken = IERC20(paymentToken_);
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = ISSUER_ROLE;
    }

    function quote(uint256 amount, uint256 pricePerToken) public pure returns (uint256) {
        if (amount == 0 || pricePerToken == 0) return 0;
        return Math.mulDiv(amount, pricePerToken, ASSET_UNIT, Math.Rounding.Ceil);
    }

    function openSale(address asset, uint256 inventory, uint256 pricePerToken, address proceedsReceiver)
        external
        onlyRole(ISSUER_ROLE)
    {
        if (asset == address(0) || inventory == 0 || pricePerToken == 0 || proceedsReceiver == address(0)) {
            revert BadAmount();
        }
        // Re-opening would silently replace price and inventory: close the running sale first.
        if (sales[asset].open) revert SaleAlreadyOpen();
        // A frozen or de-whitelisted seller could never deliver; refuse the sale up front.
        AssetToken token = AssetToken(asset);
        if (token.isFrozen(msg.sender)) revert SellerFrozen(msg.sender);
        if (!token.identityRegistry().isVerified(msg.sender)) revert SellerNotVerified(msg.sender);
        sales[asset] = Sale({
            seller: msg.sender,
            pricePerToken: pricePerToken,
            proceedsReceiver: proceedsReceiver,
            inventory: inventory,
            open: true
        });
        emit SaleOpened(asset, msg.sender, inventory, pricePerToken, proceedsReceiver);
    }

    function closeSale(address asset) external {
        Sale storage sale = sales[asset];
        if (!sale.open) revert SaleClosedErr();
        if (msg.sender != sale.seller && !hasRole(DEFAULT_ADMIN_ROLE, msg.sender)) revert NotSeller();
        sale.open = false;
        emit SaleClosed(asset, sale.seller);
    }

    function buy(address asset, uint256 amount) external nonReentrant {
        Sale storage sale = sales[asset];
        if (!sale.open) revert SaleClosedErr();
        if (amount == 0 || amount > sale.inventory) revert BadAmount();

        // Name the frozen party before any payment logic (the token would only say AccountFrozen).
        AssetToken token = AssetToken(asset);
        if (token.isFrozen(sale.seller)) revert SellerFrozen(sale.seller);
        if (token.isFrozen(msg.sender)) revert BuyerFrozen(msg.sender);

        uint256 cost = quote(amount, sale.pricePerToken);
        if (cost == 0) revert BadAmount();

        uint256 payBal = paymentToken.balanceOf(msg.sender);
        if (payBal < cost) revert InsufficientPayment(payBal, cost);
        uint256 payAllow = paymentToken.allowance(msg.sender, address(this));
        if (payAllow < cost) revert InsufficientAllowance(payAllow, cost);

        address seller = sale.seller;
        uint256 assetBal = IERC20(asset).balanceOf(seller);
        if (assetBal < amount) revert InsufficientAssetBalance(assetBal, amount);
        uint256 assetAllow = IERC20(asset).allowance(seller, address(this));
        if (assetAllow < amount) revert InsufficientAssetAllowance(assetAllow, amount);

        sale.inventory -= amount;
        if (sale.inventory == 0) sale.open = false;
        uint256 left = sale.inventory;

        paymentToken.safeTransferFrom(msg.sender, sale.proceedsReceiver, cost);
        // slither-disable-next-line arbitrary-send-erc20 (seller = the ISSUER_ROLE caller of openSale; docs/slither.md)
        IERC20(asset).safeTransferFrom(seller, msg.sender, amount);

        emit Purchased(asset, msg.sender, amount, cost, left);
    }
}
