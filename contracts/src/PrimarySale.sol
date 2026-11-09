// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {AssetToken} from "./AssetToken.sol";

/// @title PrimarySale — minimal stub for week-1 (open/close + buy path skeleton)
contract PrimarySale is AccessControl {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    AssetToken public immutable assetToken;
    IERC20 public immutable paymentToken;
    uint256 public pricePerToken; // payment token units per 1 asset token (wei-style)
    bool public open;
    address public proceedsReceiver;

    event SaleConfigured(uint256 pricePerToken, address proceedsReceiver);
    event SaleOpened(bool open);
    event Purchased(address indexed buyer, uint256 amount, uint256 cost);

    constructor(
        address admin,
        address issuer,
        address assetToken_,
        address paymentToken_,
        address proceedsReceiver_,
        uint256 pricePerToken_
    ) {
        require(admin != address(0) && issuer != address(0), "role=0");
        assetToken = AssetToken(assetToken_);
        paymentToken = IERC20(paymentToken_);
        proceedsReceiver = proceedsReceiver_;
        pricePerToken = pricePerToken_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
    }

    function configure(uint256 price, address receiver) external onlyRole(ISSUER_ROLE) {
        pricePerToken = price;
        proceedsReceiver = receiver;
        emit SaleConfigured(price, receiver);
    }

    function setOpen(bool isOpen) external onlyRole(ISSUER_ROLE) {
        open = isOpen;
        emit SaleOpened(isOpen);
    }

    /// @notice Buyer pays MockUSDC; issuer must have pre-minted tokens to this contract.
    function buy(uint256 amount) external {
        require(open, "sale closed");
        require(amount > 0, "amount=0");
        uint256 cost = amount * pricePerToken;
        require(paymentToken.transferFrom(msg.sender, proceedsReceiver, cost), "pay fail");
        require(assetToken.transfer(msg.sender, amount), "token transfer fail");
        emit Purchased(msg.sender, amount, cost);
    }
}
