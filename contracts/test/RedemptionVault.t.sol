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
        vault = new RedemptionVault(address(usdc));

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can ho Q1", "CHQ1", "ipfs://chq1"));

        record = new PropertyRecord(address(token), governance);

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
        // There must be no free burn(address,uint256) / burn(uint256) callable by holders.
        (bool ok,) = address(token).call(abi.encodeWithSignature("burn(uint256)", 1 ether));
        assertFalse(ok);
        (ok,) = address(token).call(abi.encodeWithSignature("burn(address,uint256)", alice, 1 ether));
        assertFalse(ok);
    }

    function test_burnWorksWhilePaused() public {
        vm.prank(admin);
        token.pause();

        // Ordinary transfer blocked.
        vm.prank(alice);
        vm.expectRevert();
        token.transfer(bob, 1 ether);

        // Vault burn still allowed (liquidation / buyback settlement after trading halt).
        vm.prank(address(vault));
        token.burnFromVault(alice, 1 ether);
        assertEq(token.balanceOf(alice), 59 ether);
    }

    // ------------------------------------------------------------------ buyback

    function test_createBuybackEmitsAndStores() public {
        uint64 start = uint64(block.timestamp + 1 days);
        uint64 end = uint64(block.timestamp + 8 days);

        vm.expectEmit(true, true, true, true, address(vault));
        emit RedemptionVault.BuybackCreated(1, address(token), issuer, PRICE, 50 ether, start, end);

        uint256 id = _createBuyback(50 ether, start, end);
        assertEq(id, 1);

        (
            address asset,
            address issuer_,
            uint256 price,
            uint256 maxAmount,
            uint256 funded,
            uint256 paidOut,
            uint256 totalTendered,
            uint256 acceptedRatioX18,
            uint64 start_,
            uint64 end_,
            bool finalized
        ) = vault.buybacks(id);
        assertEq(asset, address(token));
        assertEq(issuer_, issuer);
        assertEq(price, PRICE);
        assertEq(maxAmount, 50 ether);
        assertEq(funded, 0);
        assertEq(paidOut, 0);
        assertEq(totalTendered, 0);
        assertEq(acceptedRatioX18, 0);
        assertEq(start_, start);
        assertEq(end_, end);
        assertFalse(finalized);
    }

    function test_strangerCannotCreateBuyback() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.NotIssuer.selector, stranger, address(token)));
        vault.createBuyback(address(token), PRICE, 10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
    }

    function test_tenderRequiresFullFunding() public {
        uint64 start = uint64(block.timestamp);
        uint64 end = uint64(block.timestamp + 7 days);
        uint256 id = _createBuyback(50 ether, start, end);

        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackNotFunded.selector, id));
        vault.tender(id, 10 ether);

        // Partial fund still not enough.
        uint256 almost = vault.quote(50 ether, PRICE) - 1;
        vm.prank(issuer);
        vault.fundBuyback(id, almost);

        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.BuybackNotFunded.selector, id));
        vault.tender(id, 10 ether);

        // Top up the remaining 1 raw unit so tendering can open.
        vm.prank(issuer);
        vault.fundBuyback(id, 1);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.Tendered(id, alice, 10 ether);
        vm.prank(alice);
        vault.tender(id, 10 ether);

        assertEq(token.balanceOf(address(vault)), 10 ether);
        assertEq(vault.tendered(id, alice), 10 ether);
    }

    function test_fundBuybackEmits() public {
        uint256 id = _createBuyback(10 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        uint256 amount = vault.quote(10 ether, PRICE);

        vm.expectEmit(true, false, false, true, address(vault));
        emit RedemptionVault.BuybackFunded(id, amount, amount);
        vm.prank(issuer);
        vault.fundBuyback(id, amount);
    }

    function test_oversubscribedProRataClaim() public {
        // max 50 tokens; alice 60 + bob 40 tender all → ratio 50/100 = 0.5
        uint256 id = _createBuyback(50 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 50 ether);

        vm.prank(alice);
        vault.tender(id, 60 ether);
        vm.prank(bob);
        vault.tender(id, 40 ether);

        vm.warp(block.timestamp + 2 days);

        vm.expectEmit(true, false, false, true, address(vault));
        emit RedemptionVault.BuybackFinalized(id, 100 ether, 5e17); // 0.5 * 1e18
        vault.finalizeBuyback(id);

        uint256 aliceUsdcBefore = usdc.balanceOf(alice);
        uint256 aliceAccepted = 30 ether;
        uint256 alicePay = vault.quote(aliceAccepted, PRICE);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.TokensBurned(address(token), aliceAccepted, id);
        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.BuybackClaimed(id, alice, aliceAccepted, alicePay, 30 ether);

        vm.prank(alice);
        vault.claimBuyback(id);

        assertEq(token.balanceOf(alice), 30 ether); // unaccepted returned
        assertEq(usdc.balanceOf(alice), aliceUsdcBefore + alicePay);
        assertEq(token.totalSupply(), 70 ether); // 100 - 30 burned (bob not claimed yet)

        vm.prank(bob);
        vault.claimBuyback(id);
        assertEq(token.balanceOf(bob), 20 ether);
        assertEq(token.totalSupply(), 50 ether); // 30 + 20 burned
    }

    function test_undersubscribedAcceptsAll() public {
        uint256 id = _createBuyback(80 ether, uint64(block.timestamp), uint64(block.timestamp + 1 days));
        _fundFull(id, 80 ether);

        vm.prank(alice);
        vault.tender(id, 20 ether);

        vm.warp(block.timestamp + 2 days);
        vault.finalizeBuyback(id);

        (,,,,,,, uint256 ratio,,,) = vault.buybacks(id);
        assertEq(ratio, UNIT);

        uint256 pay = vault.quote(20 ether, PRICE);
        vm.prank(alice);
        vault.claimBuyback(id);
        assertEq(token.balanceOf(alice), 40 ether);
        assertEq(usdc.balanceOf(alice), pay);
        assertEq(token.totalSupply(), 80 ether);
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

    // ------------------------------------------------------------------ liquidation

    function test_openLiquidationRequiresSold() public {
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

        (
            address asset,
            address rec,
            address spv_,
            uint256 supplyAtOpen,
            uint256 proceeds,
            uint256 paidOut,
            uint64 dl,
            bool swept
        ) = vault.liquidations(address(token));
        assertEq(asset, address(token));
        assertEq(rec, address(record));
        assertEq(spv_, spv);
        assertEq(supplyAtOpen, 100 ether);
        assertEq(proceeds, 0);
        assertEq(paidOut, 0);
        assertEq(dl, deadline);
        assertFalse(swept);
    }

    function test_openLiquidationRejectsWrongRecord() public {
        PropertyRecord other = new PropertyRecord(address(0xBEEF), governance);
        vm.prank(governance);
        other.setStatus(PropertyRecord.Status.Sold, "x");

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.RecordAssetMismatch.selector, address(other), address(token)));
        vault.openLiquidation(address(token), address(other), spv, uint64(block.timestamp + 1 days));
    }

    function test_redeemUsesSupplySnapshot() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");

        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 30 days));

        uint256 proceeds = 1_000_000e6; // 1M mUSDC for 100 tokens
        vm.expectEmit(true, false, false, true, address(vault));
        emit RedemptionVault.LiquidationFunded(address(token), proceeds, proceeds);
        vm.prank(issuer);
        vault.fundLiquidation(address(token), proceeds);

        // Alice redeems 60 → 600k; supply snapshot stays 100 even after burn.
        uint256 alicePay = (60 ether * proceeds) / 100 ether;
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

        // Bob still gets 40% of original proceeds based on snapshot, not shrunk supply.
        uint256 bobPay = (40 ether * proceeds) / 100 ether;
        vm.prank(bob);
        vault.redeem(address(token), 40 ether);
        assertEq(usdc.balanceOf(bob), bobPay);
        assertEq(token.totalSupply(), 0);

        (,,,, uint256 p, uint256 paid,,) = vault.liquidations(address(token));
        assertEq(p, proceeds);
        assertEq(paid, proceeds);
    }

    function test_sweepAfterDeadlineToSpv() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 7 days));

        uint256 proceeds = 500_000e6;
        vm.prank(issuer);
        vault.fundLiquidation(address(token), proceeds);

        // Only alice redeems half her tokens (30 of 60) → 30% of proceeds.
        vm.prank(alice);
        vault.redeem(address(token), 30 ether);
        uint256 paid = (30 ether * proceeds) / 100 ether;
        uint256 leftover = proceeds - paid;

        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationStillOpen.selector, address(token)));
        vault.sweepLiquidation(address(token));

        vm.warp(block.timestamp + 8 days);

        vm.expectEmit(true, true, false, true, address(vault));
        emit RedemptionVault.LiquidationSwept(address(token), spv, leftover);
        vault.sweepLiquidation(address(token));

        assertEq(usdc.balanceOf(spv), leftover);
        (,,,,,,, bool swept) = vault.liquidations(address(token));
        assertTrue(swept);

        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.AlreadySwept.selector, address(token)));
        vault.sweepLiquidation(address(token));
    }

    function test_cannotRedeemAfterDeadline() public {
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 1 days));
        vm.prank(issuer);
        vault.fundLiquidation(address(token), 100_000e6);

        vm.warp(block.timestamp + 2 days);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(RedemptionVault.LiquidationClosed.selector, address(token)));
        vault.redeem(address(token), 1 ether);
    }
}
