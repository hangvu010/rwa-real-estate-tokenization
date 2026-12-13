// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Marketplace} from "../src/Marketplace.sol";

/// @dev P2-04: TNCN tax (default 10 bps) withheld from seller proceeds on Marketplace fills.
contract MarketplaceTaxTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    Marketplace market;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address investorA = address(0xA);
    address investorB = address(0xB);
    address treasury = address(0xFEE);
    address taxWallet = address(0x7A4);

    uint256 constant PRICE = 50e6;

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        market = new Marketplace(address(usdc), address(registry), admin, treasury, 50);

        vm.prank(admin);
        market.setTax(10, taxWallet);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can Ho Tax", "CHT", "ipfs://tax"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        registry.addToWhitelist(investorB);
        registry.addToWhitelist(address(market));
        vm.stopPrank();

        vm.prank(issuer);
        token.mint(investorA, 1_000 ether);

        vm.prank(investorA);
        token.approve(address(market), type(uint256).max);
    }

    function _fundBuyer(address buyer, uint256 usdcRaw) internal {
        vm.startPrank(buyer);
        usdc.faucet(usdcRaw);
        usdc.approve(address(market), type(uint256).max);
        vm.stopPrank();
    }

    function test_buyWithholdsDefaultTaxFromSeller() public {
        vm.prank(investorA);
        uint256 id = market.list(address(token), 100 ether, PRICE);
        _fundBuyer(investorB, 10_000e6);

        uint256 cost = 100 * PRICE; // 5_000e6
        uint256 fee = cost * 50 / 10_000; // 25e6
        uint256 tax = cost * 10 / 10_000; // 5e6

        vm.expectEmit(true, true, false, true, address(market));
        emit Marketplace.TaxWithheld(id, investorA, taxWallet, tax);

        vm.prank(investorB);
        market.buy(id, 100 ether);

        assertEq(usdc.balanceOf(investorB), 10_000e6 - cost, "buyer pays quote");
        assertEq(usdc.balanceOf(investorA), cost - fee - tax, "seller net of fee+tax");
        assertEq(usdc.balanceOf(treasury), fee);
        assertEq(usdc.balanceOf(taxWallet), tax);
    }

    function test_taxBpsLockedAtListingTime() public {
        vm.prank(investorA);
        uint256 id = market.list(address(token), 10 ether, PRICE);
        assertEq(market.listingTaxBps(id), 10);

        vm.prank(admin);
        market.setTax(100, taxWallet); // later change must not affect open listing

        _fundBuyer(investorB, 10_000e6);
        uint256 cost = 10 * PRICE;
        uint256 fee = cost * 50 / 10_000;
        uint256 tax = cost * 10 / 10_000; // still 10 bps

        vm.prank(investorB);
        market.buy(id, 10 ether);

        assertEq(usdc.balanceOf(taxWallet), tax);
        assertEq(usdc.balanceOf(investorA), cost - fee - tax);
        assertEq(market.taxBps(), 100);
    }

    function test_setTaxOnlyAdminAndCappedAt100() public {
        bytes32 adminRole = market.DEFAULT_ADMIN_ROLE();
        vm.prank(investorA);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, investorA, adminRole)
        );
        market.setTax(10, taxWallet);

        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.TaxTooHigh.selector, 101, 100));
        market.setTax(101, taxWallet);
        vm.expectRevert(Marketplace.BadTaxWallet.selector);
        market.setTax(10, address(0));
        vm.expectEmit(true, false, false, true, address(market));
        emit Marketplace.TaxUpdated(taxWallet, 100);
        market.setTax(100, taxWallet);
        vm.stopPrank();

        assertEq(market.taxBps(), 100);
        assertEq(market.taxWallet(), taxWallet);
    }

    function test_newListingPicksUpUpdatedTaxBps() public {
        vm.prank(admin);
        market.setTax(20, taxWallet);

        vm.prank(investorA);
        uint256 id = market.list(address(token), 10 ether, PRICE);
        assertEq(market.listingTaxBps(id), 20);

        _fundBuyer(investorB, 10_000e6);
        uint256 cost = 10 * PRICE;
        uint256 fee = cost * 50 / 10_000;
        uint256 tax = cost * 20 / 10_000;

        vm.prank(investorB);
        market.buy(id, 10 ether);
        assertEq(usdc.balanceOf(taxWallet), tax);
        assertEq(usdc.balanceOf(investorA), cost - fee - tax);
    }
}
