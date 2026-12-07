// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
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
    address treasury = address(0xFEE);

    uint256 constant PRICE = 50e6; // 50 USDC per whole token

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        market = new Marketplace(address(usdc), address(registry), admin, treasury, 0);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can Ho Demo", "CHD", "ipfs://demo"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        registry.addToWhitelist(investorB);
        // Escrow: the marketplace receives AssetToken, so it must pass the token's KYC check.
        registry.addToWhitelist(address(market));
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

    function _remaining(uint256 id) internal view returns (uint256 remaining, bool active) {
        (,, remaining,, active,) = market.listings(id);
    }

    // ------------------------------------------------------------------ escrow

    function test_listMovesTokensIntoEscrow() public {
        uint256 id = _list(100 ether);
        assertEq(token.balanceOf(investorA), 900 ether);
        assertEq(token.balanceOf(address(market)), 100 ether);
        assertEq(market.escrowed(address(token)), 100 ether);
        (address seller, address asset, uint256 remaining, uint256 price, bool active, uint16 fee) = market.listings(id);
        assertEq(seller, investorA);
        assertEq(asset, address(token));
        assertEq(remaining, 100 ether);
        assertEq(price, PRICE);
        assertTrue(active);
        assertEq(fee, 0);
    }

    function test_listRequiresWhitelistedMarketplace() public {
        Marketplace unlisted = new Marketplace(address(usdc), address(registry), admin, treasury, 0);
        vm.prank(investorA);
        token.approve(address(unlisted), type(uint256).max);
        vm.prank(investorA);
        vm.expectRevert(Marketplace.MarketplaceNotVerified.selector);
        unlisted.list(address(token), 1 ether, PRICE);
    }

    function test_sellerCannotSpendEscrowedTokensTwice() public {
        _list(600 ether);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.InsufficientAssetBalance.selector, 400 ether, 500 ether));
        market.list(address(token), 500 ether, PRICE);
    }

    function test_partialFillThenRemainder() public {
        uint256 id = _list(100 ether);
        _fundBuyer(investorB, 10_000e6);

        vm.prank(investorB);
        market.buy(id, 40 ether);

        (uint256 remaining, bool active) = _remaining(id);
        assertEq(remaining, 60 ether);
        assertTrue(active);
        assertEq(token.balanceOf(investorA), 900 ether);
        assertEq(token.balanceOf(address(market)), 60 ether);
        assertEq(token.balanceOf(investorB), 40 ether);
        assertEq(usdc.balanceOf(investorB), 10_000e6 - 40 * 50e6);
        assertEq(usdc.balanceOf(investorA), 40 * 50e6);

        vm.prank(investorB);
        market.buy(id, 60 ether);
        (uint256 left, bool still) = _remaining(id);
        assertEq(left, 0);
        assertFalse(still);
        assertEq(token.balanceOf(investorB), 100 ether);
        assertEq(market.escrowed(address(token)), 0);
    }

    function test_cancelReturnsEscrowToSeller() public {
        uint256 id = _list(100 ether);
        _fundBuyer(investorB, 10_000e6);
        vm.prank(investorB);
        market.buy(id, 30 ether);

        vm.expectEmit(true, true, false, true, address(market));
        emit Marketplace.Cancelled(id, investorA, 70 ether);
        vm.prank(investorA);
        market.cancel(id);
        (uint256 remaining, bool active) = _remaining(id);
        assertFalse(active);
        assertEq(remaining, 0);
        assertEq(token.balanceOf(investorA), 970 ether);
        assertEq(token.balanceOf(address(market)), 0);
        assertEq(market.escrowed(address(token)), 0);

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

    function test_frozenSellerCannotCancelUntilUnfrozen() public {
        uint256 id = _list(10 ether);
        vm.prank(compliance);
        token.setFrozen(investorA, true);
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.AccountFrozen.selector, investorA));
        market.cancel(id);
        vm.prank(compliance);
        token.setFrozen(investorA, false);
        vm.prank(investorA);
        market.cancel(id);
        assertEq(token.balanceOf(investorA), 1_000 ether);
    }

    function test_pausedTokenBlocksBuyAndCancel() public {
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 1_000e6);
        vm.prank(admin);
        token.pause();
        vm.prank(investorB);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        market.buy(id, 1 ether);
        vm.prank(investorA);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        market.cancel(id);
        assertEq(usdc.balanceOf(investorB), 1_000e6, "atomic: no payment without delivery");
    }

    function test_frozenMarketplaceBlocksFills() public {
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 1_000e6);
        vm.prank(compliance);
        token.setFrozen(address(market), true);
        vm.prank(investorB);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.AccountFrozen.selector, address(market)));
        market.buy(id, 1 ether);
        assertEq(usdc.balanceOf(investorB), 1_000e6);
    }

    // ------------------------------------------------------------------ compliance (unchanged)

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

    function test_sellerCannotBuyOwnListing() public {
        uint256 id = _list(10 ether);
        _fundBuyer(investorA, 10_000e6);
        vm.prank(investorA);
        vm.expectRevert(Marketplace.SelfTrade.selector);
        market.buy(id, 1 ether);
    }

    function test_reentrancyOnPaymentIsBlocked() public {
        ReenteringUSDC evil = new ReenteringUSDC();
        Marketplace guarded = new Marketplace(address(evil), address(registry), admin, treasury, 0);
        vm.prank(compliance);
        registry.addToWhitelist(address(guarded));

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
        assertEq(token.balanceOf(address(guarded)), 10 ether);
    }

    function test_quoteRoundsUp() public view {
        assertEq(market.quote(1, 1), 1);
        assertEq(market.quote(10 ether, PRICE), 10 * PRICE);
        assertEq(market.quote(0, PRICE), 0);
    }

    function test_constructorRejectsZero() public {
        vm.expectRevert(bytes("addr=0"));
        new Marketplace(address(0), address(registry), admin, treasury, 0);
        vm.expectRevert(bytes("addr=0"));
        new Marketplace(address(usdc), address(0), admin, treasury, 0);
        vm.expectRevert(bytes("addr=0"));
        new Marketplace(address(usdc), address(registry), address(0), treasury, 0);
        vm.expectRevert(Marketplace.BadFeeRecipient.selector);
        new Marketplace(address(usdc), address(registry), admin, address(0), 0);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.FeeTooHigh.selector, 501, 500));
        new Marketplace(address(usdc), address(registry), admin, treasury, 501);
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

    // ------------------------------------------------------------------ fee

    function test_feeIsTakenFromSellerProceeds() public {
        vm.prank(admin);
        market.setFee(250, treasury); // 2.5%
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 10_000e6);

        uint256 cost = 10 * PRICE;
        uint256 fee = cost * 250 / 10_000;
        vm.expectEmit(true, true, false, true, address(market));
        emit Marketplace.FeeCharged(id, treasury, fee);
        vm.prank(investorB);
        market.buy(id, 10 ether);

        assertEq(usdc.balanceOf(investorB), 10_000e6 - cost, "buyer pays the quoted price");
        assertEq(usdc.balanceOf(investorA), cost - fee);
        assertEq(usdc.balanceOf(treasury), fee);
        assertEq(market.feeOf(cost, 250), fee);
    }

    function test_feeIsFixedAtListingTime() public {
        uint256 id = _list(10 ether); // listed at 0 bps
        vm.prank(admin);
        market.setFee(500, treasury);
        _fundBuyer(investorB, 10_000e6);
        vm.prank(investorB);
        market.buy(id, 10 ether);
        assertEq(usdc.balanceOf(investorA), 10 * PRICE);
        assertEq(usdc.balanceOf(treasury), 0);

        uint256 id2 = _list(10 ether);
        (,,,,, uint16 fee2) = market.listings(id2);
        assertEq(fee2, 500);
    }

    function test_setFeeOnlyAdminAndCapped() public {
        bytes32 adminRole = market.DEFAULT_ADMIN_ROLE();
        vm.prank(investorA);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, investorA, adminRole)
        );
        market.setFee(100, investorA);

        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(Marketplace.FeeTooHigh.selector, 501, 500));
        market.setFee(501, treasury);
        vm.expectRevert(Marketplace.BadFeeRecipient.selector);
        market.setFee(100, address(0));
        vm.expectEmit(true, false, false, true, address(market));
        emit Marketplace.FeeUpdated(stranger, 500);
        market.setFee(500, stranger);
        vm.stopPrank();
        assertEq(market.feeBps(), 500);
        assertEq(market.feeRecipient(), stranger);
    }

    function test_tinyFillFeeRoundsDown() public {
        vm.prank(admin);
        market.setFee(500, treasury);
        uint256 id = _list(10 ether);
        _fundBuyer(investorB, 10_000e6);
        vm.prank(investorB);
        market.buy(id, 1); // cost rounds up to 1 raw unit, fee floors to 0
        assertEq(usdc.balanceOf(investorA), 1);
        assertEq(usdc.balanceOf(treasury), 0);
    }

    /// Property: whatever the fill and fee, buyer pays exactly quote(), seller + fee == cost,
    /// fee <= cap, and tokens move only between escrow and buyer.
    function testFuzz_fillConservesValue(uint96 listAmt, uint96 fillAmt, uint32 price, uint16 bps) public {
        listAmt = uint96(bound(listAmt, 1, 1_000 ether));
        fillAmt = uint96(bound(fillAmt, 1, listAmt));
        price = uint32(bound(price, 1, 1_000_000e6 > type(uint32).max ? type(uint32).max : 1_000_000e6));
        bps = uint16(bound(bps, 0, market.MAX_FEE_BPS()));
        vm.prank(admin);
        market.setFee(bps, treasury);
        vm.prank(investorA);
        uint256 id = market.list(address(token), listAmt, price);

        uint256 cost = market.quote(fillAmt, price);
        vm.assume(cost > 0);
        _fundBuyer(investorB, cost);
        vm.prank(investorB);
        market.buy(id, fillAmt);

        uint256 fee = usdc.balanceOf(treasury);
        assertEq(usdc.balanceOf(investorB), 0);
        assertEq(usdc.balanceOf(investorA) + fee, cost);
        assertLe(fee * 10_000, cost * market.MAX_FEE_BPS());
        assertEq(token.balanceOf(investorB), fillAmt);
        assertEq(token.balanceOf(address(market)), listAmt - fillAmt);
        assertEq(token.balanceOf(investorA), 1_000 ether - listAmt);
    }
}
