// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OfferingBase} from "./OfferingBase.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {ClaimIdentityRegistry} from "../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";

/// @notice On-chain proof for P1-06: multi-wallet ONCHAINID binding, conflict protection,
/// per-identity tier cap enforcement, and post-unlink cancel/refund behavior on real contracts.
contract LinkedWalletsOnchainTest is OfferingBase {
    address aliceWallet2 = address(0xA2);

    function setUp() public {
        _deployOffering();
        _fund(aliceWallet2);
    }

    function test_linkTwoWalletsAndUnlinkSecondaryKeepsPrimaryVerified() public {
        address aliceId = idRegistry.identity(alice);
        assertTrue(aliceId != address(0));

        vm.prank(compliance);
        idRegistry.registerIdentity(aliceWallet2, aliceId, ClaimTopics.VIETNAM);

        assertTrue(idRegistry.isVerified(aliceWallet2));
        assertEq(idRegistry.identity(aliceWallet2), aliceId);
        assertEq(idRegistry.investorTier(aliceWallet2), 1);
        assertFalse(idRegistry.isForeign(aliceWallet2));

        // Unlinking secondary wallet clears only aliceWallet2; primary alice stays verified.
        vm.prank(compliance);
        idRegistry.deleteIdentity(aliceWallet2);

        assertFalse(idRegistry.isVerified(aliceWallet2));
        assertFalse(idRegistry.contains(aliceWallet2));
        assertEq(idRegistry.identity(aliceWallet2), address(0));

        assertTrue(idRegistry.isVerified(alice));
        assertEq(idRegistry.identity(alice), aliceId);
        assertEq(idRegistry.investorTier(alice), 1);
    }

    function test_cannotLinkWalletAlreadyBoundToAnotherIdentity() public {
        address aliceId = idRegistry.identity(alice);
        address bobId = idRegistry.identity(bob);

        vm.prank(compliance);
        idRegistry.registerIdentity(aliceWallet2, aliceId, ClaimTopics.VIETNAM);

        vm.prank(compliance);
        vm.expectRevert(ClaimIdentityRegistry.AlreadyRegistered.selector);
        idRegistry.registerIdentity(aliceWallet2, bobId, ClaimTopics.VIETNAM);
    }

    function test_unlinkedWalletBlockedFromSubscribingButCanCancelAndReleaseIdentityLimit() public {
        uint256 id = _openDefault();
        address aliceId = idRegistry.identity(alice);

        vm.prank(compliance);
        idRegistry.registerIdentity(aliceWallet2, aliceId, ClaimTopics.VIETNAM);

        // Alice buys 150 from primary, then secondary cannot exceed tier1Max (200)
        _buy(alice, id, 150);
        vm.prank(aliceWallet2);
        vm.expectRevert(OfferingEscrow.TierLimitExceeded.selector);
        escrow.subscribe(id, 51 * U);

        // Secondary buys the remaining 50 -> hits tier1Max (200)
        _buy(aliceWallet2, id, 50);
        assertEq(escrow.identitySubscribed(id, aliceId), 200 * U);

        // Compliance unlinks aliceWallet2
        vm.prank(compliance);
        idRegistry.deleteIdentity(aliceWallet2);

        // Primary wallet still blocked by identitySubscribed == 200
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.TierLimitExceeded.selector);
        escrow.subscribe(id, 2 * U);

        // Unlinked secondary wallet blocked from subscribing (NotVerified)
        vm.prank(aliceWallet2);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotVerified.selector, aliceWallet2));
        escrow.subscribe(id, 2 * U);

        // Unlinked secondary wallet CAN still cancelSubscription, get full mUSDC refund,
        // and release its 50-token share from identitySubscribed!
        uint256 usdcBefore = usdc.balanceOf(aliceWallet2);
        vm.prank(aliceWallet2);
        escrow.cancelSubscription(id);
        assertEq(usdc.balanceOf(aliceWallet2), usdcBefore + 50 * 50e6);
        assertEq(escrow.identitySubscribed(id, aliceId), 150 * U);

        // Primary wallet can now subscribe the freed 50 tokens
        _buy(alice, id, 50);
        assertEq(escrow.identitySubscribed(id, aliceId), 200 * U);
    }

    function test_unlinkedWalletCanClaimRefundAfterOfferingFails() public {
        OfferingEscrow.Terms memory t = _terms();
        uint256 id = _create(t);
        vm.warp(t.opensAt);

        address aliceId = idRegistry.identity(alice);
        vm.prank(compliance);
        idRegistry.registerIdentity(aliceWallet2, aliceId, ClaimTopics.VIETNAM);

        _buy(aliceWallet2, id, 50);
        uint256 usdcAfterBuy = usdc.balanceOf(aliceWallet2);

        // Unlink secondary wallet before offering closes below softCap
        vm.prank(compliance);
        idRegistry.deleteIdentity(aliceWallet2);

        vm.warp(t.closesAt);
        escrow.finalize(id);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Failed));

        // Unlinked secondary wallet can claim its full refund on-chain
        vm.prank(aliceWallet2);
        escrow.claimRefund(id);
        assertEq(usdc.balanceOf(aliceWallet2), usdcAfterBuy + 50 * 50e6);
    }
}
