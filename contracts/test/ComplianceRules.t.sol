// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {PrimarySale} from "../src/PrimarySale.sol";
import {Marketplace} from "../src/Marketplace.sol";

/// @dev Exposes _burn so the burn path of _update can be tested.
contract BurnableAssetToken is AssetToken {
    constructor(address admin, address issuer, address registry)
        AssetToken("Burnable", "BRN", admin, issuer, registry, "ipfs://b", bytes32(0), address(0))
    {}

    function burn(address from, uint256 amount) external {
        _burn(from, amount);
    }
}

contract ComplianceRulesTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    PrimarySale sale;
    Marketplace market;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address vn1 = address(0xA1);
    address vn2 = address(0xA2);
    address foreignA = address(0xF1);
    address foreignB = address(0xF2);

    uint256 constant PRICE = 10e6;

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        sale = new PrimarySale(admin, issuer, address(usdc));
        market = new Marketplace(address(usdc), address(registry), admin, admin, 0);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can Ho Rules", "CHR", "ipfs://r"));

        vm.startPrank(compliance);
        registry.registerInvestor(issuer, false);
        registry.registerInvestor(vn1, false);
        registry.registerInvestor(vn2, false);
        registry.registerInvestor(foreignA, true);
        registry.registerInvestor(foreignB, true);
        // Escrow marketplace: whitelisted, domestic (it never owns tokens for itself).
        registry.registerInvestor(address(market), false);
        vm.stopPrank();

        vm.startPrank(issuer);
        token.mint(issuer, 1000 ether);
        token.approve(address(sale), type(uint256).max);
        sale.openSale(address(token), 1000 ether, PRICE, issuer);
        vm.stopPrank();

        address[4] memory buyers = [vn1, vn2, foreignA, foreignB];
        for (uint256 i = 0; i < buyers.length; i++) {
            vm.startPrank(buyers[i]);
            usdc.faucet(1_000_000e6);
            usdc.approve(address(sale), type(uint256).max);
            usdc.approve(address(market), type(uint256).max);
            token.approve(address(market), type(uint256).max);
            vm.stopPrank();
        }
    }

    function _setRules(uint16 cap, uint32 maxH, uint64 lockup) internal {
        vm.prank(compliance);
        token.setComplianceRules(cap, maxH, lockup);
    }

    // ------------------------------------------------------------ defaults + roles

    function test_defaults() public view {
        assertEq(token.foreignCapBps(), 3000);
        assertEq(token.maxHolders(), 50);
        assertEq(token.lockupPeriod(), 0);
        assertEq(token.holderCount(), 1); // issuer
        assertEq(token.foreignHeld(), 0);
        assertEq(token.foreignCap(), 300 ether);
    }

    function test_registryNationality() public {
        assertTrue(registry.isVerified(foreignA));
        assertTrue(registry.isForeign(foreignA));
        assertFalse(registry.isForeign(vn1));
        vm.prank(compliance);
        registry.setForeign(vn1, true);
        assertTrue(registry.isForeign(vn1));
    }

    function test_onlyComplianceSetsNationality() public {
        bytes32 role = registry.COMPLIANCE_ROLE();
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, admin, role));
        registry.setForeign(vn1, true);
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, issuer, role));
        registry.registerInvestor(vn1, true);
    }

    function test_onlyComplianceSetsRules() public {
        vm.expectEmit(address(token));
        emit AssetToken.ComplianceRulesUpdated(4900, 10, 1 days);
        _setRules(4900, 10, 1 days);
        assertEq(token.foreignCapBps(), 4900);
        assertEq(token.maxHolders(), 10);
        assertEq(token.lockupPeriod(), 1 days);

        address[3] memory others = [admin, issuer, vn1];
        for (uint256 i = 0; i < others.length; i++) {
            vm.prank(others[i]);
            vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, others[i]));
            token.setComplianceRules(10_000, 0, 0);
        }
    }

    function test_invalidRulesRevert() public {
        vm.startPrank(compliance);
        vm.expectRevert(AssetToken.InvalidRule.selector);
        token.setComplianceRules(10_001, 0, 0);
        uint64 tooLong = token.MAX_LOCKUP() + 1;
        vm.expectRevert(AssetToken.InvalidRule.selector);
        token.setComplianceRules(3000, 0, tooLong);
        vm.stopPrank();
    }

    // ------------------------------------------------------------ foreign cap

    function test_foreignCapAllowsUpToExactCap() public {
        vm.prank(foreignA);
        sale.buy(address(token), 300 ether); // exactly 30% of 1000
        assertEq(token.foreignHeld(), 300 ether);
        assertEq(token.foreignShareBps(), 3000);
    }

    function test_foreignCapBlocksPrimarySale() public {
        vm.prank(foreignA);
        sale.buy(address(token), 200 ether);
        vm.prank(foreignB);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 301 ether, 300 ether));
        sale.buy(address(token), 101 ether);
        assertEq(token.balanceOf(foreignB), 0);
        assertEq(token.foreignHeld(), 200 ether);
    }

    function test_foreignCapBlocksMint() public {
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 500 ether, 450 ether));
        token.mint(foreignA, 500 ether); // supply 1500, cap 450
        vm.prank(issuer);
        token.mint(foreignA, 400 ether); // supply 1400, cap 420
        assertEq(token.foreignHeld(), 400 ether);
    }

    function test_foreignCapBlocksMarketAndTransfer() public {
        vm.prank(vn1);
        sale.buy(address(token), 500 ether);
        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 301 ether, 300 ether));
        token.transfer(foreignA, 301 ether);

        vm.prank(vn1);
        uint256 id = market.list(address(token), 400 ether, PRICE);
        vm.prank(foreignA);
        market.buy(id, 250 ether);
        vm.prank(foreignB);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 310 ether, 300 ether));
        market.buy(id, 60 ether);
        vm.prank(foreignB);
        market.buy(id, 50 ether);
        assertEq(token.foreignHeld(), 300 ether);
    }

    function test_foreignToForeignAndForeignToDomesticAlwaysAllowed() public {
        vm.prank(foreignA);
        sale.buy(address(token), 300 ether);
        // At the cap: moving between foreigners does not raise the total.
        vm.prank(foreignA);
        token.transfer(foreignB, 100 ether);
        assertEq(token.foreignHeld(), 300 ether);
        // Selling back to a Vietnamese investor lowers it.
        vm.prank(foreignB);
        token.transfer(vn1, 100 ether);
        assertEq(token.foreignHeld(), 200 ether);
    }

    function test_capZeroBlocksAnyForeignHolding() public {
        _setRules(0, 0, 0);
        vm.prank(foreignA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 1 ether, 0));
        sale.buy(address(token), 1 ether);
    }

    function test_nationalityChangeIsSynced() public {
        vm.prank(vn1);
        sale.buy(address(token), 280 ether);
        assertEq(token.foreignHeld(), 0);
        vm.prank(compliance);
        registry.setForeign(vn1, true);
        token.syncForeignStatus(vn1);
        assertEq(token.foreignHeld(), 280 ether);
        // Now only 20 more foreign tokens fit.
        vm.prank(foreignA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 301 ether, 300 ether));
        sale.buy(address(token), 21 ether);
        // Back to domestic: synced lazily on the next transfer touching vn1.
        vm.prank(compliance);
        registry.setForeign(vn1, false);
        vm.prank(vn1);
        token.transfer(vn2, 1 ether);
        assertEq(token.foreignHeld(), 0);
    }

    function test_burnLowersSupplyAndForeignHeld() public {
        BurnableAssetToken b = new BurnableAssetToken(admin, issuer, address(registry));
        vm.startPrank(issuer);
        b.mint(issuer, 700 ether);
        b.mint(foreignA, 300 ether);
        vm.stopPrank();
        assertEq(b.foreignHeld(), 300 ether);
        assertEq(b.holderCount(), 2);

        b.burn(foreignA, 100 ether);
        assertEq(b.foreignHeld(), 200 ether);
        b.burn(issuer, 400 ether); // supply 500, cap 150 < 200 held: passive breach allowed
        assertEq(b.foreignCap(), 150 ether);
        assertEq(b.foreignShareBps(), 4000);
        // ...but no new foreign tokens can come in.
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 201 ether, 150 ether));
        b.transfer(foreignB, 1 ether);

        b.burn(foreignA, 200 ether);
        assertEq(b.foreignHeld(), 0);
        assertEq(b.holderCount(), 1);
    }

    // ------------------------------------------------------------ max holders

    function test_maxHoldersBlocksNewHolder() public {
        _setRules(3000, 3, 0); // issuer + 2 investors
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        vm.prank(vn2);
        sale.buy(address(token), 10 ether);
        assertEq(token.holderCount(), 3);
        vm.prank(foreignA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.MaxHoldersReached.selector, 3));
        sale.buy(address(token), 10 ether);
        // Existing holders can still buy more.
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        assertEq(token.holderCount(), 3);
    }

    function test_holderCountDropsWhenBalanceReachesZero() public {
        _setRules(3000, 3, 0);
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        vm.prank(vn2);
        sale.buy(address(token), 10 ether);
        // vn2 sells everything to vn1: count drops, a new holder fits.
        vm.prank(vn2);
        token.transfer(vn1, 10 ether);
        assertEq(token.holderCount(), 2);
        vm.prank(foreignA);
        sale.buy(address(token), 10 ether);
        assertEq(token.holderCount(), 3);
    }

    function test_fullBalanceToNewHolderKeepsCount() public {
        _setRules(3000, 2, 0);
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        assertEq(token.holderCount(), 2);
        vm.prank(vn1);
        token.transfer(vn2, 10 ether); // vn1 leaves, vn2 joins
        assertEq(token.holderCount(), 2);
    }

    function test_selfAndZeroTransfersDoNotChangeCount() public {
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        vm.prank(vn1);
        token.transfer(vn1, 10 ether);
        vm.prank(vn1);
        token.transfer(vn2, 0);
        assertEq(token.holderCount(), 2);
    }

    function test_maxHoldersZeroIsUnlimited() public {
        _setRules(3000, 0, 0);
        address[4] memory buyers = [vn1, vn2, foreignA, foreignB];
        for (uint256 i = 0; i < buyers.length; i++) {
            vm.prank(buyers[i]);
            sale.buy(address(token), 1 ether);
        }
        assertEq(token.holderCount(), 5);
    }

    function test_maxHoldersAppliesToMarket() public {
        // The escrow contract is a holder too while it keeps listed tokens: issuer, vn1, escrow.
        _setRules(3000, 3, 0);
        vm.prank(issuer);
        token.transfer(vn1, 10 ether);
        vm.prank(vn1);
        uint256 id = market.list(address(token), 5 ether, PRICE);
        assertEq(token.holderCount(), 3);
        vm.prank(vn2);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.MaxHoldersReached.selector, 3));
        market.buy(id, 1 ether);
    }

    function test_maxHoldersCountsEscrowAtListing() public {
        _setRules(3000, 2, 0);
        vm.prank(issuer);
        token.transfer(vn1, 10 ether);
        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.MaxHoldersReached.selector, 2));
        market.list(address(token), 5 ether, PRICE);
    }

    function test_foreignSellerEscrowFreesCapUntilCancel() public {
        // Documented limit: escrow is a domestic holder, so a foreign seller's listed tokens leave
        // foreignHeld; if other foreigners fill the cap meanwhile, the cancel (return leg) waits.
        vm.prank(foreignA);
        sale.buy(address(token), 300 ether); // cap 300 reached
        vm.prank(foreignA);
        uint256 id = market.list(address(token), 100 ether, PRICE);
        assertEq(token.foreignHeld(), 200 ether);
        vm.prank(foreignB);
        sale.buy(address(token), 100 ether);
        vm.prank(foreignA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ForeignCapExceeded.selector, 400 ether, 300 ether));
        market.cancel(id);
        // A domestic buyer can still take the listing.
        vm.prank(vn1);
        market.buy(id, 100 ether);
        assertEq(token.foreignHeld(), 300 ether);
    }

    // ------------------------------------------------------------ lock-up

    function test_lockupBlocksResaleUntilExpiry() public {
        _setRules(3000, 50, 7 days);
        vm.prank(vn1);
        sale.buy(address(token), 100 ether);
        uint64 until = uint64(block.timestamp + 7 days);
        assertEq(token.lockedBalanceOf(vn1), 100 ether);
        assertEq(token.lockedUntil(vn1), until);
        assertEq(token.transferableBalanceOf(vn1), 0);

        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, vn1, until));
        token.transfer(vn2, 1 ether);

        vm.warp(until - 1);
        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, vn1, until));
        token.transfer(vn2, 1 ether);

        vm.warp(until);
        assertEq(token.lockedBalanceOf(vn1), 0);
        vm.prank(vn1);
        token.transfer(vn2, 100 ether);
        assertEq(token.balanceOf(vn2), 100 ether);
    }

    function test_lockupBlocksListingUntilExpiry() public {
        _setRules(3000, 50, 1 days);
        vm.prank(vn1);
        sale.buy(address(token), 50 ether);
        // Escrow moves the tokens at listing time, so locked tokens cannot even be listed.
        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, vn1, block.timestamp + 1 days));
        market.list(address(token), 50 ether, PRICE);
        vm.warp(block.timestamp + 1 days);
        vm.prank(vn1);
        uint256 id = market.list(address(token), 50 ether, PRICE);
        vm.prank(vn2);
        market.buy(id, 10 ether);
        assertEq(token.balanceOf(vn2), 10 ether);
        assertEq(token.lockedBalanceOf(vn2), 0, "secondary purchase is not locked");
    }

    function test_lockupOnlyCoversPrimaryTokens() public {
        // vn1 owns 40 free tokens from the secondary market...
        vm.prank(issuer);
        token.transfer(vn2, 40 ether); // lock-up still 0 here
        vm.prank(vn2);
        token.transfer(vn1, 40 ether);
        _setRules(3000, 50, 1 days);
        // ...then buys 60 in the primary sale: only those 60 are locked.
        vm.prank(vn1);
        sale.buy(address(token), 60 ether);
        assertEq(token.lockedBalanceOf(vn1), 60 ether);
        assertEq(token.transferableBalanceOf(vn1), 40 ether);
        vm.prank(vn1);
        token.transfer(vn2, 40 ether);
        vm.prank(vn1);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, vn1, block.timestamp + 1 days));
        token.transfer(vn2, 1 ether);
        // Secondary receipts are never locked.
        assertEq(token.lockedBalanceOf(vn2), 0);
    }

    function test_lockupStacksAndRestarts() public {
        _setRules(3000, 50, 10 days);
        vm.prank(vn1);
        sale.buy(address(token), 10 ether);
        vm.warp(block.timestamp + 5 days);
        vm.prank(vn1);
        sale.buy(address(token), 5 ether);
        assertEq(token.lockedBalanceOf(vn1), 15 ether);
        assertEq(token.lockedUntil(vn1), uint64(block.timestamp + 10 days));
        // After the first lock would have ended, the whole amount is still locked.
        vm.warp(block.timestamp + 6 days);
        assertEq(token.lockedBalanceOf(vn1), 15 ether);
        vm.warp(block.timestamp + 4 days);
        assertEq(token.lockedBalanceOf(vn1), 0);
        // An expired lock is replaced, not added to.
        vm.prank(vn1);
        sale.buy(address(token), 1 ether);
        assertEq(token.lockedBalanceOf(vn1), 1 ether);
    }

    function test_lockupAppliesToDirectMintAndIssuerTransfer() public {
        _setRules(3000, 50, 1 days);
        vm.prank(issuer);
        token.mint(vn1, 5 ether);
        vm.prank(issuer);
        token.transfer(vn1, 5 ether);
        assertEq(token.lockedBalanceOf(vn1), 10 ether);
        // Issuer's own treasury is never locked.
        assertEq(token.lockedBalanceOf(issuer), 0);
        vm.prank(issuer);
        token.transfer(vn2, 1 ether);
    }

    function test_forcedTransferBypassesRulesButKeepsAccounting() public {
        _setRules(3000, 2, 30 days);
        vm.prank(vn1);
        sale.buy(address(token), 100 ether);
        assertEq(token.holderCount(), 2);

        // Locked, over max holders and over the foreign cap: recovery still works.
        vm.prank(compliance);
        token.forcedTransfer(vn1, foreignA, 60 ether);
        vm.prank(compliance);
        token.forcedTransfer(issuer, foreignA, 300 ether);
        assertEq(token.balanceOf(foreignA), 360 ether);
        assertEq(token.holderCount(), 3);
        assertEq(token.foreignHeld(), 360 ether);
        // vn1's locked amount shrinks with the balance; recovered tokens are not locked.
        assertEq(token.lockedBalanceOf(vn1), 40 ether);
        assertEq(token.lockedBalanceOf(foreignA), 0);

        vm.prank(compliance);
        token.forcedTransfer(vn1, issuer, 40 ether);
        assertEq(token.holderCount(), 2);
        assertEq(token.lockedBalanceOf(vn1), 0);
    }
}
