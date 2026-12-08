// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {OrderSettlement} from "../src/OrderSettlement.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {ValuationOracle} from "../src/ValuationOracle.sol";
import {SeparatedAccessControl} from "../src/SeparatedAccessControl.sol";
import {OfferingBase} from "./OfferingBase.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";

contract OrderSettlementTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    AssetToken tokenB;
    MockUSDC usdc;
    ValuationOracle oracle;
    OrderSettlement settlement;

    uint256 buyerPk = 0xB0B01;
    uint256 sellerPk = 0x5E111;
    uint256 seller2Pk = 0x5E112;
    uint256 strangerPk = 0xD00D1;
    uint256 appraiserPk = 0xA991;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address operator = address(0x09E);
    address guardian = address(0x6AD);
    address feeRecipient = address(0xFEE);
    address taxWallet = address(0x7A4);

    address buyer;
    address seller;
    address seller2;
    address stranger;
    address appraiser;

    uint256 constant U = 1e18;
    uint256 constant PRICE = 50e6;
    uint256 constant SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141;

    function setUp() public {
        buyer = vm.addr(buyerPk);
        seller = vm.addr(sellerPk);
        seller2 = vm.addr(seller2Pk);
        stranger = vm.addr(strangerPk);
        appraiser = vm.addr(appraiserPk);

        vm.warp(1_800_000_000);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        oracle = new ValuationOracle(admin, guardian, 1, 1500, 180 days);

        vm.prank(admin);
        oracle.addAppraiser(appraiser, "TDV-001", uint64(block.timestamp + 365 days));

        settlement = new OrderSettlement(
            address(usdc), address(registry), admin, operator, feeRecipient, taxWallet, address(oracle)
        );
        // Grant GUARDIAN_ROLE on OrderSettlement to guardian for emergencyRevoke test
        bytes32 guardianRole = settlement.GUARDIAN_ROLE();
        vm.prank(admin);
        settlement.grantRole(guardianRole, guardian);

        vm.startPrank(issuer);
        token = AssetToken(factory.createAsset("Binh Thanh Tower", "BTT", "ipfs://btt"));
        tokenB = AssetToken(factory.createAsset("Thu Duc Loft", "TDL", "ipfs://tdl"));
        vm.stopPrank();

        vm.startPrank(compliance);
        registry.registerInvestor(issuer, false);
        registry.registerInvestor(buyer, false);
        registry.registerInvestor(seller, false);
        registry.registerInvestor(seller2, false);
        token.setComplianceRules(3000, 50, 0);
        tokenB.setComplianceRules(3000, 50, 0);
        vm.stopPrank();

        vm.startPrank(issuer);
        token.mint(seller, 1000 * U);
        token.mint(seller2, 500 * U);
        tokenB.mint(seller, 1000 * U);
        // Total supply of token = 1500 U; valuation = 1500 * 50e6 = 75_000e6 => 50e6 per token
        token.updateValuation(75_000e6);
        vm.stopPrank();

        vm.startPrank(buyer);
        usdc.faucet(1_000_000e6);
        usdc.approve(address(settlement), type(uint256).max);
        vm.stopPrank();

        vm.startPrank(seller);
        token.approve(address(settlement), type(uint256).max);
        tokenB.approve(address(settlement), type(uint256).max);
        vm.stopPrank();

        vm.prank(seller2);
        token.approve(address(settlement), type(uint256).max);
    }

    function _buyOrder(uint256 amount, uint256 price, uint256 nonce, uint256 salt)
        internal
        view
        returns (OrderSettlement.Order memory)
    {
        return OrderSettlement.Order({
            maker: buyer,
            assetToken: address(token),
            side: 0,
            amount: amount,
            pricePerToken: price,
            expiry: uint64(block.timestamp + 1 days),
            nonce: nonce,
            salt: salt
        });
    }

    function _sellOrder(address maker_, uint256 amount, uint256 price, uint256 nonce, uint256 salt)
        internal
        view
        returns (OrderSettlement.Order memory)
    {
        return OrderSettlement.Order({
            maker: maker_,
            assetToken: address(token),
            side: 1,
            amount: amount,
            pricePerToken: price,
            expiry: uint64(block.timestamp + 1 days),
            nonce: nonce,
            salt: salt
        });
    }

    function _sign(uint256 pk, OrderSettlement.Order memory o) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, settlement.hashOrder(o));
        return abi.encodePacked(r, s, v);
    }

    // ---------------------------------------------------------------- EIP-712 & Hashing

    function test_domainSeparatorAndStructHashMatchSpec() public view {
        bytes32 expectedDomain = keccak256(
            abi.encode(
                keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
                keccak256("TTCS-RWA-OrderSettlement"),
                keccak256("1"),
                block.chainid,
                address(settlement)
            )
        );
        assertEq(settlement.domainSeparator(), expectedDomain);

        OrderSettlement.Order memory o = _buyOrder(100 * U, PRICE, 0, 1);
        bytes32 expectedStructHash = keccak256(
            abi.encode(
                settlement.ORDER_TYPEHASH(),
                o.maker,
                o.assetToken,
                o.side,
                o.amount,
                o.pricePerToken,
                o.expiry,
                o.nonce,
                o.salt
            )
        );
        assertEq(settlement.orderStructHash(o), expectedStructHash);
        bytes32 expectedDigest = keccak256(abi.encodePacked("\x19\x01", expectedDomain, expectedStructHash));
        assertEq(settlement.hashOrder(o), expectedDigest);
    }

    // ---------------------------------------------------------------- Partial & Full Fills + Money Flow

    function test_settlePartialThenRemainingAndAtomicZeroBalance() public {
        OrderSettlement.Order memory buy = _buyOrder(100 * U, 52e6, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 100 * U, 50e6, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        bytes32 buyHash = settlement.hashOrder(buy);
        bytes32 sellHash = settlement.hashOrder(sell);

        // First partial fill: 40 tokens at sell price 50e6 => cost = 2000e6
        // fee = 50 bps = 10e6; tax = 10 bps = 2e6; seller gets 1988e6
        uint256 buyerUsdcBefore = usdc.balanceOf(buyer);
        uint256 sellerUsdcBefore = usdc.balanceOf(seller);

        vm.expectEmit(true, true, true, true, address(settlement));
        emit OrderSettlement.OrderSettled(
            buyHash, sellHash, address(token), buyer, seller, 40 * U, 50e6, 2000e6, 10e6, 2e6
        );
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, 40 * U);

        assertEq(settlement.filled(buyHash), 40 * U);
        assertEq(settlement.filled(sellHash), 40 * U);
        assertEq(settlement.remainingAmount(buy), 60 * U);
        assertEq(settlement.remainingAmount(sell), 60 * U);
        assertEq(token.balanceOf(buyer), 40 * U);
        assertEq(token.balanceOf(seller), 960 * U);
        assertEq(buyerUsdcBefore - usdc.balanceOf(buyer), 2000e6);
        assertEq(usdc.balanceOf(seller) - sellerUsdcBefore, 1988e6);
        assertEq(usdc.balanceOf(feeRecipient), 10e6);
        assertEq(usdc.balanceOf(taxWallet), 2e6);
        assertEq(usdc.balanceOf(address(settlement)), 0);
        assertEq(token.balanceOf(address(settlement)), 0);

        // Second fill: remaining 60 tokens => cost = 3000e6, fee = 15e6, tax = 3e6, seller gets 2982e6
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, 60 * U);

        assertEq(settlement.filled(buyHash), 100 * U);
        assertEq(settlement.filled(sellHash), 100 * U);
        assertEq(settlement.remainingAmount(buy), 0);
        assertEq(token.balanceOf(buyer), 100 * U);
        assertEq(token.balanceOf(seller), 900 * U);
        assertEq(usdc.balanceOf(feeRecipient), 25e6);
        assertEq(usdc.balanceOf(taxWallet), 5e6);
        assertEq(usdc.balanceOf(address(settlement)), 0);
        assertEq(token.balanceOf(address(settlement)), 0);
    }

    function test_settleOneBuyAgainstTwoSells() public {
        OrderSettlement.Order memory buy = _buyOrder(100 * U, 55e6, 0, 10);
        OrderSettlement.Order memory sell1 = _sellOrder(seller, 30 * U, 50e6, 0, 11);
        OrderSettlement.Order memory sell2 = _sellOrder(seller2, 70 * U, 52e6, 0, 12);

        vm.startPrank(operator);
        settlement.settle(buy, _sign(buyerPk, buy), sell1, _sign(sellerPk, sell1), 30 * U);
        settlement.settle(buy, _sign(buyerPk, buy), sell2, _sign(seller2Pk, sell2), 70 * U);
        vm.stopPrank();

        assertEq(token.balanceOf(buyer), 100 * U);
        assertEq(settlement.filled(settlement.hashOrder(buy)), 100 * U);
        assertEq(settlement.filled(settlement.hashOrder(sell1)), 30 * U);
        assertEq(settlement.filled(settlement.hashOrder(sell2)), 70 * U);
    }

    function test_replayOrOverfillReverts() public {
        OrderSettlement.Order memory buy = _buyOrder(100 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 60 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);
        bytes32 buyHash = settlement.hashOrder(buy);
        bytes32 sellHash = settlement.hashOrder(sell);

        // Fill 60 tokens (sell fully filled, buy 60/100)
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, 60 * U);

        // Replay sell order -> exceeds remaining (0)
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.FillExceedsOrder.selector, sellHash, 1 * U, 0));
        settlement.settle(buy, buySig, sell, sellSig, 1 * U);

        // New sell order for 50, trying to fill 50 against buy (only 40 remaining) -> exceeds remaining (40)
        OrderSettlement.Order memory sell2 = _sellOrder(seller2, 50 * U, PRICE, 0, 3);
        bytes memory sell2Sig = _sign(seller2Pk, sell2);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.FillExceedsOrder.selector, buyHash, 50 * U, 40 * U));
        settlement.settle(buy, buySig, sell2, sell2Sig, 50 * U);

        // Huge fillAmount near uint256.max reverts cleanly with FillExceedsOrder instead of Panic(0x11)
        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.FillExceedsOrder.selector, buyHash, type(uint256).max, 40 * U)
        );
        settlement.settle(buy, buySig, sell2, sell2Sig, type(uint256).max);
    }

    // ---------------------------------------------------------------- Expiry, Nonce, Cancel

    function test_expiredOrderReverts() public {
        OrderSettlement.Order memory buy = _buyOrder(10 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 10 * U, PRICE, 0, 2);
        sell.expiry = uint64(block.timestamp + 100);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);
        bytes32 sellHash = settlement.hashOrder(sell);

        // Exact expiry still passes
        vm.warp(sell.expiry);
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);

        // Past expiry reverts
        vm.warp(sell.expiry + 1);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.OrderExpired.selector, sellHash, sell.expiry));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
    }

    function test_incrementNonceInvalidatesOldOrders() public {
        OrderSettlement.Order memory buy = _buyOrder(20 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 20 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        vm.expectEmit(true, false, false, true, address(settlement));
        emit OrderSettlement.NonceIncremented(buyer, 1);
        vm.prank(buyer);
        uint256 newNonce = settlement.incrementNonce();
        assertEq(newNonce, 1);
        assertEq(settlement.nonces(buyer), 1);

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InvalidOrderNonce.selector, buyer, 0, 1));
        settlement.settle(buy, buySig, sell, sellSig, 10 * U);

        // New buy order with nonce 1 succeeds
        OrderSettlement.Order memory buyNew = _buyOrder(20 * U, PRICE, 1, 3);
        bytes memory buyNewSig = _sign(buyerPk, buyNew);
        vm.prank(operator);
        settlement.settle(buyNew, buyNewSig, sell, sellSig, 10 * U);
        assertEq(token.balanceOf(buyer), 10 * U);
    }

    function test_cancelOrderBlocksSettleAndChecksMaker() public {
        OrderSettlement.Order memory buy = _buyOrder(20 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 20 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);
        bytes32 sellHash = settlement.hashOrder(sell);

        // Non-maker cannot cancel
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotMaker.selector, stranger, seller));
        settlement.cancelOrder(sell);

        // Maker cancels
        vm.expectEmit(true, true, false, false, address(settlement));
        emit OrderSettlement.OrderCancelled(sellHash, seller);
        vm.prank(seller);
        settlement.cancelOrder(sell);
        assertTrue(settlement.cancelled(sellHash));
        assertEq(settlement.remainingAmount(sell), 0);

        // Double cancel reverts
        vm.prank(seller);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.OrderAlreadyCancelled.selector, sellHash));
        settlement.cancelOrder(sell);

        // Settle reverts
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.OrderAlreadyCancelled.selector, sellHash));
        settlement.settle(buy, buySig, sell, sellSig, 10 * U);

        // Cancel still works while global contract is paused
        vm.prank(compliance);
        settlement.pause();
        bytes32 buyHash = settlement.hashOrder(buy);
        vm.prank(buyer);
        settlement.cancelOrder(buy);
        assertTrue(settlement.cancelled(buyHash));
    }

    // ---------------------------------------------------------------- Signature Checks

    function test_invalidSignaturesMalleableAndCrossDeploymentRevert() public {
        OrderSettlement.Order memory buy = _buyOrder(10 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 10 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        // 1. Wrong signer on buy
        bytes memory badBuySig = _sign(strangerPk, buy);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InvalidOrderSignature.selector, buyer, stranger));
        settlement.settle(buy, badBuySig, sell, sellSig, 10 * U);

        // 2. Wrong signer on sell
        bytes memory badSellSig = _sign(strangerPk, sell);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InvalidOrderSignature.selector, seller, stranger));
        settlement.settle(buy, buySig, sell, badSellSig, 10 * U);

        // 3. Malleable upper-half s rejected by OZ ECDSA
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(buyerPk, settlement.hashOrder(buy));
        bytes32 s2 = bytes32(SECP256K1_N - uint256(s));
        uint8 v2 = v == 27 ? 28 : 27;
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureS.selector, s2));
        settlement.settle(buy, abi.encodePacked(r, s2, v2), sell, sellSig, 10 * U);

        // 4. Bad length rejected
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureLength.selector, 64));
        settlement.settle(buy, new bytes(64), sell, sellSig, 10 * U);

        // 5. Cross-deployment signature rejected (different verifyingContract in EIP-712 domain)
        OrderSettlement other = new OrderSettlement(
            address(usdc), address(registry), admin, operator, feeRecipient, taxWallet, address(oracle)
        );
        vm.prank(operator);
        vm.expectPartialRevert(OrderSettlement.InvalidOrderSignature.selector);
        other.settle(buy, buySig, sell, sellSig, 10 * U);
    }

    // ---------------------------------------------------------------- Pair & Price Checks

    function test_orderValidationAndPriceCrossMismatch() public {
        OrderSettlement.Order memory buy = _buyOrder(10 * U, 49e6, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 10 * U, 50e6, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        // buy.pricePerToken < sell.pricePerToken
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.PriceCrossMismatch.selector, 49e6, 50e6));
        settlement.settle(buy, buySig, sell, sellSig, 10 * U);

        // Asset mismatch
        OrderSettlement.Order memory sellOtherAsset = _sellOrder(seller, 10 * U, 50e6, 0, 2);
        sellOtherAsset.assetToken = address(tokenB);
        bytes memory sellOtherSig = _sign(sellerPk, sellOtherAsset);
        vm.prank(operator);
        vm.expectRevert(OrderSettlement.AssetMismatch.selector);
        settlement.settle(buy, buySig, sellOtherAsset, sellOtherSig, 10 * U);

        // Wrong sides
        OrderSettlement.Order memory buyWrongSide = _buyOrder(10 * U, 50e6, 0, 1);
        buyWrongSide.side = 1;
        bytes memory buyWrongSig = _sign(buyerPk, buyWrongSide);
        vm.prank(operator);
        vm.expectRevert(OrderSettlement.InvalidSide.selector);
        settlement.settle(buyWrongSide, buyWrongSig, sell, sellSig, 10 * U);

        // Self-trade
        OrderSettlement.Order memory selfBuy = _buyOrder(10 * U, 50e6, 0, 1);
        selfBuy.maker = seller;
        bytes memory selfBuySig = _sign(sellerPk, selfBuy);
        vm.prank(operator);
        vm.expectRevert(OrderSettlement.SelfTrade.selector);
        settlement.settle(selfBuy, selfBuySig, sell, sellSig, 10 * U);

        // Zero fillAmount
        OrderSettlement.Order memory goodBuy = _buyOrder(10 * U, 50e6, 0, 1);
        bytes memory goodBuySig = _sign(buyerPk, goodBuy);
        vm.prank(operator);
        vm.expectRevert(OrderSettlement.BadAmount.selector);
        settlement.settle(goodBuy, goodBuySig, sell, sellSig, 0);

        // Zero sell price
        OrderSettlement.Order memory zeroPriceSell = _sellOrder(seller, 10 * U, 0, 0, 2);
        bytes memory zeroPriceSig = _sign(sellerPk, zeroPriceSell);
        vm.prank(operator);
        vm.expectRevert(OrderSettlement.BadPrice.selector);
        settlement.settle(goodBuy, goodBuySig, zeroPriceSell, zeroPriceSig, 10 * U);
    }

    // ---------------------------------------------------------------- Price Band & Oracle Fallback

    function test_priceBandDefaultAndAdminOverride() public {
        // Valuation per token = 50e6; default band = 2000 bps (20%) => [40e6, 60e6]
        OrderSettlement.Order memory buy = _buyOrder(100 * U, 65e6, 0, 1);
        bytes memory buySig = _sign(buyerPk, buy);

        // Upper boundary 60e6 passes
        OrderSettlement.Order memory sellAtMax = _sellOrder(seller, 10 * U, 60e6, 0, 10);
        bytes memory sellAtMaxSig = _sign(sellerPk, sellAtMax);
        vm.prank(operator);
        settlement.settle(buy, buySig, sellAtMax, sellAtMaxSig, 5 * U);

        // Lower boundary 40e6 passes
        OrderSettlement.Order memory sellAtMin = _sellOrder(seller, 10 * U, 40e6, 0, 11);
        bytes memory sellAtMinSig = _sign(sellerPk, sellAtMin);
        vm.prank(operator);
        settlement.settle(buy, buySig, sellAtMin, sellAtMinSig, 5 * U);

        // Above upper boundary 60e6 + 1 reverts
        OrderSettlement.Order memory sellTooHigh = _sellOrder(seller, 10 * U, 60e6 + 1, 0, 12);
        bytes memory sellTooHighSig = _sign(sellerPk, sellTooHigh);
        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OrderPriceOutsideBand.selector, address(token), 60e6 + 1, 50e6, 2000)
        );
        settlement.settle(buy, buySig, sellTooHigh, sellTooHighSig, 5 * U);

        // Below lower boundary 40e6 - 1 reverts
        OrderSettlement.Order memory sellTooLow = _sellOrder(seller, 10 * U, 40e6 - 1, 0, 13);
        bytes memory sellTooLowSig = _sign(sellerPk, sellTooLow);
        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OrderPriceOutsideBand.selector, address(token), 40e6 - 1, 50e6, 2000)
        );
        settlement.settle(buy, buySig, sellTooLow, sellTooLowSig, 5 * U);

        // Admin tightens band to 500 bps (5%) => [47.5e6, 52.5e6]
        vm.expectEmit(true, false, false, true, address(settlement));
        emit OrderSettlement.PriceBandUpdated(address(token), 500);
        vm.prank(admin);
        settlement.setPriceBandBps(address(token), 500);
        assertEq(settlement.priceBandBps(address(token)), 500);

        OrderSettlement.Order memory buyNew = _buyOrder(100 * U, 60e6, 0, 2);
        bytes memory buyNewSig = _sign(buyerPk, buyNew);
        OrderSettlement.Order memory sell53 = _sellOrder(seller, 10 * U, 53e6, 0, 14);
        bytes memory sell53Sig = _sign(sellerPk, sell53);
        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OrderPriceOutsideBand.selector, address(token), 53e6, 50e6, 500)
        );
        settlement.settle(buyNew, buyNewSig, sell53, sell53Sig, 5 * U);

        // Admin sets 0 bps (explicit override: exact valuation only)
        vm.prank(admin);
        settlement.setPriceBandBps(address(token), 0);
        assertEq(settlement.priceBandBps(address(token)), 0);
        OrderSettlement.Order memory sell50Plus1 = _sellOrder(seller, 10 * U, 50e6 + 1, 0, 15);
        bytes memory sell50Plus1Sig = _sign(sellerPk, sell50Plus1);
        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OrderPriceOutsideBand.selector, address(token), 50e6 + 1, 50e6, 0)
        );
        settlement.settle(buyNew, buyNewSig, sell50Plus1, sell50Plus1Sig, 5 * U);

        OrderSettlement.Order memory sellExact = _sellOrder(seller, 10 * U, 50e6, 0, 16);
        bytes memory sellExactSig = _sign(sellerPk, sellExact);
        vm.prank(operator);
        settlement.settle(buyNew, buyNewSig, sellExact, sellExactSig, 5 * U);
    }

    function _submitOracleAppraisal(address asset, uint256 valueUSDC, uint256 aiHigh, uint256 nonce)
        internal
        returns (uint64 validUntil)
    {
        validUntil = uint64(block.timestamp + 30 days);
        ValuationOracle.Appraisal[] memory apps = new ValuationOracle.Appraisal[](1);
        apps[0] = ValuationOracle.Appraisal({
            asset: asset,
            valueUSDC: valueUSDC,
            aiEstimateUSDC: 100_000e6,
            aiLowUSDC: 90_000e6,
            aiHighUSDC: aiHigh,
            modelHash: keccak256("model"),
            reportHash: keccak256("report"),
            reportCid: "ipfs://rep",
            issuedAt: uint64(block.timestamp),
            validUntil: validUntil,
            nonce: nonce
        });
        bytes[] memory sigs = new bytes[](1);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(appraiserPk, oracle.appraisalDigest(apps[0]));
        sigs[0] = abi.encodePacked(r, s, v);
        oracle.submitAppraisals(apps, sigs);
    }

    function test_priceBandFallsBackToOracleThenSkipsWithEvent() public {
        // tokenB has 0 AssetToken valuation and 0 oracle valuation => skips band check & emits PriceBandSkipped
        OrderSettlement.Order memory buyB = _buyOrder(10 * U, 120e6, 0, 1);
        buyB.assetToken = address(tokenB);
        OrderSettlement.Order memory sellB = _sellOrder(seller, 10 * U, 120e6, 0, 2);
        sellB.assetToken = address(tokenB);
        bytes memory buyBSig = _sign(buyerPk, buyB);
        bytes memory sellBSig = _sign(sellerPk, sellB);

        vm.expectEmit(true, false, false, true, address(settlement));
        emit OrderSettlement.PriceBandSkipped(address(tokenB), 120e6);
        vm.prank(operator);
        settlement.settle(buyB, buyBSig, sellB, sellBSig, 5 * U);

        // Now record oracle valuation for tokenB: 100_000e6 for 1000 U supply => 100e6 per token
        uint64 validUntil = _submitOracleAppraisal(address(tokenB), 100_000e6, 110_000e6, 1);

        // Default +-20% around 100e6 is [80e6, 120e6]. Price 121e6 must revert via oracle fallback!
        OrderSettlement.Order memory buyB2 = _buyOrder(10 * U, 125e6, 0, 3);
        buyB2.assetToken = address(tokenB);
        OrderSettlement.Order memory sellB2 = _sellOrder(seller, 10 * U, 121e6, 0, 4);
        sellB2.assetToken = address(tokenB);
        bytes memory buyB2Sig = _sign(buyerPk, buyB2);
        bytes memory sellB2Sig = _sign(sellerPk, sellB2);

        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OrderPriceOutsideBand.selector, address(tokenB), 121e6, 100e6, 2000)
        );
        settlement.settle(buyB2, buyB2Sig, sellB2, sellB2Sig, 5 * U);

        // Once oracle appraisal expires (> 30 days), fail closed with OracleValuationExpired (do NOT skip band!)
        vm.warp(block.timestamp + 31 days);
        OrderSettlement.Order memory buyB3 = _buyOrder(10 * U, 125e6, 0, 5);
        buyB3.assetToken = address(tokenB);
        OrderSettlement.Order memory sellB3 = _sellOrder(seller, 10 * U, 100e6, 0, 6);
        sellB3.assetToken = address(tokenB);
        bytes memory buyB3Sig = _sign(buyerPk, buyB3);
        bytes memory sellB3Sig = _sign(sellerPk, sellB3);

        vm.prank(operator);
        vm.expectRevert(
            abi.encodeWithSelector(OrderSettlement.OracleValuationExpired.selector, address(tokenB), validUntil)
        );
        settlement.settle(buyB3, buyB3Sig, sellB3, sellB3Sig, 5 * U);

        // A flagged oracle valuation (outside AI band with 1 appraiser) also fails closed with OracleValuationFlagged
        _submitOracleAppraisal(address(tokenB), 150_000e6, 110_000e6, 2);
        assertTrue(oracle.latestValuation(address(tokenB)).flagged);

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.OracleValuationFlagged.selector, address(tokenB)));
        settlement.settle(buyB3, buyB3Sig, sellB3, sellB3Sig, 5 * U);
    }

    // ---------------------------------------------------------------- Compliance, Allowances, Pause & RBAC

    function test_complianceFreezeVerifiedAndAllowancesChecked() public {
        OrderSettlement.Order memory buy = _buyOrder(10 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 10 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        // Frozen buyer reverts
        vm.prank(compliance);
        token.setFrozen(buyer, true);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.AccountFrozen.selector, buyer));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
        vm.prank(compliance);
        token.setFrozen(buyer, false);

        // De-whitelisted seller reverts
        vm.prank(compliance);
        registry.removeFromWhitelist(seller);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotVerified.selector, seller));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
        vm.prank(compliance);
        registry.addToWhitelist(seller);

        // Insufficient payment allowance
        vm.prank(buyer);
        usdc.approve(address(settlement), 100e6);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InsufficientPaymentAllowance.selector, 100e6, 250e6));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
        vm.prank(buyer);
        usdc.approve(address(settlement), type(uint256).max);

        // Insufficient asset allowance
        vm.prank(seller);
        token.approve(address(settlement), 2 * U);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InsufficientAssetAllowance.selector, 2 * U, 5 * U));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
        vm.prank(seller);
        token.approve(address(settlement), type(uint256).max);

        // Insufficient buyer mUSDC balance
        uint256 bal = usdc.balanceOf(buyer);
        vm.prank(buyer);
        usdc.transfer(stranger, bal - 10e6);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.InsufficientPayment.selector, 10e6, 250e6));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
    }

    function test_lockedTokensCannotBeSoldUntilLockupEnds() public {
        uint256 lockedSellerPk = 0x5E119;
        address lockedSeller = vm.addr(lockedSellerPk);

        vm.startPrank(compliance);
        registry.registerInvestor(lockedSeller, false);
        token.setComplianceRules(3000, 50, 7 days);
        vm.stopPrank();

        // Mint from issuer triggers lockupPeriod (7 days)
        vm.prank(issuer);
        token.mint(lockedSeller, 100 * U);
        uint64 until = token.lockedUntil(lockedSeller);
        assertGt(until, uint64(block.timestamp));

        vm.prank(lockedSeller);
        token.approve(address(settlement), type(uint256).max);

        OrderSettlement.Order memory buy = _buyOrder(50 * U, PRICE, 0, 77);
        OrderSettlement.Order memory sell = _sellOrder(lockedSeller, 50 * U, PRICE, 0, 78);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(lockedSellerPk, sell);

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, lockedSeller, until));
        settlement.settle(buy, buySig, sell, sellSig, 50 * U);

        // After lockup expires, settlement succeeds
        vm.warp(until);
        OrderSettlement.Order memory buyAfter = _buyOrder(50 * U, PRICE, 0, 79);
        OrderSettlement.Order memory sellAfter = _sellOrder(lockedSeller, 50 * U, PRICE, 0, 80);
        buyAfter.expiry = uint64(block.timestamp + 1 days);
        sellAfter.expiry = uint64(block.timestamp + 1 days);
        bytes memory buyAfterSig = _sign(buyerPk, buyAfter);
        bytes memory sellAfterSig = _sign(lockedSellerPk, sellAfter);

        vm.prank(operator);
        settlement.settle(buyAfter, buyAfterSig, sellAfter, sellAfterSig, 50 * U);
        assertEq(token.balanceOf(buyer), 50 * U);
    }

    function test_pausePerAssetAndGlobalAndAccessControl() public {
        OrderSettlement.Order memory buy = _buyOrder(10 * U, PRICE, 0, 1);
        OrderSettlement.Order memory sell = _sellOrder(seller, 10 * U, PRICE, 0, 2);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);

        // Only operator calls settle
        bytes32 opRole = settlement.OPERATOR_ROLE();
        address[4] memory nonOperators = [admin, compliance, buyer, stranger];
        for (uint256 i = 0; i < nonOperators.length; i++) {
            vm.prank(nonOperators[i]);
            vm.expectRevert(
                abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, nonOperators[i], opRole)
            );
            settlement.settle(buy, buySig, sell, sellSig, 5 * U);
        }

        // Only compliance pauses/unpauses global and per-asset
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotCompliance.selector, admin));
        settlement.pause();

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotCompliance.selector, admin));
        settlement.unpause();

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotCompliance.selector, operator));
        settlement.setTradingPaused(address(token), true);

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.NotCompliance.selector, operator));
        settlement.setTradingPaused(address(token), false);

        // Per-asset pause blocks token, allows tokenB
        vm.expectEmit(true, false, true, true, address(settlement));
        emit OrderSettlement.TradingPausedUpdated(address(token), true, compliance);
        vm.prank(compliance);
        settlement.setTradingPaused(address(token), true);

        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.TradingPaused.selector, address(token)));
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);

        OrderSettlement.Order memory buyB = _buyOrder(10 * U, PRICE, 0, 3);
        buyB.assetToken = address(tokenB);
        OrderSettlement.Order memory sellB = _sellOrder(seller, 10 * U, PRICE, 0, 4);
        sellB.assetToken = address(tokenB);
        bytes memory buyBSig = _sign(buyerPk, buyB);
        bytes memory sellBSig = _sign(sellerPk, sellB);
        vm.prank(operator);
        settlement.settle(buyB, buyBSig, sellB, sellBSig, 5 * U);

        vm.prank(compliance);
        settlement.setTradingPaused(address(token), false);

        // Global pause blocks everything
        vm.prank(compliance);
        settlement.pause();
        vm.prank(operator);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);

        vm.prank(compliance);
        settlement.unpause();
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, 5 * U);
    }

    function test_adminParamsAndSeparatedAccessControl() public {
        bytes32 adminRole = settlement.DEFAULT_ADMIN_ROLE();
        bytes32 opRole = settlement.OPERATOR_ROLE();

        // Non-admin cannot change fee/tax/band/operator/oracle
        vm.startPrank(compliance);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, compliance, adminRole)
        );
        settlement.setFee(100, feeRecipient);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, compliance, adminRole)
        );
        settlement.setTax(20, taxWallet);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, compliance, adminRole)
        );
        settlement.setPriceBandBps(address(token), 1000);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, compliance, adminRole)
        );
        settlement.setOperator(stranger);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, compliance, adminRole)
        );
        settlement.setValuationOracle(address(0));
        vm.stopPrank();

        // Bounds checked
        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.FeeTooHigh.selector, 501, 500));
        settlement.setFee(501, feeRecipient);

        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.TaxTooHigh.selector, 1001, 1000));
        settlement.setTax(1001, taxWallet);

        vm.expectRevert(abi.encodeWithSelector(OrderSettlement.PriceBandTooHigh.selector, 10_001, 10_000));
        settlement.setPriceBandBps(address(token), 10_001);

        vm.expectRevert(OrderSettlement.ZeroAddress.selector);
        settlement.setOperator(address(0));

        // Admin cannot become operator (SeparatedAccessControl) and failed call leaves existing operator intact
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, admin, opRole));
        settlement.setOperator(admin);
        assertEq(settlement.operator(), operator);
        assertTrue(settlement.hasRole(opRole, operator));

        // Rotating operator revokes old operator and grants new operator
        address newOp = address(0x09F);
        settlement.setOperator(newOp);
        assertFalse(settlement.hasRole(opRole, operator));
        assertTrue(settlement.hasRole(opRole, newOp));
        assertEq(settlement.operator(), newOp);

        // Direct grantRole(OPERATOR_ROLE, op3) also revokes previous operator and syncs operator()
        address op3 = address(0x09A);
        settlement.grantRole(opRole, op3);
        assertFalse(settlement.hasRole(opRole, newOp));
        assertTrue(settlement.hasRole(opRole, op3));
        assertEq(settlement.operator(), op3);
        vm.stopPrank();

        // Guardian emergencyRevoke revokes operator immediately AND resets operator() to address(0)
        vm.prank(guardian);
        settlement.emergencyRevoke(opRole, op3);
        assertFalse(settlement.hasRole(opRole, op3));
        assertEq(settlement.operator(), address(0));

        // Admin revokeRole and operator renounceRole also keep operator() synced
        vm.prank(admin);
        settlement.setOperator(newOp);
        assertEq(settlement.operator(), newOp);
        vm.prank(admin);
        settlement.revokeRole(opRole, newOp);
        assertEq(settlement.operator(), address(0));

        vm.prank(admin);
        settlement.setOperator(operator);
        vm.prank(operator);
        settlement.renounceRole(opRole, operator);
        assertEq(settlement.operator(), address(0));
    }

    function test_smallCostRoundingDownMatchesSpec() public view {
        // 0.5% fee + 0.1% tax rounded down per spec:
        // cost = 999 raw mUSDC => fee = 4, tax = 0, sellerProceeds = 995
        (uint256 cost, uint256 fee, uint256 tax, uint256 proceeds) = settlement.quoteSettlement(1e18, 999);
        assertEq(cost, 999);
        assertEq(fee, 4);
        assertEq(tax, 0);
        assertEq(proceeds, 995);

        // cost = 100 raw mUSDC => fee = 0, tax = 0, sellerProceeds = 100
        (cost, fee, tax, proceeds) = settlement.quoteSettlement(1e18, 100);
        assertEq(cost, 100);
        assertEq(fee, 0);
        assertEq(tax, 0);
        assertEq(proceeds, 100);
    }

    function _executeFuzzSettle(uint256 fillAmount, uint256 price) internal {
        OrderSettlement.Order memory buy = _buyOrder(fillAmount, price, 0, 999);
        OrderSettlement.Order memory sell = _sellOrder(seller, fillAmount, price, 0, 1000);
        bytes memory buySig = _sign(buyerPk, buy);
        bytes memory sellSig = _sign(sellerPk, sell);
        vm.prank(operator);
        settlement.settle(buy, buySig, sell, sellSig, fillAmount);
    }

    function testFuzz_feeTaxRoundingAndZeroBalance(uint256 fillAmount, uint256 price, uint16 feeBps_, uint16 taxBps_)
        public
    {
        fillAmount = bound(fillAmount, 1 ether, 500 ether);
        price = bound(price, 40e6, 60e6);
        feeBps_ = uint16(bound(feeBps_, 0, 500));
        taxBps_ = uint16(bound(taxBps_, 0, 1000));

        vm.startPrank(admin);
        settlement.setFee(feeBps_, feeRecipient);
        settlement.setTax(taxBps_, taxWallet);
        vm.stopPrank();

        uint256 buyerBefore = usdc.balanceOf(buyer);
        uint256 sellerBefore = usdc.balanceOf(seller);
        uint256 feeBefore = usdc.balanceOf(feeRecipient);
        uint256 taxBefore = usdc.balanceOf(taxWallet);

        _executeFuzzSettle(fillAmount, price);

        uint256 cost = (fillAmount * price) / 1e18;
        assertEq(buyerBefore - usdc.balanceOf(buyer), cost);
        uint256 sellerGot = usdc.balanceOf(seller) - sellerBefore;
        uint256 feeGot = usdc.balanceOf(feeRecipient) - feeBefore;
        uint256 taxGot = usdc.balanceOf(taxWallet) - taxBefore;

        assertEq(sellerGot + feeGot + taxGot, cost);
        assertEq(feeGot, (cost * feeBps_) / 10_000);
        assertEq(taxGot, (cost * taxBps_) / 10_000);
        assertEq(usdc.balanceOf(address(settlement)), 0);
        assertEq(token.balanceOf(address(settlement)), 0);
    }
}

/// @notice NQ05 (foreignOnly) and ONCHAINID compliance tests for OrderSettlement.
contract OrderSettlementNq05OnchainIdTest is OfferingBase {
    OrderSettlement settlement;
    address operator = address(0x09E);

    uint256 domesticBuyerPk = 0xD0A1;
    uint256 foreignBuyerPk = 0xF0B1;
    uint256 foreignSellerPk = 0xF051;
    address domesticBuyer;
    address foreignBuyer;
    address foreignSeller;

    function setUp() public {
        domesticBuyer = vm.addr(domesticBuyerPk);
        foreignBuyer = vm.addr(foreignBuyerPk);
        foreignSeller = vm.addr(foreignSellerPk);

        _deployOffering();
        _onboard(domesticBuyer, 2, ClaimTopics.VIETNAM);
        _onboard(foreignBuyer, 2, 840);
        _onboard(foreignSeller, 2, 410);

        settlement = new OrderSettlement(
            address(usdc), address(idRegistry), admin, operator, feeRecipient, address(0x7A4), address(0)
        );

        // Fund buyers with mUSDC and approve OrderSettlement
        address[2] memory buyers = [domesticBuyer, foreignBuyer];
        for (uint256 i = 0; i < buyers.length; i++) {
            vm.startPrank(buyers[i]);
            usdc.faucet(1_000_000e6);
            usdc.approve(address(settlement), type(uint256).max);
            vm.stopPrank();
        }

        // Complete an offering so foreignSeller holds unlocked offering tokens and token has 100% foreignCap
        vm.prank(compliance);
        token.setComplianceRules(10_000, 50, 0);

        OfferingEscrow.Terms memory t = _terms();
        t.softCap = 100 * U;
        t.retainedAmount = 0;
        t.retainedReceiver = address(0);
        uint256 id = _create(t);
        vm.warp(t.opensAt);
        _fund(foreignSeller);
        _buy(foreignSeller, id, 200);
        vm.warp(t.closesAt);
        escrow.finalize(id);
        escrow.settle(id, 50);

        vm.prank(foreignSeller);
        token.approve(address(settlement), type(uint256).max);
    }

    function _signOrder(uint256 pk, OrderSettlement.Order memory o) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, settlement.hashOrder(o));
        return abi.encodePacked(r, s, v);
    }

    function test_nq05ForeignOnlyBlocksDomesticBuyerAllowsForeignBuyer() public {
        vm.prank(compliance);
        token.setForeignOnly(true);

        OrderSettlement.Order memory sell = OrderSettlement.Order({
            maker: foreignSeller,
            assetToken: address(token),
            side: 1,
            amount: 50 * U,
            pricePerToken: 50e6,
            expiry: uint64(block.timestamp + 1 days),
            nonce: 0,
            salt: 1
        });
        bytes memory sellSig = _signOrder(foreignSellerPk, sell);

        // Domestic buyer is verified via ONCHAINID, but NQ05 blocks transfer to domestic wallet
        OrderSettlement.Order memory domBuy = OrderSettlement.Order({
            maker: domesticBuyer,
            assetToken: address(token),
            side: 0,
            amount: 50 * U,
            pricePerToken: 50e6,
            expiry: uint64(block.timestamp + 1 days),
            nonce: 0,
            salt: 2
        });

        bytes memory domBuySig = _signOrder(domesticBuyerPk, domBuy);
        vm.prank(operator);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotForeignResident.selector, domesticBuyer));
        settlement.settle(domBuy, domBuySig, sell, sellSig, 10 * U);

        // Foreign buyer succeeds
        OrderSettlement.Order memory forBuy = OrderSettlement.Order({
            maker: foreignBuyer,
            assetToken: address(token),
            side: 0,
            amount: 50 * U,
            pricePerToken: 50e6,
            expiry: uint64(block.timestamp + 1 days),
            nonce: 0,
            salt: 3
        });
        bytes memory forBuySig = _signOrder(foreignBuyerPk, forBuy);

        vm.prank(operator);
        settlement.settle(forBuy, forBuySig, sell, sellSig, 25 * U);
        assertEq(token.balanceOf(foreignBuyer), 25 * U);
        assertEq(token.balanceOf(foreignSeller), 175 * U);
        assertEq(token.balanceOf(address(settlement)), 0);
        assertEq(usdc.balanceOf(address(settlement)), 0);
    }
}
