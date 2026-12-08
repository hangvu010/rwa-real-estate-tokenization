// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {OrderSettlement} from "../src/OrderSettlement.sol";

/// @notice Handler driving random EIP-712 buy/sell matches, cumulative multi-step partial fills,
/// overfill/replay/cancelled rejection checks, nonce bumps, and fee/tax updates.
contract OrderSettlementHandler is Test {
    OrderSettlement public settlement;
    AssetToken public token;
    MockUSDC public usdc;
    address public admin;
    address public operator;
    address public feeRecipient;
    address public taxWallet;

    address[] public actors;
    uint256[] public actorPks;

    struct TrackedOrder {
        bytes32 orderHash;
        uint256 amount;
    }

    TrackedOrder[] public trackedOrders;
    OrderSettlement.Order[] public openBuys;
    bytes[] public openBuySigs;
    OrderSettlement.Order[] public openSells;
    bytes[] public openSellSigs;
    uint256 public nextSalt = 1;

    uint256 public ghostCost;
    uint256 public ghostFees;
    uint256 public ghostTaxes;
    uint256 public ghostSellerProceeds;
    uint256 public ghostUnexpectedSuccess;

    constructor(
        OrderSettlement settlement_,
        AssetToken token_,
        MockUSDC usdc_,
        address admin_,
        address operator_,
        address feeRecipient_,
        address taxWallet_,
        address[] memory actors_,
        uint256[] memory actorPks_
    ) {
        settlement = settlement_;
        token = token_;
        usdc = usdc_;
        admin = admin_;
        operator = operator_;
        feeRecipient = feeRecipient_;
        taxWallet = taxWallet_;
        actors = actors_;
        actorPks = actorPks_;
    }

    function trackedCount() external view returns (uint256) {
        return trackedOrders.length;
    }

    struct SettleVars {
        uint256 bIdx;
        uint256 sIdx;
        address buyer;
        address seller;
        uint256 sellAmount;
        uint256 fillAmount;
        uint256 buyAmount;
        uint256 sellPrice;
        uint256 buyPrice;
        uint256 cost;
        uint256 fee;
        uint256 tax;
        uint256 sellerBefore;
    }

    /// @notice Create a new buy/sell pair and partially (or fully) settle it; keep both orders for later cumulative fills.
    function settleRandom(
        uint256 buyerSeed,
        uint256 sellerSeed,
        uint256 amountSeed,
        uint256 fillSeed,
        uint256 sellPriceSeed,
        uint256 buyPremiumSeed
    ) external {
        SettleVars memory v;
        v.bIdx = buyerSeed % actors.length;
        v.sIdx = sellerSeed % actors.length;
        if (v.bIdx == v.sIdx) v.sIdx = (v.sIdx + 1) % actors.length;

        v.buyer = actors[v.bIdx];
        v.seller = actors[v.sIdx];
        uint256 sellerBal = token.balanceOf(v.seller);
        if (sellerBal < 1 ether) return;

        v.sellAmount = bound(amountSeed, 1 ether, sellerBal);
        // Often choose a strict partial fill so open orders stay reusable by settleExistingPair
        v.fillAmount = v.sellAmount >= 2 ether ? bound(fillSeed, 1 ether, v.sellAmount / 2) : v.sellAmount;
        v.buyAmount = bound(amountSeed, v.fillAmount, v.fillAmount + 100 ether);

        // Within default +-20% band around 50e6 => [40e6, 60e6]
        v.sellPrice = bound(sellPriceSeed, 40e6, 60e6);
        v.buyPrice = bound(buyPremiumSeed, v.sellPrice, 60e6);

        OrderSettlement.Order memory buy = OrderSettlement.Order({
            maker: v.buyer,
            assetToken: address(token),
            side: 0,
            amount: v.buyAmount,
            pricePerToken: v.buyPrice,
            expiry: uint64(block.timestamp + 1 days),
            nonce: settlement.nonces(v.buyer),
            salt: nextSalt++
        });
        OrderSettlement.Order memory sell = OrderSettlement.Order({
            maker: v.seller,
            assetToken: address(token),
            side: 1,
            amount: v.sellAmount,
            pricePerToken: v.sellPrice,
            expiry: uint64(block.timestamp + 1 days),
            nonce: settlement.nonces(v.seller),
            salt: nextSalt++
        });

        bytes memory buySig = _sign(actorPks[v.bIdx], buy);
        bytes memory sellSig = _sign(actorPks[v.sIdx], sell);
        trackedOrders.push(TrackedOrder({orderHash: settlement.hashOrder(buy), amount: buy.amount}));
        trackedOrders.push(TrackedOrder({orderHash: settlement.hashOrder(sell), amount: sell.amount}));
        openBuys.push(buy);
        openBuySigs.push(buySig);
        openSells.push(sell);
        openSellSigs.push(sellSig);

        (v.cost, v.fee, v.tax,) = settlement.quoteSettlement(v.fillAmount, v.sellPrice);
        if (v.cost == 0) return;

        vm.prank(v.buyer);
        usdc.faucet(v.cost);

        v.sellerBefore = usdc.balanceOf(v.seller);
        vm.prank(settlement.operator());
        settlement.settle(buy, buySig, sell, sellSig, v.fillAmount);

        ghostCost += v.cost;
        ghostFees += v.fee;
        ghostTaxes += v.tax;
        ghostSellerProceeds += usdc.balanceOf(v.seller) - v.sellerBefore;
    }

    function _assertOverfillReverts(uint256 bIdx, uint256 sIdx, uint256 overfill) internal {
        vm.prank(settlement.operator());
        try settlement.settle(openBuys[bIdx], openBuySigs[bIdx], openSells[sIdx], openSellSigs[sIdx], overfill) {
            ghostUnexpectedSuccess += 1;
        } catch {}
    }

    function _executeExistingSettle(uint256 bIdx, uint256 sIdx, uint256 fillAmount) internal {
        OrderSettlement.Order memory buy = openBuys[bIdx];
        OrderSettlement.Order memory sell = openSells[sIdx];
        (uint256 cost, uint256 fee, uint256 tax,) = settlement.quoteSettlement(fillAmount, sell.pricePerToken);
        if (cost == 0) return;

        vm.prank(buy.maker);
        usdc.faucet(cost);

        uint256 sellerBefore = usdc.balanceOf(sell.maker);
        vm.prank(settlement.operator());
        settlement.settle(buy, openBuySigs[bIdx], sell, openSellSigs[sIdx], fillAmount);

        ghostCost += cost;
        ghostFees += fee;
        ghostTaxes += tax;
        ghostSellerProceeds += usdc.balanceOf(sell.maker) - sellerBefore;
    }

    /// @notice Match previously signed open orders to test cumulative partial fills, and verify overfill reverts.
    function settleExistingPair(uint256 buySeed, uint256 sellSeed, uint256 fillSeed) external {
        if (openBuys.length == 0 || openSells.length == 0) return;
        uint256 bIdx = buySeed % openBuys.length;
        uint256 sIdx = sellSeed % openSells.length;

        OrderSettlement.Order memory buy = openBuys[bIdx];
        OrderSettlement.Order memory sell = openSells[sIdx];
        if (buy.maker == sell.maker || buy.pricePerToken < sell.pricePerToken) return;

        uint256 buyRem = settlement.remainingAmount(buy);
        uint256 sellRem = settlement.remainingAmount(sell);
        if (buyRem == 0 || sellRem == 0) return;

        uint256 minRem = buyRem < sellRem ? buyRem : sellRem;
        uint256 sellerBal = token.balanceOf(sell.maker);
        uint256 maxFill = sellerBal < minRem ? sellerBal : minRem;
        if (maxFill == 0) return;

        // First confirm overfill (> min(buyRem, sellRem)) always reverts
        _assertOverfillReverts(bIdx, sIdx, minRem + 1);

        _executeExistingSettle(bIdx, sIdx, bound(fillSeed, 1, maxFill));
    }

    /// @notice Attempt to replay any exhausted, cancelled, or stale-nonce order across arbitrary pairs and assert revert.
    function attemptInvalidReplay(uint256 buySeed, uint256 sellSeed, bool useBuy) external {
        if (openBuys.length == 0 || openSells.length == 0) return;
        uint256 bIdx = buySeed % openBuys.length;
        uint256 sIdx = sellSeed % openSells.length;
        OrderSettlement.Order memory buy = openBuys[bIdx];
        OrderSettlement.Order memory sell = openSells[sIdx];
        if (buy.maker == sell.maker || buy.pricePerToken < sell.pricePerToken) return;

        bool targetInvalid = useBuy ? settlement.remainingAmount(buy) == 0 : settlement.remainingAmount(sell) == 0;
        if (!targetInvalid) return;

        vm.prank(settlement.operator());
        try settlement.settle(buy, openBuySigs[bIdx], sell, openSellSigs[sIdx], 1 ether) {
            ghostUnexpectedSuccess += 1;
        } catch {}
    }

    function rotateOperator(uint256 opSeed, bool viaGrantRole) external {
        address[3] memory pool = [operator, address(0x09F), address(0x09A)];
        address nextOp = pool[opSeed % 3];
        if (viaGrantRole) {
            bytes32 role = settlement.OPERATOR_ROLE();
            vm.prank(admin);
            settlement.grantRole(role, nextOp);
        } else {
            vm.prank(admin);
            settlement.setOperator(nextOp);
        }
    }

    function cancelRandom(uint256 orderSeed, bool cancelBuy) external {
        if (cancelBuy) {
            if (openBuys.length == 0) return;
            OrderSettlement.Order memory o = openBuys[orderSeed % openBuys.length];
            if (settlement.cancelled(settlement.hashOrder(o))) return;
            vm.prank(o.maker);
            settlement.cancelOrder(o);
        } else {
            if (openSells.length == 0) return;
            OrderSettlement.Order memory o = openSells[orderSeed % openSells.length];
            if (settlement.cancelled(settlement.hashOrder(o))) return;
            vm.prank(o.maker);
            settlement.cancelOrder(o);
        }
    }

    function incrementNonceRandom(uint256 actorSeed) external {
        address actor = actors[actorSeed % actors.length];
        vm.prank(actor);
        settlement.incrementNonce();
    }

    function updateFeeAndTax(uint256 feeSeed, uint256 taxSeed) external {
        uint16 newFee = uint16(bound(feeSeed, 0, settlement.MAX_FEE_BPS()));
        uint16 newTax = uint16(bound(taxSeed, 0, settlement.MAX_TAX_BPS()));
        vm.startPrank(admin);
        settlement.setFee(newFee, feeRecipient);
        settlement.setTax(newTax, taxWallet);
        vm.stopPrank();
    }

    function _sign(uint256 pk, OrderSettlement.Order memory o) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, settlement.hashOrder(o));
        return abi.encodePacked(r, s, v);
    }
}

contract OrderSettlementInvariantTest is Test {
    IdentityRegistry registry;
    AssetToken token;
    MockUSDC usdc;
    OrderSettlement settlement;
    OrderSettlementHandler handler;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address operator = address(0x09E);
    address feeRecipient = address(0xFEE);
    address taxWallet = address(0x7A4);

    address[] actors;
    uint256[] actorPks;
    uint256 constant SUPPLY_PER_ACTOR = 200 ether;

    function setUp() public {
        vm.warp(1_800_000_000);
        registry = new IdentityRegistry(admin, compliance);
        AssetFactory factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        settlement = new OrderSettlement(
            address(usdc), address(registry), admin, operator, feeRecipient, taxWallet, address(0)
        );

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Inv Order", "INVO", "ipfs://invo"));

        for (uint256 i = 1; i <= 4; i++) {
            uint256 pk = 0x1000 + i;
            actorPks.push(pk);
            actors.push(vm.addr(pk));
        }

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        for (uint256 i = 0; i < actors.length; i++) registry.addToWhitelist(actors[i]);
        token.setComplianceRules(3000, 50, 0);
        vm.stopPrank();

        for (uint256 i = 0; i < actors.length; i++) {
            vm.prank(issuer);
            token.mint(actors[i], SUPPLY_PER_ACTOR);
            vm.startPrank(actors[i]);
            token.approve(address(settlement), type(uint256).max);
            usdc.approve(address(settlement), type(uint256).max);
            vm.stopPrank();
        }

        // 800 ether total supply * 50e6 = 40_000e6
        vm.prank(issuer);
        token.updateValuation(40_000e6);

        handler = new OrderSettlementHandler(
            settlement, token, usdc, admin, operator, feeRecipient, taxWallet, actors, actorPks
        );
        targetContract(address(handler));
    }

    /// @notice OrderSettlement never custodies any asset token or payment mUSDC.
    function invariant_contractHoldsZeroBalances() public view {
        assertEq(usdc.balanceOf(address(settlement)), 0);
        assertEq(token.balanceOf(address(settlement)), 0);
    }

    /// @notice Total asset token supply is conserved across actors with zero leaks.
    function invariant_tokensConserved() public view {
        uint256 sum = token.balanceOf(address(settlement));
        for (uint256 i = 0; i < actors.length; i++) sum += token.balanceOf(actors[i]);
        assertEq(sum, SUPPLY_PER_ACTOR * actors.length);
        assertEq(token.totalSupply(), sum);
    }

    /// @notice Every mUSDC unit paid by buyers equals seller proceeds + fee + tax.
    function invariant_paymentSplitExact() public view {
        assertEq(usdc.balanceOf(feeRecipient), handler.ghostFees());
        assertEq(usdc.balanceOf(taxWallet), handler.ghostTaxes());
        assertEq(handler.ghostSellerProceeds() + handler.ghostFees() + handler.ghostTaxes(), handler.ghostCost());
    }

    /// @notice Tracked orders never exceed their signed amount.
    function invariant_filledNeverExceedsOrderAmount() public view {
        uint256 n = handler.trackedCount();
        for (uint256 i = 0; i < n; i++) {
            (bytes32 h, uint256 amt) = handler.trackedOrders(i);
            assertLe(settlement.filled(h), amt);
        }
    }

    /// @notice Fee and tax parameters always stay within hard caps and non-zero recipients.
    function invariant_feeAndTaxWithinCaps() public view {
        assertLe(settlement.feeBps(), settlement.MAX_FEE_BPS());
        assertLe(settlement.taxBps(), settlement.MAX_TAX_BPS());
        assertTrue(settlement.feeRecipient() != address(0));
        assertTrue(settlement.taxWallet() != address(0));
    }

    /// @notice Overfills and replays of cancelled/exhausted/stale-nonce orders never succeed.
    function invariant_invalidAndOverfillNeverSucceed() public view {
        assertEq(handler.ghostUnexpectedSuccess(), 0);
    }

    /// @notice `operator()` stays in lockstep with `OPERATOR_ROLE` (unique active operator).
    function invariant_operatorMatchesRole() public view {
        address op = settlement.operator();
        bytes32 role = settlement.OPERATOR_ROLE();
        assertTrue(op != address(0));
        assertTrue(settlement.hasRole(role, op));
        address[3] memory pool = [operator, address(0x09F), address(0x09A)];
        for (uint256 i = 0; i < pool.length; i++) {
            if (pool[i] != op) assertFalse(settlement.hasRole(role, pool[i]));
        }
    }
}
