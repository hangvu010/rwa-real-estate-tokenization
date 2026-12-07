// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Marketplace} from "../src/Marketplace.sol";

/// Random list / buy / cancel / fee changes by a few verified actors.
contract MarketHandler is Test {
    Marketplace public market;
    AssetToken public token;
    MockUSDC public usdc;
    address public admin;
    address public treasury;
    address[] public actors;

    uint256[] public ids;
    uint256 public ghostFees;
    uint256 public ghostPaid; // all USDC buyers paid
    uint256 public ghostSellerProceeds;

    constructor(Marketplace m, AssetToken t, MockUSDC u, address admin_, address treasury_, address[] memory a) {
        market = m;
        token = t;
        usdc = u;
        admin = admin_;
        treasury = treasury_;
        actors = a;
    }

    function idCount() external view returns (uint256) {
        return ids.length;
    }

    function list(uint256 actorSeed, uint256 amount, uint256 price) external {
        address seller = actors[actorSeed % actors.length];
        uint256 bal = token.balanceOf(seller);
        if (bal == 0) return;
        amount = bound(amount, 1, bal);
        price = bound(price, 1, 1_000e6);
        vm.prank(seller);
        ids.push(market.list(address(token), amount, price));
    }

    function buy(uint256 actorSeed, uint256 idSeed, uint256 amount) external {
        if (ids.length == 0) return;
        uint256 id = ids[idSeed % ids.length];
        (address seller,, uint256 remaining, uint256 price, bool active, uint16 bps) = market.listings(id);
        if (!active) return;
        address buyer = actors[actorSeed % actors.length];
        if (buyer == seller) return;
        amount = bound(amount, 1, remaining);
        uint256 cost = market.quote(amount, price);
        uint256 sellerBefore = usdc.balanceOf(seller);
        vm.startPrank(buyer);
        usdc.faucet(cost);
        market.buy(id, amount);
        vm.stopPrank();
        uint256 fee = market.feeOf(cost, bps);
        ghostFees += fee;
        ghostPaid += cost;
        ghostSellerProceeds += usdc.balanceOf(seller) - sellerBefore;
    }

    function cancel(uint256 idSeed) external {
        if (ids.length == 0) return;
        uint256 id = ids[idSeed % ids.length];
        (address seller,,,, bool active,) = market.listings(id);
        if (!active) return;
        vm.prank(seller);
        market.cancel(id);
    }

    function setFee(uint256 bps) external {
        bps = bound(bps, 0, market.MAX_FEE_BPS());
        vm.prank(admin);
        market.setFee(uint16(bps), treasury);
    }
}

contract MarketplaceInvariantTest is Test {
    IdentityRegistry registry;
    AssetToken token;
    MockUSDC usdc;
    Marketplace market;
    MarketHandler handler;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address treasury = address(0xFEE);
    address[] actors;
    uint256 constant SUPPLY_PER_ACTOR = 100 ether;

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        AssetFactory factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        market = new Marketplace(address(usdc), address(registry), admin, treasury, 100);
        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Inv", "INV", "ipfs://inv"));

        actors.push(address(0x1001));
        actors.push(address(0x1002));
        actors.push(address(0x1003));
        actors.push(address(0x1004));
        vm.startPrank(compliance);
        registry.addToWhitelist(address(market));
        for (uint256 i = 0; i < actors.length; i++) registry.addToWhitelist(actors[i]);
        vm.stopPrank();
        for (uint256 i = 0; i < actors.length; i++) {
            vm.prank(issuer);
            token.mint(actors[i], SUPPLY_PER_ACTOR);
            vm.startPrank(actors[i]);
            token.approve(address(market), type(uint256).max);
            usdc.approve(address(market), type(uint256).max);
            vm.stopPrank();
        }
        handler = new MarketHandler(market, token, usdc, admin, treasury, actors);
        targetContract(address(handler));
    }

    /// Escrow is fully backed: the marketplace holds exactly what active listings still offer.
    function invariant_escrowMatchesActiveListings() public view {
        uint256 open;
        for (uint256 i = 0; i < handler.idCount(); i++) {
            (,, uint256 remaining,, bool active,) = market.listings(handler.ids(i));
            if (active) open += remaining;
            else assertEq(remaining, 0, "inactive listing keeps no remainder");
        }
        assertEq(token.balanceOf(address(market)), open);
        assertEq(market.escrowed(address(token)), open);
    }

    /// No token is created or lost: actors + escrow always hold the whole supply.
    function invariant_tokensConserved() public view {
        uint256 sum = token.balanceOf(address(market));
        for (uint256 i = 0; i < actors.length; i++) sum += token.balanceOf(actors[i]);
        assertEq(sum, SUPPLY_PER_ACTOR * actors.length);
        assertEq(token.totalSupply(), sum);
    }

    /// Every USDC a buyer paid went to the seller or the fee recipient; the market keeps none.
    function invariant_paymentSplitExact() public view {
        assertEq(usdc.balanceOf(address(market)), 0);
        assertEq(usdc.balanceOf(treasury), handler.ghostFees());
        assertEq(handler.ghostSellerProceeds() + handler.ghostFees(), handler.ghostPaid());
        assertLe(handler.ghostFees() * 10_000, handler.ghostPaid() * market.MAX_FEE_BPS());
    }

    /// Fee setting never exceeds the hard cap.
    function invariant_feeCapped() public view {
        assertLe(market.feeBps(), market.MAX_FEE_BPS());
        assertTrue(market.feeRecipient() != address(0));
    }
}
