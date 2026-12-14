// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";
import {RedemptionVault} from "../src/RedemptionVault.sol";

contract RedemptionVaultTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    RedemptionVault vault;
    PropertyRecord record;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address governance = address(0x607);
    address spv = address(0x5B7);
    address alice = address(0xA11CE);
    address bob = address(0xB0B);
    address stranger = address(0xD00);

    uint256 constant PRICE = 50e6; // 50 mUSDC per whole token
    uint256 constant UNIT = 1e18;

    function setUp() public {
        vm.warp(1_800_000_000);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        vault = new RedemptionVault(address(usdc), admin);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can ho Q1", "CHQ1", "ipfs://chq1"));

        record = new PropertyRecord(address(token), governance);

        vm.prank(admin);
        vault.registerPropertyRecord(address(token), address(record));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(alice);
        registry.addToWhitelist(bob);
        registry.addToWhitelist(address(vault));
        vm.stopPrank();

        bytes32 burner = token.BURNER_ROLE();
        vm.prank(admin);
        token.grantRole(burner, address(vault));

        vm.startPrank(issuer);
        token.mint(alice, 60 ether);
        token.mint(bob, 40 ether);
        usdc.faucet(1_000_000e6);
        usdc.approve(address(vault), type(uint256).max);
        vm.stopPrank();

        vm.prank(alice);
        token.approve(address(vault), type(uint256).max);
        vm.prank(bob);
        token.approve(address(vault), type(uint256).max);
    }

    function _createBuyback(uint256 maxAmount, uint64 start, uint64 end) internal returns (uint256 id) {
        vm.prank(issuer);
        id = vault.createBuyback(address(token), PRICE, maxAmount, start, end);
    }

    function _fundFull(uint256 id, uint256 maxAmount) internal {
        uint256 need = vault.quote(maxAmount, PRICE);
        vm.startPrank(issuer);
        vault.fundBuyback(id, need);
        vm.stopPrank();
    }

    function _openAndFundLiquidation(uint256 proceeds) internal {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 30 days));
        vm.prank(issuer);
        vault.fundLiquidation(address(token), proceeds);
    }

    // ------------------------------------------------------------------ burn gate

    function test_onlyBurnerRoleCanBurn() public {
        vm.expectRevert();
        vm.prank(issuer);
        token.burnFromVault(alice, 1 ether);

        vm.prank(address(vault));
        token.burnFromVault(alice, 1 ether);
        assertEq(token.balanceOf(alice), 59 ether);
        assertEq(token.totalSupply(), 99 ether);
    }

    function test_noPublicManualBurn() public {
        (bool ok,) = address(token).call(abi.encodeWithSignature("burn(uint256)", 1 ether));
        assertFalse(ok);
        (ok,) = address(token).call(abi.encodeWithSignature("burn(address,uint256)", alice, 1 ether));
        assertFalse(ok);
    }

    function test_redeemWorksWhilePaused() public {
        _openAndFundLiquidation(1_000_000e6);

        vm.prank(admin);
        token.pause();

        vm.prank(alice);
        vm.expectRevert();
        token.transfer(bob, 1 ether);

        uint256 before = usdc.balanceOf(alice);
        vm.prank(alice);
        vault.redeem(address(token), 60 ether);
        assertEq(token.balanceOf(alice), 0);
        assertEq(usdc.balanceOf(alice), before + 600_000e6);
    }

    // ------------------------------------------------------------------ buyback

    function test_createBuybackEmitsAndStores() public {
        uint64 start = uint64(block.timestamp + 1 days);
        uint64 end = uint64(block.timestamp + 8 days);

        vm.expectEmit(true, true, true, true, address(vault));
        emit RedemptionVault.BuybackCreated(1, address(token), issuer, PRICE, 50 ether, start, end);

        uint256 id = _createBuyback(50 ether, start, end);
        assertEq(id, 1);
        assertEq(vault.activeBuybacks(address(token)), 1);
        _assertBuybackCreated(id, start, end);
    }

    function _assertBuybackCreated(uint256 id, uint64 start, uint64 end) internal view {
        (address asset, address issuer_,,, uint256 funded,,,,,,,) = vault.buybacks(id);
        assertEq(asset, address(token));
        assertEq(issuer_, issuer);
        assertEq(funded, 0);

        (,, uint256 price, uint256 maxAmount,,,, uint256 ratio, uint64 start_, uint64 end_, bool finalized, bool reclaimed)
        = vault.buybacks(id);
        assertEq(price, PRICE);
        assertEq(maxAmount, 50 ether);
        assertEq(ratio, 0);
        assertEq(start_, start);
        assertEq(end_, end);
        assertFalse(finalized);
        assertFalse(reclaimed);
    }

    function test_strangerCannotCreateBuyback() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.NotIssuer.selector, stranger, address(token)));
        vault.createBuyback(address(token), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
    }

    function test_createBuybackRejectsZeroAsset() public {
        vm.prank(issuer);
        vm.expectRevert(RedemptionVault.InvalidParams.selector);
        vault.createBuyback(address(0), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
    }

    function test_tenderRequiresFullFunding() public {
        uint64 start = uint64(block.timestamp);
        uint64 end = uint64(block.timestamp + 7 days);
        uint256 id = _createBuyback(50 ether, start, end);

        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackNotFunded.selector, id));
        vault.tender(id, 10 ether);

        uint256 almost = vault.quote(50 ether, PRICE) - 1;
        vm.prank(issuer);
        vault.fundBuyback(id, almost);

        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackNotFunded.selector, id));
        vault.tender(id, 10 ether);

        vm.prank(issuer);
        vault.fundBuyback(id, 1);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.Tendered(id, alice, 10 ether);
        vm.prank(alice);
        vault.tender(id, 10 ether);

        assertEq(token.balanceOf(address(vault)), 10 ether);
        assertEq(vault.tendered(id, alice), 10 ether);
        assertEq(vault.buybackTokensInVault(address(token)), 10 ether);
    }

    function test_fundBuybackClosedAfterEnd() public {
        uint256 id = _createBuyback(10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        vm.warp(block.timestamp + 2 days);
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackFundingClosed.selector, id));
        vault.fundBuyback(id, 1);
    }

    function test_oversubscribedProRataClaim() public {
        uint256 id = _createBuyback(50 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 50 ether);

        vm.prank(alice);
        vault.tender(id, 60 ether);
        vm.prank(bob);
        vault.tender(id, 40 ether);

        vm.warp(block.timestamp + 2 days);

        vm.expectEmit(true, false, false, true, address(vault));
        emit RedemptionVault.BuybackFinalized(id, 100 ether, 5e17);
        vault.finalizeBuyback(id);
        assertEq(vault.activeBuybacks(address(token)), 0);

        uint256 aliceUsdcBefore = usdc.balanceOf(alice);
        uint256 aliceAccepted = 30 ether;
        uint256 alicePay = vault.quoteFloor(aliceAccepted, PRICE);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.TokensBurned(address(token), aliceAccepted, id);
        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.BuybackClaimed(id, alice, aliceAccepted, alicePay, 30 ether);

        vm.prank(alice);
        vault.claimBuyback(id);

        assertEq(token.balanceOf(alice), 30 ether);
        assertEq(usdc.balanceOf(alice), aliceUsdcBefore + alicePay);
        assertEq(token.totalSupply(), 70 ether);
        assertEq(vault.buybackTokensInVault(address(token)), 40 ether);

        vm.prank(bob);
        vault.claimBuyback(id);
        assertEq(token.balanceOf(bob), 20 ether);
        assertEq(token.totalSupply(), 50 ether);
        assertEq(vault.buybackTokensInVault(address(token)), 0);
    }

    function test_unevenRatioReturnsWholeTokens() public {
        // max 50 / tender 60 → ratio not 0.5; accepted floored to whole tokens.
        uint256 id = _createBuyback(50 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 50 ether);
        vm.prank(alice);
        vault.tender(id, 60 ether);

        vm.warp(block.timestamp + 2 days);
        vault.finalizeBuyback(id);

        // 50/60 * 60 floors to 49 whole tokens (dust 0.999... stays with returned).
        uint256 ratio = MathMulDiv(50 ether, UNIT, 60 ether);
        uint256 rawAccepted = MathMulDiv(60 ether, ratio, UNIT);
        uint256 accepted = (rawAccepted / UNIT) * UNIT;
        assertEq(accepted, 49 ether);

        vm.prank(alice);
        vault.claimBuyback(id);
        assertEq(token.balanceOf(alice), 11 ether);
        assertEq(token.balanceOf(alice) % UNIT, 0);

        // Returned whole tokens can be tendered again.
        uint256 id2 = _createBuyback(10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id2, 10 ether);
        vm.prank(alice);
        vault.tender(id2, 10 ether);
        assertEq(vault.tendered(id2, alice), 10 ether);
    }

    function test_undersubscribedReclaimSurplus() public {
        uint256 id = _createBuyback(80 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        uint256 funded = vault.quote(80 ether, PRICE);
        _fundFull(id, 80 ether);

        vm.prank(alice);
        vault.tender(id, 20 ether);

        vm.warp(block.timestamp + 2 days);
        vault.finalizeBuyback(id);

        uint256 pay = vault.quoteFloor(20 ether, PRICE);
        vm.prank(alice);
        vault.claimBuyback(id);
        assertEq(usdc.balanceOf(alice), pay);

        uint256 issuerBefore = usdc.balanceOf(issuer);
        uint256 surplus = funded - pay;
        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.BuybackSurplusReclaimed(id, issuer, surplus);
        vault.reclaimBuybackSurplus(id);
        assertEq(usdc.balanceOf(issuer), issuerBefore + surplus);

        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.SurplusAlreadyReclaimed.selector, id));
        vault.reclaimBuybackSurplus(id);
    }

    function test_cannotFinalizeBeforeEnd() public {
        uint256 id = _createBuyback(10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 10 ether);
        vm.prank(alice);
        vault.tender(id, 5 ether);

        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackWindowOpen.selector, id));
        vault.finalizeBuyback(id);
    }

    function test_cannotClaimTwice() public {
        uint256 id = _createBuyback(50 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 50 ether);
        vm.prank(alice);
        vault.tender(id, 10 ether);
        vm.warp(block.timestamp + 2 days);
        vault.finalizeBuyback(id);
        vm.prank(alice);
        vault.claimBuyback(id);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.AlreadyClaimed.selector, id, alice));
        vault.claimBuyback(id);
    }

    // ------------------------------------------------------------------ liquidation / record trust

    function test_openLiquidationRequiresSoldAndRegistered() public {
        uint64 deadline = uint64(block.timestamp + 30 days);

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.PropertyNotSold.selector, address(record)));
        vault.openLiquidation(address(token), address(record), spv, deadline);

        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "da ky HD");

        vm.expectEmit(true, true, true, true, address(vault));
        emit RedemptionVault.LiquidationOpened(address(token), address(record), spv, 100 ether, deadline);

        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, deadline);
    }

    function test_openLiquidationRejectsFakeRecord() public {
        PropertyRecord fake = new PropertyRecord(address(token), issuer);
        vm.prank(issuer);
        fake.setStatus(PropertyRecord.Status.Sold, "fake");

        vm.prank(issuer);
        vm.expectRevert(
            abi.encodeWithSelector(RedemptionVault.UntrustedPropertyRecord.selector, address(token), address(fake))
        );
        vault.openLiquidation(address(token), address(fake), spv, uint64(block.timestamp + 1 days));
    }

    function test_strangerCannotRegisterRecord() public {
        AssetToken t2;
        vm.prank(issuer);
        t2 = AssetToken(factory.createAsset("Other", "OTH", "ipfs://oth"));
        PropertyRecord r2 = new PropertyRecord(address(t2), governance);

        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.NotRecordRegistrar.selector, stranger, address(t2)));
        vault.registerPropertyRecord(address(t2), address(r2));
    }

    function test_redeemUsesSupplySnapshot() public {
        _openAndFundLiquidation(1_000_000e6);

        uint256 alicePay = 600_000e6;
        uint256 before = usdc.balanceOf(alice);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.TokensBurned(address(token), 60 ether, 0);
        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.Redeemed(address(token), alice, 60 ether, alicePay);

        vm.prank(alice);
        vault.redeem(address(token), 60 ether);

        assertEq(usdc.balanceOf(alice), before + alicePay);
        assertEq(token.balanceOf(alice), 0);
        assertEq(token.totalSupply(), 40 ether);

        vm.prank(bob);
        vault.redeem(address(token), 40 ether);
        assertEq(usdc.balanceOf(bob), 400_000e6);
        assertEq(token.totalSupply(), 0);
    }

    function test_fundLiquidationOnlyIssuerAndLocksAfterRedeem() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 30 days));

        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.NotIssuer.selector, stranger, address(token)));
        vault.fundLiquidation(address(token), 1e6);

        vm.prank(issuer);
        vault.fundLiquidation(address(token), 100_000e6);

        vm.prank(alice);
        vault.redeem(address(token), 10 ether);

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationFundingLocked.selector, address(token)));
        vault.fundLiquidation(address(token), 1e6);
    }

    function test_redeemRejectsZeroPayout() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 30 days));
        // 1 wei proceeds → 1 token redeem floors to 0 payout
        vm.prank(issuer);
        vault.fundLiquidation(address(token), 1);

        vm.prank(alice);
        vm.expectRevert(RedemptionVault.ZeroPayout.selector);
        vault.redeem(address(token), 1 ether);
    }

    function test_sweepAfterDeadlineToSpv() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 7 days));
        vm.prank(issuer);
        vault.fundLiquidation(address(token), 500_000e6);

        vm.prank(alice);
        vault.redeem(address(token), 30 ether);
        uint256 paid = 150_000e6;
        uint256 leftover = 500_000e6 - paid;

        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationStillOpen.selector, address(token)));
        vault.sweepLiquidation(address(token));

        vm.warp(block.timestamp + 8 days);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.LiquidationSwept(address(token), spv, leftover);
        vault.sweepLiquidation(address(token));

        assertEq(usdc.balanceOf(spv), leftover);
    }

    function test_cannotRedeemAfterDeadline() public {
        _openAndFundLiquidation(100_000e6);
        // reopen with short deadline — already opened above with 30 days; warp past it
        vm.warp(block.timestamp + 31 days);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationClosed.selector, address(token)));
        vault.redeem(address(token), 1 ether);
    }

    function test_openLiquidationBlockedWhileBuybackOpen() public {
        uint256 id = _createBuyback(10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 10 ether);
        vm.prank(alice);
        vault.tender(id, 10 ether);

        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackStillOpen.selector, address(token)));
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 1 days));
    }

    function test_createBuybackBlockedAfterLiquidation() public {
        _openAndFundLiquidation(100_000e6);
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationExists.selector, address(token)));
        vault.createBuyback(address(token), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
    }

    function test_fundsSeparatedAcrossTwoBuybacks() public {
        AssetToken tokenB;
        vm.prank(issuer);
        tokenB = AssetToken(factory.createAsset("Can ho Q2", "CHQ2", "ipfs://chq2"));

        bytes32 burner = tokenB.BURNER_ROLE();
        vm.prank(admin);
        tokenB.grantRole(burner, address(vault));

        vm.startPrank(issuer);
        tokenB.mint(alice, 20 ether);
        uint256 idA = vault.createBuyback(address(token), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        uint256 idB = vault.createBuyback(address(tokenB), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        uint256 fundA = vault.quote(10 ether, PRICE);
        uint256 fundB = vault.quote(10 ether, PRICE);
        vault.fundBuyback(idA, fundA);
        vault.fundBuyback(idB, fundB);
        vm.stopPrank();

        vm.prank(alice);
        tokenB.approve(address(vault), type(uint256).max);
        vm.prank(alice);
        vault.tender(idA, 10 ether);
        vm.prank(alice);
        vault.tender(idB, 10 ether);

        vm.warp(block.timestamp + 2 days);
        vault.finalizeBuyback(idA);
        vault.finalizeBuyback(idB);
        vm.prank(alice);
        vault.claimBuyback(idA);

        (,,,, uint256 fundedA, uint256 paidA,,,,,,) = vault.buybacks(idA);
        (,,,, uint256 fundedB, uint256 paidB,,,,,,) = vault.buybacks(idB);
        assertEq(fundedA, fundA);
        assertEq(fundedB, fundB);
        assertEq(paidB, 0);
        assertEq(usdc.balanceOf(address(vault)), (fundedA - paidA) + fundedB);
    }

    // local mulDiv for assertions (mirrors OZ Floor)
    function MathMulDiv(uint256 a, uint256 b, uint256 c) internal pure returns (uint256) {
        return (a * b) / c;
    }
}
