// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OnchainIdBase} from "./onchainid/OnchainIdBase.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";

/// @dev Lam Sơn B-1207: valuation 168.000 mUSDC at the default 50 mUSDC/token = 3.360 tokens.
/// 80 % offered (2.688 = hard cap), 20 % (672) retained by the owner with a 12-month lock.
abstract contract OfferingBase is OnchainIdBase {
    uint256 constant U = 1e18;
    uint256 constant MAX_SUPPLY = 3360 * U;

    address issuer = address(0x155);
    address owner = address(0x0E1);
    address spv = address(0x5B7);
    address feeRecipient = address(0xFEE);
    address alice = address(0xA1); // VN, tier 1
    address bob = address(0xB0B); // VN, tier 2
    address carol = address(0xCA); // VN, tier 2
    address kim = address(0x410); // Hàn Quốc, tier 2
    address stranger = address(0xD00);

    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    OfferingEscrow escrow;

    function _deployOffering() internal {
        _deployOnchainId();
        usdc = new MockUSDC();
        factory = new AssetFactory(admin, issuer, address(idRegistry));
        escrow = new OfferingEscrow(admin, issuer, address(usdc), address(idRegistry), feeRecipient);
        vm.prank(admin);
        factory.setOfferingMinter(address(escrow));
        vm.prank(issuer);
        token =
            AssetToken(factory.createOfferingAsset("Lam Son B-1207", "LSR02", "ipfs://lsr02", bytes32(0), MAX_SUPPLY));

        _onboard(owner, 2, ClaimTopics.VIETNAM);
        _onboard(alice, 1, ClaimTopics.VIETNAM);
        _onboard(bob, 2, ClaimTopics.VIETNAM);
        _onboard(carol, 2, ClaimTopics.VIETNAM);
        _onboard(kim, 2, 410);
        _fund(alice);
        _fund(bob);
        _fund(carol);
        _fund(kim);
    }

    function _fund(address who) internal {
        vm.startPrank(who);
        usdc.faucet(1_000_000e6);
        usdc.approve(address(escrow), type(uint256).max);
        vm.stopPrank();
    }

    function _terms() internal view returns (OfferingEscrow.Terms memory t) {
        uint64 opens = uint64(block.timestamp + 15 days);
        t = OfferingEscrow.Terms({
            asset: address(token),
            price: 0, // default 50 mUSDC
            softCap: 1600 * U,
            hardCap: 2688 * U,
            minPurchase: 2 * U,
            tier1Max: 200 * U,
            tier2Max: 2000 * U,
            opensAt: opens,
            closesAt: opens + 28 days,
            foreignOnly: false,
            proceedsReceiver: spv,
            feeBps: 150,
            retainedReceiver: owner,
            retainedAmount: 672 * U,
            retainedLockup: 365 days
        });
    }

    function _create(OfferingEscrow.Terms memory t) internal returns (uint256 id) {
        vm.prank(issuer);
        id = escrow.createOffering(t);
    }

    function _openDefault() internal returns (uint256 id) {
        OfferingEscrow.Terms memory t = _terms();
        id = _create(t);
        vm.warp(t.opensAt);
    }

    function _buy(address who, uint256 id, uint256 tokens) internal returns (uint256) {
        vm.prank(who);
        return escrow.subscribe(id, tokens * U);
    }
}
