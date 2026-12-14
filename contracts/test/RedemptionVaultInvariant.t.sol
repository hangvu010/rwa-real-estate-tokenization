// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";
import {RedemptionVault} from "../src/RedemptionVault.sol";

/// Random tender / finalize / claim sequences for one oversubscribed buyback.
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
        // Whole-token tenders keep accounting tidy with price quotes.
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
        uint256 tendered = vault.tendered(id, a);
        if (tendered == 0 || vault.claimed(id, a)) return;

        (,,,,,,, uint256 ratio,,, bool finalized) = vault.buybacks(id);
        if (!finalized) return;

        uint256 accepted = (tendered * ratio) / 1e18;
        uint256 usdcBefore = usdc.balanceOf(a);
        uint256 supplyBefore = token.totalSupply();

        vm.prank(a);
        try vault.claimBuyback(id) {
            ghostPaidOut += usdc.balanceOf(a) - usdcBefore;
            ghostBurned += supplyBefore - token.totalSupply();
            ghostAcceptedClaimed += accepted;
        } catch {}
    }

    function warp(uint256 secs) external {
        vm.warp(block.timestamp + bound(secs, 1 hours, 10 days));
    }
}

contract RedemptionVaultInvariant is Test {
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
    uint256 requiredFund;

    function setUp() public {
        vm.warp(1_800_000_000);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        vault = new RedemptionVault(address(usdc));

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

    /// Paid mUSDC to claimers never exceeds what was deposited for the buyback.
    function invariant_paidUsdcLeqFunded() public view {
        assertLe(handler.ghostPaidOut(), handler.ghostFunded());
        (,,,, uint256 funded, uint256 paidOut,,,,,) = vault.buybacks(id);
        assertLe(handler.ghostPaidOut(), funded);
        assertEq(paidOut, handler.ghostPaidOut());
        // Vault still holds unclaimed buyback funds.
        assertGe(usdc.balanceOf(address(vault)), funded - paidOut);
    }

    /// Tokens burned via claim equal accepted amounts that were claimed.
    function invariant_burnedEqualsAcceptedClaimed() public view {
        assertEq(handler.ghostBurned(), handler.ghostAcceptedClaimed());
        (,,, uint256 maxAmount,,,,,,,) = vault.buybacks(id);
        assertLe(handler.ghostBurned(), maxAmount);
    }

    /// Only investors who tendered can pull buyback USDC; vault balance is accounted.
    function invariant_vaultUsdcBelongsToBuyback() public view {
        (,,,, uint256 funded, uint256 paidOut,,,,,) = vault.buybacks(id);
        assertEq(usdc.balanceOf(address(vault)), funded - paidOut);
    }
}
