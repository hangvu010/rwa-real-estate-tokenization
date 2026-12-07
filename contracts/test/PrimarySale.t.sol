// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {PrimarySale} from "../src/PrimarySale.sol";

contract PrimarySaleTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    PrimarySale sale;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address investorA = address(0xA);
    address stranger = address(0xD00);

    uint256 constant PRICE = 25e6; // 25 USDC per whole token

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        sale = new PrimarySale(admin, issuer, address(usdc));

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Nha Pho", "NP", "ipfs://np"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        vm.stopPrank();

        vm.startPrank(issuer);
        token.mint(issuer, 500 ether);
        token.approve(address(sale), type(uint256).max);
        sale.openSale(address(token), 200 ether, PRICE, issuer);
        vm.stopPrank();
    }

    function test_buyPullsFromIssuer() public {
        assertFalse(registry.isVerified(address(sale)));

        vm.startPrank(investorA);
        usdc.faucet(10_000e6);
        usdc.approve(address(sale), type(uint256).max);
        sale.buy(address(token), 40 ether);
        vm.stopPrank();

        assertEq(token.balanceOf(investorA), 40 ether);
        assertEq(token.balanceOf(issuer), 460 ether);
        assertEq(usdc.balanceOf(issuer), 40 * PRICE);
        assertEq(usdc.balanceOf(investorA), 10_000e6 - 40 * PRICE);

        (,,, uint256 inventory, bool open) = sale.sales(address(token));
        assertEq(inventory, 160 ether);
        assertTrue(open);
    }

    function test_unverifiedBuyerRevertsInsideToken() public {
        vm.startPrank(stranger);
        usdc.faucet(1_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotVerified.selector, stranger));
        sale.buy(address(token), 1 ether);
        vm.stopPrank();
        assertEq(usdc.balanceOf(stranger), 1_000e6);
    }

    function test_frozenBuyerReverts() public {
        vm.prank(compliance);
        token.setFrozen(investorA, true);
        vm.startPrank(investorA);
        usdc.faucet(1_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.BuyerFrozen.selector, investorA));
        sale.buy(address(token), 1 ether);
        vm.stopPrank();
    }

    function test_openSaleWhileOpenReverts() public {
        vm.prank(issuer);
        vm.expectRevert(PrimarySale.SaleAlreadyOpen.selector);
        sale.openSale(address(token), 10 ether, 1e6, issuer);
        (, uint256 price,, uint256 inventory, bool open) = sale.sales(address(token));
        assertEq(price, PRICE);
        assertEq(inventory, 200 ether);
        assertTrue(open);

        vm.prank(issuer);
        sale.closeSale(address(token));
        vm.prank(issuer);
        sale.openSale(address(token), 10 ether, 1e6, issuer);
        (, price,, inventory, open) = sale.sales(address(token));
        assertEq(price, 1e6);
        assertEq(inventory, 10 ether);
        assertTrue(open);
    }

    function test_soldOutSaleCanBeReopened() public {
        vm.startPrank(investorA);
        usdc.faucet(10_000e6);
        usdc.approve(address(sale), type(uint256).max);
        sale.buy(address(token), 200 ether);
        vm.stopPrank();
        (,,,, bool open) = sale.sales(address(token));
        assertFalse(open);
        vm.prank(issuer);
        sale.openSale(address(token), 50 ether, PRICE, issuer);
    }

    function test_frozenSellerCannotOpenSale() public {
        vm.prank(issuer);
        sale.closeSale(address(token));
        vm.prank(compliance);
        token.setFrozen(issuer, true);
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.SellerFrozen.selector, issuer));
        sale.openSale(address(token), 10 ether, PRICE, issuer);

        vm.prank(compliance);
        token.setFrozen(issuer, false);
        vm.prank(issuer);
        sale.openSale(address(token), 10 ether, PRICE, issuer);
        (,,, uint256 inventory, bool open) = sale.sales(address(token));
        assertEq(inventory, 10 ether);
        assertTrue(open);
    }

    function test_unverifiedSellerCannotOpenSale() public {
        vm.prank(issuer);
        sale.closeSale(address(token));
        vm.prank(compliance);
        registry.removeFromWhitelist(issuer);
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.SellerNotVerified.selector, issuer));
        sale.openSale(address(token), 10 ether, PRICE, issuer);
    }

    function test_frozenSellerBlocksBuyBeforePayment() public {
        vm.startPrank(investorA);
        usdc.faucet(1_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.stopPrank();

        vm.prank(compliance);
        token.setFrozen(issuer, true);

        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.SellerFrozen.selector, issuer));
        sale.buy(address(token), 1 ether);
        assertEq(usdc.balanceOf(investorA), 1_000e6);
        assertEq(usdc.balanceOf(issuer), 0);
        (,,, uint256 inventory,) = sale.sales(address(token));
        assertEq(inventory, 200 ether);
    }

    function test_frozenBuyerCheckedBeforePayment() public {
        vm.prank(compliance);
        token.setFrozen(investorA, true);
        // No USDC at all: the frozen error must win over InsufficientPayment.
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.BuyerFrozen.selector, investorA));
        sale.buy(address(token), 1 ether);
    }

    function test_insufficientPaymentAndAllowance() public {
        vm.prank(investorA);
        usdc.approve(address(sale), type(uint256).max);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.InsufficientPayment.selector, 0, PRICE));
        sale.buy(address(token), 1 ether);

        vm.prank(investorA);
        usdc.faucet(10_000e6);
        vm.prank(investorA);
        usdc.approve(address(sale), 0);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.InsufficientAllowance.selector, 0, PRICE));
        sale.buy(address(token), 1 ether);
    }

    function test_closeAndOverBuy() public {
        vm.prank(issuer);
        sale.closeSale(address(token));
        vm.prank(investorA);
        vm.expectRevert(PrimarySale.SaleClosedErr.selector);
        sale.buy(address(token), 1 ether);

        vm.prank(issuer);
        sale.openSale(address(token), 5 ether, PRICE, issuer);
        vm.startPrank(investorA);
        usdc.faucet(1_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.buy(address(token), 6 ether);
        vm.stopPrank();
    }

    function test_metadataHashRoundTrip() public {
        bytes32 hash = keccak256("meta");
        vm.prank(issuer);
        address created = factory.createAssetWithHash("Dat Nen", "DN", "ipfs://cid", hash);
        AssetToken minted = AssetToken(created);
        assertEq(minted.metadataURI(), "ipfs://cid");
        assertEq(minted.metadataHash(), hash);

        vm.prank(issuer);
        minted.setMetadata("ipfs://cid2", bytes32(uint256(2)));
        assertEq(minted.metadataURI(), "ipfs://cid2");
        assertEq(minted.metadataHash(), bytes32(uint256(2)));
    }

    function test_constructorRejectsZero() public {
        vm.expectRevert(bytes("addr=0"));
        new PrimarySale(address(0), issuer, address(usdc));
        vm.expectRevert(bytes("addr=0"));
        new PrimarySale(admin, address(0), address(usdc));
        vm.expectRevert(bytes("addr=0"));
        new PrimarySale(admin, issuer, address(0));
    }

    function test_openSaleRejectsBadParams() public {
        vm.prank(issuer);
        sale.closeSale(address(token));
        vm.startPrank(issuer);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.openSale(address(0), 1 ether, PRICE, issuer);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.openSale(address(token), 0, PRICE, issuer);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.openSale(address(token), 1 ether, 0, issuer);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.openSale(address(token), 1 ether, PRICE, address(0));
        vm.stopPrank();
    }

    function test_nonIssuerCannotOpenSale() public {
        vm.prank(stranger);
        vm.expectRevert();
        sale.openSale(address(token), 1 ether, PRICE, stranger);
    }

    function test_closeSaleRules() public {
        vm.prank(stranger);
        vm.expectRevert(PrimarySale.NotSeller.selector);
        sale.closeSale(address(token));

        vm.prank(admin);
        sale.closeSale(address(token));
        (,,,, bool open) = sale.sales(address(token));
        assertFalse(open);

        vm.prank(issuer);
        vm.expectRevert(PrimarySale.SaleClosedErr.selector);
        sale.closeSale(address(token));
    }

    function test_buyZeroReverts() public {
        vm.prank(investorA);
        vm.expectRevert(PrimarySale.BadAmount.selector);
        sale.buy(address(token), 0);
    }

    function test_sellerMovedTokensAway() public {
        // The issuer keeps only 10 tokens; the sale still advertises 200.
        vm.prank(issuer);
        token.transfer(investorA, 490 ether);
        vm.startPrank(investorA);
        usdc.faucet(10_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.InsufficientAssetBalance.selector, 10 ether, 20 ether));
        sale.buy(address(token), 20 ether);
        vm.stopPrank();
    }

    function test_sellerRevokedApproval() public {
        vm.prank(issuer);
        token.approve(address(sale), 0);
        vm.startPrank(investorA);
        usdc.faucet(10_000e6);
        usdc.approve(address(sale), type(uint256).max);
        vm.expectRevert(abi.encodeWithSelector(PrimarySale.InsufficientAssetAllowance.selector, 0, 1 ether));
        sale.buy(address(token), 1 ether);
        vm.stopPrank();
    }

    function test_buyingOutClosesSale() public {
        vm.startPrank(investorA);
        usdc.faucet(100_000e6);
        usdc.approve(address(sale), type(uint256).max);
        sale.buy(address(token), 200 ether);
        vm.stopPrank();
        (,,, uint256 inventory, bool open) = sale.sales(address(token));
        assertEq(inventory, 0);
        assertFalse(open);
        vm.prank(investorA);
        vm.expectRevert(PrimarySale.SaleClosedErr.selector);
        sale.buy(address(token), 1 ether);
    }
}
