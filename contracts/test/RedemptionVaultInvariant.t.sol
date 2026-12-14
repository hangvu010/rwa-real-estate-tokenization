// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";
import {RedemptionVault} from "../src/RedemptionVault.sol";

/// Random tender / finalize / claim / reclaim for one oversubscribed buyback.
contract BuybackHandler is Test {
    RedemptionVault public vault;
    AssetToken public token;
    MockUSDC public usdc;
    uint256 public id;
    address public issuer;
    address[] public actors;

    uint256 public ghostFunded;
    uint256 public ghostPaidOut;
    uint256 public ghostBurned;
    uint256 public ghostAcceptedClaimed;
    uint256 public ghostSurplusReclaimed;

    constructor(
        RedemptionVault v,
        AssetToken t,
        MockUSDC u,
        uint256 id_,
        address issuer_,
        address[] memory a,
        uint256 funded_
    ) {
        vault = v;
        token = t;
        usdc = u;
        id = id_;
        issuer = issuer_;
        actors = a;
        ghostFunded = funded_;
    }

    function tender(uint256 who, uint256 amount) external {
        address a = actors[who % actors.length];
        uint256 bal = token.balanceOf(a);
        if (bal == 0) return;
        amount = bound(amount, 1, bal);
        amount = (amount / 1e18) * 1e18;
        if (amount == 0) return;
        vm.prank(a);
        try vault.tender(id, amount) {} catch {}
    }

    function finalize() external {
        try vault.finalizeBuyback(id) {} catch {}
    }

    function claim(uint256 who) external {
        address a = actors[who % actors.length];
        uint256 tenderedAmt = vault.tendered(id, a);
        if (tenderedAmt == 0 || vault.claimed(id, a)) return;

        (,,,,,,, uint256 ratio,,, bool finalized,) = vault.buybacks(id);
        if (!finalized) return;

        uint256 accepted = (tenderedAmt * ratio) / 1e18;
        accepted = (accepted / 1e18) * 1e18;
        uint256 usdcBefore = usdc.balanceOf(a);
        uint256 supplyBefore = token.totalSupply();

        vm.prank(a);
        try vault.claimBuyback(id) {
            ghostPaidOut += usdc.balanceOf(a) - usdcBefore;
            ghostBurned += supplyBefore - token.totalSupply();
            ghostAcceptedClaimed += accepted;
        } catch {}
    }

    function reclaim() external {
        uint256 before = usdc.balanceOf(issuer);
        try vault.reclaimBuybackSurplus(id) {
            ghostSurplusReclaimed += usdc.balanceOf(issuer) - before;
        } catch {}
    }

    function warp(uint256 secs) external {
        vm.warp(block.timestamp + bound(secs, 1 hours, 10 days));
    }
}

/// Random redeem / warp / sweep after a funded liquidation.
contract LiquidationHandler is Test {
    RedemptionVault public vault;
    AssetToken public token;
    MockUSDC public usdc;
    address public spv;
    address[] public actors;

    uint256 public ghostProceeds;
    uint256 public ghostPaidOut;
    uint256 public ghostBurned;
    uint256 public ghostSwept;

    constructor(
        RedemptionVault v,
        AssetToken t,
        MockUSDC u,
        address spv_,
        address[] memory a,
        uint256 proceeds_
    ) {
        vault = v;
        token = t;
        usdc = u;
        spv = spv_;
        actors = a;
        ghostProceeds = proceeds_;
    }

    function redeem(uint256 who, uint256 amount) external {
        address a = actors[who % actors.length];
        uint256 bal = token.balanceOf(a);
        if (bal == 0) return;
        amount = bound(amount, 1, bal);
        amount = (amount / 1e18) * 1e18;
        if (amount == 0) return;

        uint256 usdcBefore = usdc.balanceOf(a);
        uint256 supplyBefore = token.totalSupply();
        vm.prank(a);
        try vault.redeem(address(token), amount) {
            ghostPaidOut += usdc.balanceOf(a) - usdcBefore;
            ghostBurned += supplyBefore - token.totalSupply();
        } catch {}
    }

    function warp(uint256 secs) external {
        vm.warp(block.timestamp + bound(secs, 1 hours, 40 days));
    }

    function sweep() external {
        uint256 before = usdc.balanceOf(spv);
        try vault.sweepLiquidation(address(token)) {
            ghostSwept += usdc.balanceOf(spv) - before;
        } catch {}
    }
}

contract RedemptionVaultBuybackInvariant is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    RedemptionVault vault;
    BuybackHandler handler;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address alice = address(0xA11CE);
    address bob = address(0xB0B);
    address carol = address(0xCA201);

    uint256 id;

    function setUp() public {
        vm.warp(1_800_000_000);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        vault = new RedemptionVault(address(usdc), admin);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Invariant Apt", "INV", "ipfs://inv"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(alice);
        registry.addToWhitelist(bob);
        registry.addToWhitelist(carol);
        registry.addToWhitelist(address(vault));
        vm.stopPrank();

        bytes32 burner = token.BURNER_ROLE();
        vm.prank(admin);
        token.grantRole(burner, address(vault));

        uint256 requiredFund;
        vm.startPrank(issuer);
        token.mint(alice, 40 ether);
        token.mint(bob, 35 ether);
        token.mint(carol, 25 ether);
        usdc.faucet(10_000_000e6);
        usdc.approve(address(vault), type(uint256).max);
        id = vault.createBuyback(address(token), 50e6, 50 ether, uint64(block.timestamp), uint64(block.timestamp + 3 days));
        requiredFund = vault.quote(50 ether, 50e6);
        vault.fundBuyback(id, requiredFund);
        vm.stopPrank();

        vm.prank(alice);
        token.approve(address(vault), type(uint256).max);
        vm.prank(bob);
        token.approve(address(vault), type(uint256).max);
        vm.prank(carol);
        token.approve(address(vault), type(uint256).max);

        address[] memory actors = new address[](3);
        actors[0] = alice;
        actors[1] = bob;
        actors[2] = carol;
        handler = new BuybackHandler(vault, token, usdc, id, issuer, actors, requiredFund);

        targetContract(address(handler));
    }

    function invariant_paidUsdcLeqFunded() public view {
        (,,,, uint256 funded, uint256 paidOut,,,,,,) = vault.buybacks(id);
        assertLe(handler.ghostPaidOut() + handler.ghostSurplusReclaimed(), funded);
        assertEq(paidOut, handler.ghostPaidOut() + handler.ghostSurplusReclaimed());
    }

    function invariant_burnedEqualsAcceptedClaimed() public view {
        assertEq(handler.ghostBurned(), handler.ghostAcceptedClaimed());
        (,,, uint256 maxAmount,,,,,,,,) = vault.buybacks(id);
        assertLe(handler.ghostBurned(), maxAmount);
    }

    function invariant_vaultUsdcBelongsToBuyback() public view {
        (,,,, uint256 funded, uint256 paidOut,,,,,,) = vault.buybacks(id);
        assertEq(usdc.balanceOf(address(vault)), funded - paidOut);
    }

    function invariant_buybackTokensTracked() public view {
        assertEq(token.balanceOf(address(vault)), vault.buybackTokensInVault(address(token)));
    }
}

contract RedemptionVaultLiquidationInvariant is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    RedemptionVault vault;
    PropertyRecord record;
    LiquidationHandler handler;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address governance = address(0x607);
    address spv = address(0x5B7);
    address alice = address(0xA11CE);
    address bob = address(0xB0B);
    address carol = address(0xCA201);

    uint256 constant PROCEEDS = 1_000_000e6;
    uint256 constant SUPPLY = 100 ether;

    function setUp() public {
        vm.warp(1_800_000_000);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        vault = new RedemptionVault(address(usdc), admin);

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Liq Apt", "LIQ", "ipfs://liq"));
        record = new PropertyRecord(address(token), governance);
        vm.prank(admin);
        vault.registerPropertyRecord(address(token), address(record));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(alice);
        registry.addToWhitelist(bob);
        registry.addToWhitelist(carol);
        registry.addToWhitelist(address(vault));
        vm.stopPrank();

        bytes32 burner = token.BURNER_ROLE();
        vm.prank(admin);
        token.grantRole(burner, address(vault));

        vm.startPrank(issuer);
        token.mint(alice, 40 ether);
        token.mint(bob, 35 ether);
        token.mint(carol, 25 ether);
        usdc.faucet(10_000_000e6);
        usdc.approve(address(vault), type(uint256).max);
        vm.stopPrank();

        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.Sold, "sold");
        vm.prank(issuer);
        vault.openLiquidation(address(token), address(record), spv, uint64(block.timestamp + 14 days));
        vm.prank(issuer);
        vault.fundLiquidation(address(token), PROCEEDS);

        vm.prank(alice);
        token.approve(address(vault), type(uint256).max);
        vm.prank(bob);
        token.approve(address(vault), type(uint256).max);
        vm.prank(carol);
        token.approve(address(vault), type(uint256).max);

        address[] memory actors = new address[](3);
        actors[0] = alice;
        actors[1] = bob;
        actors[2] = carol;
        handler = new LiquidationHandler(vault, token, usdc, spv, actors, PROCEEDS);
        targetContract(address(handler));
    }

    function invariant_paidPlusSweptEqProceedsAccounting() public view {
        (,,,, uint256 proceeds, uint256 paidOut,, bool swept) = vault.liquidations(address(token));
        assertEq(proceeds, PROCEEDS);
        assertEq(handler.ghostPaidOut() + handler.ghostSwept(), paidOut);
        if (swept) {
            assertEq(paidOut, PROCEEDS);
            assertEq(usdc.balanceOf(address(vault)), 0);
            assertEq(handler.ghostPaidOut() + handler.ghostSwept(), PROCEEDS);
        } else {
            assertEq(usdc.balanceOf(address(vault)), PROCEEDS - paidOut);
            assertLe(paidOut, PROCEEDS);
        }
    }

    function invariant_burnedLeqSupplyAtOpen() public view {
        assertLe(handler.ghostBurned(), SUPPLY);
        assertEq(handler.ghostBurned(), SUPPLY - token.totalSupply());
    }
}

