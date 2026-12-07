// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OfferingBase} from "./OfferingBase.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {Identity} from "../src/onchainid/Identity.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";

contract OfferingEscrowTest is OfferingBase {
    function setUp() public {
        _deployOffering();
    }

    // ------------------------------------------------------------ create

    function test_createUsesDefaultPrice() public {
        uint256 id = _create(_terms());
        OfferingEscrow.Terms memory t = escrow.terms(id);
        assertEq(t.price, 50e6);
        assertEq(escrow.DEFAULT_PRICE(), 50e6);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Active));
        assertEq(escrow.activeOffering(address(token)), id);
    }

    function test_issuerOverridesPrice() public {
        OfferingEscrow.Terms memory t = _terms();
        t.price = 75e6;
        uint256 id = _create(t);
        assertEq(escrow.terms(id).price, 75e6);
    }

    function test_createRequiresIssuerOfThatAsset() public {
        OfferingEscrow.Terms memory t = _terms();
        vm.prank(stranger);
        vm.expectRevert(OfferingEscrow.NotAssetIssuer.selector);
        escrow.createOffering(t);
    }

    function test_createRejectsLegacyAsset() public {
        vm.prank(issuer);
        address legacy = factory.createAsset("Legacy", "LG", "ipfs://lg");
        OfferingEscrow.Terms memory t = _terms();
        t.asset = legacy;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.NotOfferingAsset.selector);
        escrow.createOffering(t);
    }

    function test_createRejectsAssetOnAnotherRegistry() public {
        IdentityRegistry old = new IdentityRegistry(admin, compliance);
        AssetFactory oldFactory = new AssetFactory(admin, issuer, address(old));
        vm.prank(admin);
        oldFactory.setOfferingMinter(address(escrow));
        vm.prank(issuer);
        address other = oldFactory.createOfferingAsset("O", "O", "ipfs://o", bytes32(0), MAX_SUPPLY);
        OfferingEscrow.Terms memory t = _terms();
        t.asset = other;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.RegistryMismatch.selector);
        escrow.createOffering(t);
    }

    function test_createValidatesCaps() public {
        OfferingEscrow.Terms memory t = _terms();
        t.softCap = t.hardCap + U;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.BadCaps.selector);
        escrow.createOffering(t);

        t = _terms();
        t.retainedAmount = MAX_SUPPLY - t.hardCap + U;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.ExceedsMaxSupply.selector);
        escrow.createOffering(t);

        t = _terms();
        t.minPurchase = U + 1;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.NotWholeTokens.selector);
        escrow.createOffering(t);

        t = _terms();
        t.tier1Max = 0;
        t.tier2Max = 0;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.NoTierAllowed.selector);
        escrow.createOffering(t);

        t = _terms();
        t.feeBps = 1001;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.FeeTooHigh.selector);
        escrow.createOffering(t);
    }

    function test_noticePeriodIsFifteenDaysByDefault() public {
        assertEq(escrow.noticePeriod(), 15 days);
        OfferingEscrow.Terms memory t = _terms();
        t.opensAt = uint64(block.timestamp + 14 days);
        t.closesAt = t.opensAt + 28 days;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.NoticeTooShort.selector);
        escrow.createOffering(t);

        vm.prank(admin);
        escrow.setNoticePeriod(0);
        _create(t);
    }

    function test_closeMustBeAfterCancelWindow() public {
        OfferingEscrow.Terms memory t = _terms();
        t.closesAt = t.opensAt + 47 hours;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.BadWindow.selector);
        escrow.createOffering(t);
    }

    function test_oneActiveOfferingPerAsset() public {
        _create(_terms());
        OfferingEscrow.Terms memory t = _terms();
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.OfferingAlreadyActive.selector);
        escrow.createOffering(t);
    }

    function test_foreignOnlyNeedsFullForeignCap() public {
        OfferingEscrow.Terms memory t = _terms();
        t.foreignOnly = true;
        vm.prank(issuer);
        vm.expectRevert(OfferingEscrow.ForeignOnlyNeedsFullForeignCap.selector);
        escrow.createOffering(t);
    }

    // ------------------------------------------------------------ subscribe

    function test_subscribeOnlyInsideWindow() public {
        OfferingEscrow.Terms memory t = _terms();
        uint256 id = _create(t);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.NotOpen.selector);
        escrow.subscribe(id, 10 * U);
        vm.warp(t.closesAt);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.NotOpen.selector);
        escrow.subscribe(id, 10 * U);
    }

    function test_subscribeEscrowsMusdc() public {
        uint256 id = _openDefault();
        uint256 before = usdc.balanceOf(alice);
        uint256 accepted = _buy(alice, id, 20);
        assertEq(accepted, 20 * U);
        assertEq(usdc.balanceOf(alice), before - 1000e6);
        assertEq(usdc.balanceOf(address(escrow)), 1000e6);
        (uint256 amount, uint256 paid, OfferingEscrow.PositionState st) = escrow.positionOf(id, alice);
        assertEq(amount, 20 * U);
        assertEq(paid, 1000e6);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.Escrowed));
        assertEq(escrow.sold(id), 20 * U);
        assertEq(token.totalSupply(), 0, "nothing minted before close");
    }

    function test_unverifiedBuyerRejected() public {
        uint256 id = _openDefault();
        _fund(stranger);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotVerified.selector, stranger));
        escrow.subscribe(id, 10 * U);
    }

    function test_expiredKycRejected() public {
        OfferingEscrow.Terms memory t = _terms();
        t.opensAt = uint64(block.timestamp + 360 days);
        t.closesAt = t.opensAt + 30 days;
        uint256 id = _create(t);
        vm.warp(block.timestamp + 366 days);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotVerified.selector, alice));
        escrow.subscribe(id, 10 * U);
    }

    function test_frozenBuyerRejected() public {
        uint256 id = _openDefault();
        vm.prank(compliance);
        token.setFrozen(alice, true);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.BuyerFrozen.selector, alice));
        escrow.subscribe(id, 10 * U);
    }

    function test_wholeTokensOnly() public {
        uint256 id = _openDefault();
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.NotWholeTokens.selector);
        escrow.subscribe(id, U / 2);
    }

    function test_minimumPurchase() public {
        uint256 id = _openDefault();
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.BelowMinimum.selector);
        escrow.subscribe(id, U);
    }

    function test_tierLimit() public {
        uint256 id = _openDefault();
        _buy(alice, id, 150);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.TierLimitExceeded.selector);
        escrow.subscribe(id, 51 * U);
        _buy(alice, id, 50);
    }

    function test_tierWithoutAllowanceRejected() public {
        OfferingEscrow.Terms memory t = _terms();
        t.tier1Max = 0; // chỉ NĐT chuyên nghiệp
        uint256 id = _create(t);
        vm.warp(t.opensAt);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.TierNotAllowed.selector);
        escrow.subscribe(id, 10 * U);
    }

    function test_tierLimitIsPerIdentityNotPerWallet() public {
        uint256 id = _openDefault();
        address aliceWallet2 = address(0xA2);
        address idOfAlice = idRegistry.identity(alice);
        vm.prank(compliance);
        idRegistry.registerIdentity(aliceWallet2, idOfAlice, ClaimTopics.VIETNAM);
        _fund(aliceWallet2);
        _buy(alice, id, 150);
        vm.prank(aliceWallet2);
        vm.expectRevert(OfferingEscrow.TierLimitExceeded.selector);
        escrow.subscribe(id, 60 * U);
    }

    function test_lastBuyerOnlyGetsRemainderAndPaysForIt() public {
        uint256 id = _openDefault();
        _buy(bob, id, 2000);
        uint256 before = usdc.balanceOf(carol);
        uint256 accepted = _buy(carol, id, 1000);
        assertEq(accepted, 688 * U);
        assertEq(usdc.balanceOf(carol), before - 688 * 50e6);
        assertEq(escrow.sold(id), 2688 * U);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.SoldOut.selector);
        escrow.subscribe(id, 10 * U);
    }

    function test_remainderBelowMinimumIsAccepted() public {
        uint256 id = _openDefault();
        _buy(bob, id, 2000);
        _buy(carol, id, 687);
        uint256 accepted = _buy(alice, id, 5);
        assertEq(accepted, U, "1 token left, below the 2-token minimum, still sold");
    }

    function test_foreignCapCountedAgainstSoftCapSupply() public {
        uint256 id = _openDefault();
        // 30 % x (672 retained + 1600 soft cap) = 681,6 tokens for foreign buyers.
        vm.prank(kim);
        vm.expectRevert(OfferingEscrow.ForeignCapExceeded.selector);
        escrow.subscribe(id, 682 * U);
        _buy(kim, id, 681);
        assertEq(escrow.foreignSold(id), 681 * U);
    }

    function test_nq05ForeignOnlyMode() public {
        vm.prank(compliance);
        token.setComplianceRules(10_000, 50, 0);
        OfferingEscrow.Terms memory t = _terms();
        t.foreignOnly = true;
        t.retainedAmount = 0;
        t.retainedReceiver = address(0);
        uint256 id = _create(t);
        vm.warp(t.opensAt);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotForeignResident.selector, alice));
        escrow.subscribe(id, 10 * U);
        _buy(kim, id, 1800);
        assertEq(escrow.sold(id), 1800 * U);
    }

    function test_maxHoldersLimitsInvestorCount() public {
        vm.prank(compliance);
        token.setComplianceRules(3000, 3, 0); // owner + 2 investors
        uint256 id = _openDefault();
        _buy(alice, id, 10);
        _buy(bob, id, 10);
        _buy(alice, id, 10); // existing investor: fine
        vm.prank(carol);
        vm.expectRevert(OfferingEscrow.TooManyInvestors.selector);
        escrow.subscribe(id, 10 * U);
    }

    // ------------------------------------------------------------ cancel / pause

    function test_investorCancelsBeforeDeadline() public {
        uint256 id = _openDefault();
        _buy(alice, id, 100);
        uint256 before = usdc.balanceOf(alice);
        vm.prank(alice);
        escrow.cancelSubscription(id);
        assertEq(usdc.balanceOf(alice), before + 5000e6);
        assertEq(escrow.sold(id), 0);
        (uint256 amount,, OfferingEscrow.PositionState st) = escrow.positionOf(id, alice);
        assertEq(amount, 0);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.None));
        _buy(alice, id, 10); // may subscribe again
    }

    function test_cancelLockedInLast48Hours() public {
        uint256 id = _openDefault();
        _buy(alice, id, 100);
        vm.warp(escrow.terms(id).closesAt - 48 hours);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.CancelWindowClosed.selector);
        escrow.cancelSubscription(id);
    }

    function test_pauseLetsEveryoneWithdraw() public {
        uint256 id = _openDefault();
        _buy(alice, id, 100);
        vm.warp(escrow.terms(id).closesAt - 1 hours);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotCompliance.selector, stranger));
        escrow.pause(id);
        vm.prank(compliance);
        escrow.pause(id);

        vm.prank(bob);
        vm.expectRevert(OfferingEscrow.NotActive.selector);
        escrow.subscribe(id, 10 * U);
        vm.expectRevert(OfferingEscrow.NotActive.selector);
        escrow.finalize(id);

        vm.prank(alice);
        escrow.cancelSubscription(id);
        assertEq(escrow.sold(id), 0);

        vm.prank(compliance);
        escrow.resume(id);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Active));
    }

    function test_issuerCancelsOfferingAndInvestorsAreRefunded() public {
        uint256 id = _openDefault();
        _buy(alice, id, 100);
        vm.prank(stranger);
        vm.expectRevert(OfferingEscrow.NotAssetIssuer.selector);
        escrow.cancelOffering(id);
        vm.prank(issuer);
        escrow.cancelOffering(id);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Cancelled));
        assertEq(escrow.activeOffering(address(token)), 0);

        uint256 before = usdc.balanceOf(alice);
        vm.prank(alice);
        escrow.claimRefund(id);
        assertEq(usdc.balanceOf(alice), before + 5000e6);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.NothingToRefund.selector);
        escrow.claimRefund(id);

        _create(_terms()); // a new offering may follow
    }

    // ------------------------------------------------------------ close

    function test_finalizeWaitsForCloseOrHardCap() public {
        uint256 id = _openDefault();
        _buy(bob, id, 2000);
        vm.expectRevert(OfferingEscrow.NotEnded.selector);
        escrow.finalize(id);
        _buy(carol, id, 688);
        escrow.finalize(id); // hard cap reached: may close early
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Succeeded));
    }

    function test_missedSoftCapRefundsEveryone() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1000);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Failed));
        assertEq(token.totalSupply(), 0, "failed offering mints nothing");
        assertEq(escrow.activeOffering(address(token)), 0);

        vm.prank(alice);
        escrow.claimRefund(id);
        vm.prank(bob);
        escrow.claimRefund(id);
        assertEq(usdc.balanceOf(address(escrow)), 0);
        assertEq(usdc.balanceOf(alice), 1_000_000e6);
    }

    function test_refundOnlyAfterFailure() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        vm.prank(alice);
        vm.expectRevert(OfferingEscrow.NotRefundable.selector);
        escrow.claimRefund(id);
    }

    function test_successMintsRetainedLockedAndSettlesInvestors() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1500);
        _buy(kim, id, 300);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        assertEq(uint8(escrow.status(id)), uint8(OfferingEscrow.Status.Succeeded));
        assertEq(token.balanceOf(owner), 672 * U);
        assertEq(token.lockedBalanceOf(owner), 672 * U);
        assertEq(token.lockedUntil(owner), block.timestamp + 365 days);

        uint256 processed = escrow.settle(id, 50);
        assertEq(processed, 3);
        assertTrue(escrow.isSettled(id));
        assertEq(token.balanceOf(alice), 200 * U);
        assertEq(token.balanceOf(bob), 1500 * U);
        assertEq(token.balanceOf(kim), 300 * U);
        assertEq(token.totalSupply(), 2672 * U);

        uint256 raised = 2000 * 50e6;
        uint256 fee = (raised * 150) / 10_000;
        assertEq(usdc.balanceOf(spv), raised - fee);
        assertEq(usdc.balanceOf(feeRecipient), fee);
        assertEq(usdc.balanceOf(address(escrow)), 0);
        (,, OfferingEscrow.PositionState st) = escrow.positionOf(id, alice);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.Allocated));
    }

    function test_settleInBatches() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1500);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        assertEq(escrow.settle(id, 1), 1);
        assertFalse(escrow.isSettled(id));
        assertEq(escrow.settle(id, 1), 1);
        assertTrue(escrow.isSettled(id));
        vm.expectRevert(OfferingEscrow.AlreadySettled.selector);
        escrow.settle(id, 1);
    }

    function test_settleBeforeSuccessReverts() public {
        uint256 id = _openDefault();
        vm.expectRevert(OfferingEscrow.NotSucceeded.selector);
        escrow.settle(id, 1);
    }

    function test_frozenInvestorIsHeldThenRefundedByCompliance() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1500);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        vm.prank(compliance);
        token.setFrozen(alice, true);
        escrow.settle(id, 10);

        (,, OfferingEscrow.PositionState st) = escrow.positionOf(id, alice);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.Held));
        assertEq(token.balanceOf(alice), 0);
        assertEq(usdc.balanceOf(address(escrow)), 200 * 50e6, "held money stays in escrow");

        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotCompliance.selector, stranger));
        escrow.resolveHeld(id, alice, true);

        uint256 before = usdc.balanceOf(alice);
        vm.prank(compliance);
        escrow.resolveHeld(id, alice, true);
        assertEq(usdc.balanceOf(alice), before + 200 * 50e6);
        (,, st) = escrow.positionOf(id, alice);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.Refunded));
    }

    function test_heldInvestorReleasedAfterUnfreeze() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1500);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        vm.prank(compliance);
        token.setFrozen(alice, true);
        escrow.settle(id, 10);
        uint256 spvBefore = usdc.balanceOf(spv);

        vm.startPrank(compliance);
        token.setFrozen(alice, false);
        escrow.resolveHeld(id, alice, false);
        vm.stopPrank();
        assertEq(token.balanceOf(alice), 200 * U);
        uint256 paid = 200 * 50e6;
        assertEq(usdc.balanceOf(spv), spvBefore + paid - (paid * 150) / 10_000);
        assertEq(usdc.balanceOf(address(escrow)), 0);
    }

    function test_kycExpiredBeforeSettleIsHeld() public {
        uint256 id = _openDefault();
        _buy(alice, id, 200);
        _buy(bob, id, 1500);
        vm.warp(escrow.terms(id).closesAt);
        escrow.finalize(id);
        Identity aliceId = Identity(idRegistry.identity(alice));
        bytes32 kycClaim = keccak256(abi.encode(address(claimIssuer), ClaimTopics.KYC));
        vm.prank(compliance);
        aliceId.removeClaim(kycClaim);
        escrow.settle(id, 10);
        (,, OfferingEscrow.PositionState st) = escrow.positionOf(id, alice);
        assertEq(uint8(st), uint8(OfferingEscrow.PositionState.Held));
    }

    function test_onlyEscrowMintsTheAsset() public {
        vm.prank(issuer);
        vm.expectRevert();
        token.mint(alice, U);
    }
}
