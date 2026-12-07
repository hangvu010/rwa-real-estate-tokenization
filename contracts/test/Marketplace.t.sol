// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Marketplace} from "../src/Marketplace.sol";

contract ReenteringUSDC {
    Marketplace public market;
    uint256 public attackId;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    function setAttack(Marketplace market_, uint256 id) external {
        market = market_;
        attackId = id;
    }

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(allowance[from][msg.sender] >= amount, "allow");
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        market.buy(attackId, 1 ether);
        return true;
    }
}

contract MarketplaceTest is Test {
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
    address stranger = address(0xD00);

    uint256 constant PRICE = 50e6; // 50 USDC per whole token

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        market = new Marketplace(address(usdc), address(registry));

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can Ho Demo", "CHD", "ipfs://demo"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        registry.addToWhitelist(investorB);
        vm.stopPrank();

        vm.prank(issuer);
        token.mint(investorA, 1_000 ether);

        vm.prank(investorA);
        token.approve(address(market), type(uint256).max);
    }

    function _list(uint256 amount) internal returns (uint256 id) {
        vm.prank(investorA);
        id = market.list(address(token), amount, PRICE);
    }

    function _fundBuyer(address buyer, uint256 usdcRaw) internal {
        vm.startPrank(buyer);
        usdc.faucet(usdcRaw);
        usdc.approve(address(market), type(uint256).max);
        vm.stopPrank();
    }

    function test_marketplaceNeedNotBeVerified() public {
        assertFalse(registry.isVerified(address(market)));
        uint256 id = _list(100 ether);
        _fundBuyer(investorB, 10_000e6);
        vm.prank(investorB);
        market.buy(id, 100 ether);
        assertEq(token.balanceOf(investorB), 100 ether);
        assertEq(token.balanceOf(address(market)), 0);
    }

    function test_partialFillThenRemainder() public {
        uint256 id = _list(100 ether);
        _fundBuyer(investorB, 10_000e6);

        vm.prank(investorB);
        market.buy(id, 40 ether);

        (,, uint256 remaining, uint256 price, bool active) = market.listings(id);
        assertEq(remaining, 60 ether);
        assertEq(price, PRICE);
        assertTrue(active);
        assertEq(token.balanceOf(investorA), 960 ether);
        assertEq(token.balanceOf(investorB), 40 ether);
        assertEq(usdc.balanceOf(investorB), 10_000e6 - 40 * 50e6);
        assertEq(usdc.balanceOf(investorA), 40 * 50e6);

        vm.prank(investorB);
        market.buy(id, 60 ether);
        (,, uint256 left,, bool still) = market.listings(id);
        assertEq(left, 0);
        assertFalse(still);
        assertEq(token.balanceOf(investorB), 100 ether);
    }

    function test_cancelBySeller() public {
        uint256 id = _list(10 ether);
        vm.prank(investorA);
        market.cancel(id);
        (,, uint256 remaining,, bool active) = market.listings(id);
        assertFalse(active);
        assertEq(remaining, 0);
        assertEq(token.balanceOf(investorA), 1_000 ether);

        _fundBuyer(investorB, 1_000e6);
        vm.prank(investorB);
        vm.expectRevert(Marketplace.ListingInactive.selector);
        market.buy(id, 1 ether);
    }

    function test_cancelByNonOwnerReverts() public {
        uint256 id = _list(10 ether);
        vm.prank(investorB);
        vm.expectRevert(Marketplace.NotSeller.selector);
        market.cancel(id);
    }

    function test_unverifiedBuyerReverts() public {
        uint256 id = _list(10 ether);
        _fundBuyer(stranger, 1_000e6);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.NotVerified.selector, stranger));
        market.buy(id, 1 ether);
    }

    function test_unverifiedSellerCannotList() public {
        vm.prank(compliance);
        registry.addToWhitelist(stranger);
        vm.prank(issuer);
        token.mint(stranger, 5 ether);
        vm.prank(stranger);
        token.approve(address(market), type(uint256).max);
        vm.prank(compliance);
        registry.removeFromWhitelist(stranger);

        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.NotVerified.selector, stranger));
        market.list(address(token), 1 ether, PRICE);
    }

    function test_sellerRemovedFromKYCBlocksBuy() public {
        uint256 id = _list(10 ether);
        vm.prank(compliance);
        registry.removeFromWhitelist(investorA);

        _fundBuyer(investorB, 1_000e6);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.NotVerified.selector, investorA));
        market.buy(id, 1 ether);
    }

    function test_insufficientUsdcReverts() public {
        uint256 id = _list(10 ether);
        vm.prank(investorB);
        usdc.approve(address(market), type(uint256).max);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.InsufficientPayment.selector, 0, 10 * PRICE));
        market.buy(id, 10 ether);
    }

    function test_insufficientUsdcAllowanceReverts() public {
        uint256 id = _list(10 ether);
        vm.prank(investorB);
        usdc.faucet(10_000e6);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.InsufficientAllowance.selector, 0, 10 * PRICE));
        market.buy(id, 10 ether);
    }

    function test_insufficientAssetAllowanceReverts() public {
        vm.prank(investorA);
        token.approve(address(market), 0);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.InsufficientAssetAllowance.selector, 0, 1 ether));
        market.list(address(token), 1 ether, PRICE);
    }

    function test_frozenSellerBlocksBuy() public {
        uint256 id = _list(10 ether);
        vm.prank(compliance);
        token.setFrozen(investorA, true);

        _fundBuyer(investorB, 1_000e6);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.AccountFrozen.selector, investorA));
        market.buy(id, 1 ether);
    }

    function test_frozenBuyerBlocksBuy() public {
        uint256 id = _list(10 ether);
        vm.prank(compliance);
        token.setFrozen(investorB, true);

        _fundBuyer(investorB, 1_000e6);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.AccountFrozen.selector, investorB));
        market.buy(id, 1 ether);
    }

    function test_buyMoreThanRemainingReverts() public {
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 10_000e6);
        vm.prank(investorB);
        vm.expectRevert(Marketplace.BadAmount.selector);
        market.buy(id, 11 ether);
    }

    function test_reentrancyOnPaymentIsBlocked() public {
        ReenteringUSDC evil = new ReenteringUSDC();
        Marketplace guarded = new Marketplace(address(evil), address(registry));

        vm.prank(investorA);
        token.approve(address(guarded), type(uint256).max);
        vm.prank(investorA);
        uint256 id = guarded.list(address(token), 10 ether, PRICE);

        evil.mint(investorB, 10_000e6);
        vm.prank(investorB);
        evil.approve(address(guarded), type(uint256).max);
        evil.setAttack(guarded, id);

        vm.prank(investorB);
        vm.expectRevert(ReentrancyGuard.ReentrancyGuardReentrantCall.selector);
        guarded.buy(id, 1 ether);

        assertEq(token.balanceOf(investorB), 0);
        assertEq(token.balanceOf(investorA), 1_000 ether);
    }

    function test_quoteRoundsUp() public view {
        assertEq(market.quote(1, 1), 1);
        assertEq(market.quote(10 ether, PRICE), 10 * PRICE);
    }

    function test_constructorRejectsZero() public {
        vm.expectRevert(bytes("addr=0"));
        new Marketplace(address(0), address(registry));
        vm.expectRevert(bytes("addr=0"));
        new Marketplace(address(usdc), address(0));
    }

    function test_listRejectsBadParams() public {
        vm.startPrank(investorA);
        vm.expectRevert(Marketplace.BadAmount.selector);
        market.list(address(0), 1 ether, PRICE);
        vm.expectRevert(Marketplace.BadAmount.selector);
        market.list(address(token), 0, PRICE);
        vm.expectRevert(Marketplace.BadAmount.selector);
        market.list(address(token), 1 ether, 0);
        vm.stopPrank();
    }

    function test_frozenSellerCannotList() public {
        vm.prank(compliance);
        token.setFrozen(investorA, true);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.AccountFrozen.selector, investorA));
        market.list(address(token), 1 ether, PRICE);
    }

    function test_listMoreThanBalanceReverts() public {
        vm.prank(investorA);
        vm.expectRevert(
            abi.encodeWithSelector(Marketplace.InsufficientAssetBalance.selector, 1_000 ether, 1_001 ether)
        );
        market.list(address(token), 1_001 ether, PRICE);
    }

    function test_buyZeroOrInactiveReverts() public {
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 10_000e6);
        vm.startPrank(investorB);
        vm.expectRevert(Marketplace.BadAmount.selector);
        market.buy(id, 0);
        vm.expectRevert(Marketplace.ListingInactive.selector);
        market.buy(id + 1, 1 ether);
        vm.stopPrank();
    }

    function test_cancelInactiveReverts() public {
        uint256 id = _list(10 ether);
        vm.startPrank(investorA);
        market.cancel(id);
        vm.expectRevert(Marketplace.ListingInactive.selector);
        market.cancel(id);
        vm.stopPrank();
    }
}
