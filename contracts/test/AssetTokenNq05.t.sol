// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {OfferingBase} from "./OfferingBase.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {Marketplace} from "../src/Marketplace.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Identity} from "../src/onchainid/Identity.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";

/// @dev Exposes _burn so the burn path of _update can be tested with foreignOnly.
contract Nq05BurnableAssetToken is AssetToken {
    constructor(address admin, address issuer, address registry)
        AssetToken("Burnable NQ05", "BNQ", admin, issuer, registry, "ipfs://bnq", bytes32(0), address(0))
    {}

    function burn(address from, uint256 amount) external {
        _burn(from, amount);
    }
}

contract AssetTokenNq05Test is OfferingBase {
    address john = address(0x840); // US, tier 2

    function setUp() public {
        _deployOffering();
        _onboard(john, 2, 840);
        _fund(john);
    }

    function _settleDomesticAndForeign(uint256 aliceAmt, uint256 kimAmt) internal returns (uint256 id) {
        vm.prank(compliance);
        token.setComplianceRules(10_000, 50, 0);

        OfferingEscrow.Terms memory t = _terms();
        t.softCap = 100 * U;
        t.retainedAmount = 0;
        t.retainedReceiver = address(0);
        id = _create(t);
        vm.warp(t.opensAt);
        if (aliceAmt > 0) _buy(alice, id, aliceAmt);
        if (kimAmt > 0) _buy(kim, id, kimAmt);
        vm.warp(t.closesAt);
        escrow.finalize(id);
        escrow.settle(id, 50);
    }

    function _assertForeignHeldExact() internal view {
        address[5] memory holders = [owner, alice, bob, kim, john];
        uint256 expected;
        for (uint256 i = 0; i < holders.length; i++) {
            if (idRegistry.isForeign(holders[i])) {
                expected += token.balanceOf(holders[i]);
            }
        }
        assertEq(token.foreignHeld(), expected, "foreignHeld mismatch");
    }

    function test_foreignOnlyDefaultsFalseAndTransfersUnchanged() public {
        assertFalse(token.foreignOnly());
        _settleDomesticAndForeign(50, 100);

        vm.prank(kim);
        assertTrue(token.transfer(alice, 10 * U));
        assertEq(token.balanceOf(alice), 60 * U);
        _assertForeignHeldExact();
    }

    function test_onlyComplianceCanSetForeignOnlyAndEmitsEvent() public {
        address[5] memory unauthorized = [admin, issuer, alice, kim, stranger];
        for (uint256 i = 0; i < unauthorized.length; i++) {
            vm.prank(unauthorized[i]);
            vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, unauthorized[i]));
            token.setForeignOnly(true);
        }

        vm.expectEmit(address(token));
        emit AssetToken.ForeignOnlyUpdated(true);
        vm.prank(compliance);
        token.setForeignOnly(true);
        assertTrue(token.foreignOnly());

        vm.expectEmit(address(token));
        emit AssetToken.ForeignOnlyUpdated(false);
        vm.prank(compliance);
        token.setForeignOnly(false);
        assertFalse(token.foreignOnly());

        // MINTER_ROLE (OfferingEscrow) may turn it on for an NQ05 offering, but never off.
        vm.expectEmit(address(token));
        emit AssetToken.ForeignOnlyUpdated(true);
        vm.prank(address(escrow));
        token.setForeignOnly(true);
        assertTrue(token.foreignOnly());

        vm.prank(address(escrow));
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, address(escrow)));
        token.setForeignOnly(false);
    }

    function test_foreignOnlyBlocksP2pToDomesticAndAllowsForeign() public {
        _settleDomesticAndForeign(50, 100);

        vm.prank(compliance);
        token.setForeignOnly(true);

        // Direct transfer to domestic reverts.
        vm.prank(kim);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, alice));
        token.transfer(alice, 10 * U);

        // transferFrom to domestic also reverts.
        vm.prank(kim);
        token.approve(john, 10 * U);
        vm.prank(john);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, bob));
        token.transferFrom(kim, bob, 10 * U);

        // Foreign-to-foreign succeeds.
        vm.prank(kim);
        assertTrue(token.transfer(john, 25 * U));
        assertEq(token.balanceOf(john), 25 * U);
        _assertForeignHeldExact();

        // Domestic exit to foreign succeeds and raises foreignHeld.
        vm.prank(alice);
        assertTrue(token.transfer(kim, 20 * U));
        assertEq(token.balanceOf(alice), 30 * U);
        assertEq(token.balanceOf(kim), 95 * U);
        _assertForeignHeldExact();
    }

    function test_foreignOnlyTurnedOffRestoresDomesticTransfers() public {
        _settleDomesticAndForeign(50, 100);

        vm.prank(compliance);
        token.setForeignOnly(true);

        vm.prank(kim);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, alice));
        token.transfer(alice, 10 * U);

        vm.prank(compliance);
        token.setForeignOnly(false);

        vm.prank(kim);
        assertTrue(token.transfer(alice, 10 * U));
        assertEq(token.balanceOf(alice), 60 * U);
        _assertForeignHeldExact();
    }

    function test_foreignOnlyBlocksExpiredOrRemovedResidencyClaim() public {
        _settleDomesticAndForeign(50, 100);

        // Re-issue john's RESIDENCY claim with a shorter expiry (30 days) while KYC remains valid for 365 days.
        Identity johnId = Identity(idRegistry.identity(john));
        bytes32 resClaimId = keccak256(abi.encode(address(claimIssuer), ClaimTopics.RESIDENCY));
        vm.prank(compliance);
        johnId.removeClaim(resClaimId);

        vm.prank(compliance);
        token.setForeignOnly(true);

        // Without RESIDENCY claim, john is verified (KYC present) but not foreign -> blocked.
        assertTrue(idRegistry.isVerified(john));
        assertFalse(idRegistry.isForeign(john));
        vm.prank(kim);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, john));
        token.transfer(john, 10 * U);

        // Add short-lived foreign RESIDENCY claim (30 days): works now, reverts after expiry.
        _addClaim(johnId, ClaimTopics.RESIDENCY, 840, uint64(block.timestamp + 30 days));
        assertTrue(idRegistry.isForeign(john));
        vm.prank(kim);
        assertTrue(token.transfer(john, 15 * U));
        _assertForeignHeldExact();

        vm.warp(block.timestamp + 30 days);
        assertTrue(idRegistry.isVerified(john));
        assertFalse(idRegistry.isForeign(john));

        vm.prank(kim);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, john));
        token.transfer(john, 5 * U);

        token.syncForeignStatus(john);
        _assertForeignHeldExact();
    }

    function test_foreignOnlyBlocksForcedTransferToDomesticAllowsForeign() public {
        _settleDomesticAndForeign(50, 100);

        vm.prank(compliance);
        token.setForeignOnly(true);

        // Forced transfer to domestic is blocked while NQ05 is active.
        vm.prank(compliance);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, alice));
        token.forcedTransfer(kim, alice, 10 * U);

        // Forced transfer to a foreign receiver still works even when paused and receiver is frozen.
        vm.prank(admin);
        token.pause();
        vm.prank(compliance);
        token.setFrozen(john, true);

        vm.prank(compliance);
        token.forcedTransfer(kim, john, 20 * U);
        assertEq(token.balanceOf(john), 20 * U);
        _assertForeignHeldExact();

        vm.prank(admin);
        token.unpause();

        // Turning off NQ05 restores forcedTransfer to domestic.
        vm.prank(compliance);
        token.setForeignOnly(false);
        vm.prank(compliance);
        token.forcedTransfer(kim, alice, 10 * U);
        assertEq(token.balanceOf(alice), 60 * U);
        _assertForeignHeldExact();
    }

    function test_offeringEscrowAutoEnablesForeignOnlyAndBlocksPostOfferingTransfer() public {
        vm.prank(compliance);
        token.setComplianceRules(10_000, 50, 0);

        OfferingEscrow.Terms memory t = _terms();
        t.foreignOnly = true;
        t.softCap = 100 * U;
        t.retainedAmount = 0;
        t.retainedReceiver = address(0);

        uint256 id = _create(t);
        assertTrue(token.foreignOnly(), "OfferingEscrow enables foreignOnly on createOffering");

        vm.warp(t.opensAt);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(OfferingEscrow.NotForeignResident.selector, alice));
        escrow.subscribe(id, 10 * U);

        _buy(kim, id, 200);
        vm.warp(t.closesAt);
        escrow.finalize(id);
        escrow.settle(id, 50);

        assertEq(token.balanceOf(kim), 200 * U);
        assertEq(token.foreignHeld(), token.totalSupply());

        // Post-offering transfer to domestic is blocked on-chain.
        vm.prank(kim);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, alice));
        token.transfer(alice, 10 * U);

        // Foreign-to-foreign transfer works.
        vm.prank(kim);
        assertTrue(token.transfer(john, 50 * U));
        assertEq(token.balanceOf(john), 50 * U);
        assertEq(token.foreignHeld(), token.totalSupply());
    }

    function test_foreignHeldInvariantAcrossNq05Lifecycle() public {
        _settleDomesticAndForeign(60, 120);
        _assertForeignHeldExact();

        vm.prank(compliance);
        token.setForeignOnly(true);
        _assertForeignHeldExact();

        // Foreign -> foreign
        vm.prank(kim);
        assertTrue(token.transfer(john, 30 * U));
        _assertForeignHeldExact();

        // Domestic -> foreign
        vm.prank(alice);
        assertTrue(token.transfer(john, 25 * U));
        _assertForeignHeldExact();

        // Forced transfer foreign -> foreign
        vm.prank(compliance);
        token.forcedTransfer(john, kim, 10 * U);
        _assertForeignHeldExact();

        // Toggle off, foreign -> domestic, toggle back on
        vm.prank(compliance);
        token.setForeignOnly(false);
        vm.prank(kim);
        assertTrue(token.transfer(bob, 15 * U));
        _assertForeignHeldExact();

        vm.prank(compliance);
        token.setForeignOnly(true);
        _assertForeignHeldExact();
    }
}

contract AssetTokenNq05MarketplaceAndMintBurnTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    Marketplace market;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address vn1 = address(0xA1);
    address vn2 = address(0xA2);
    address foreignA = address(0xF1);
    address foreignB = address(0xF2);

    uint256 constant PRICE = 50e6;

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        market = new Marketplace(address(usdc), address(registry), admin, admin, 0);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("NQ05 Tower", "NQ5", "ipfs://nq5"));

        vm.startPrank(compliance);
        registry.registerInvestor(issuer, false);
        registry.registerInvestor(vn1, false);
        registry.registerInvestor(vn2, false);
        registry.registerInvestor(foreignA, true);
        registry.registerInvestor(foreignB, true);
        registry.registerInvestor(address(market), false);
        token.setComplianceRules(10_000, 50, 0);
        vm.stopPrank();

        vm.startPrank(issuer);
        token.mint(vn1, 200 ether);
        token.mint(foreignA, 200 ether);
        vm.stopPrank();

        address[4] memory actors = [vn1, vn2, foreignA, foreignB];
        for (uint256 i = 0; i < actors.length; i++) {
            vm.startPrank(actors[i]);
            usdc.faucet(1_000_000e6);
            usdc.approve(address(market), type(uint256).max);
            token.approve(address(market), type(uint256).max);
            vm.stopPrank();
        }
    }

    function test_foreignOnlyBlocksMarketplaceBuyByDomesticAndAllowsForeign() public {
        // Listing opened before NQ05 is turned on (marketplace currently domestic).
        vm.prank(vn1);
        uint256 idBefore = market.list(address(token), 100 ether, PRICE);

        vm.prank(compliance);
        token.setForeignOnly(true);

        // Domestic buyer cannot buy from Marketplace escrow.
        vm.prank(vn2);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, vn2));
        market.buy(idBefore, 10 ether);

        // Foreign buyer can buy from Marketplace escrow.
        vm.prank(foreignB);
        market.buy(idBefore, 40 ether);
        assertEq(token.balanceOf(foreignB), 40 ether);
        assertEq(token.foreignHeld(), 240 ether);

        // When marketplace escrow has foreign residency, foreign seller can list under NQ05 too.
        vm.prank(compliance);
        registry.setForeign(address(market), true);
        token.syncForeignStatus(address(market));

        vm.prank(foreignA);
        uint256 idWhileForeignOnly = market.list(address(token), 50 ether, PRICE);

        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, vn1));
        market.buy(idWhileForeignOnly, 10 ether);

        vm.prank(foreignB);
        market.buy(idWhileForeignOnly, 50 ether);
        assertEq(token.balanceOf(foreignB), 90 ether);
        // foreignA (150) + foreignB (90) + market escrow holding remaining 60 from idBefore (marked foreign) = 300.
        assertEq(token.foreignHeld(), 300 ether);
    }

    function test_foreignOnlyAllowsMintAndBurn() public {
        Nq05BurnableAssetToken burnable = new Nq05BurnableAssetToken(admin, issuer, address(registry));
        vm.startPrank(compliance);
        burnable.setComplianceRules(10_000, 50, 0);
        burnable.setForeignOnly(true);
        vm.stopPrank();

        // Minting works for both foreign and domestic (from == address(0) exempt).
        vm.startPrank(issuer);
        burnable.mint(foreignA, 100 ether);
        burnable.mint(vn1, 50 ether);
        vm.stopPrank();
        assertEq(burnable.foreignHeld(), 100 ether);
        assertEq(burnable.totalSupply(), 150 ether);

        // Normal transfer to domestic still reverts.
        vm.prank(foreignA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, vn1));
        burnable.transfer(vn1, 1 ether);

        // Burn works for both foreign and domestic (to == address(0) exempt) and keeps accounting exact.
        burnable.burn(foreignA, 40 ether);
        assertEq(burnable.foreignHeld(), 60 ether);
        assertEq(burnable.totalSupply(), 110 ether);

        burnable.burn(vn1, 50 ether);
        assertEq(burnable.foreignHeld(), 60 ether);
        assertEq(burnable.totalSupply(), 60 ether);
    }
}
