// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OnchainIdBase} from "./onchainid/OnchainIdBase.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {Vm} from "forge-std/Vm.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";

/// Mint rules (spec F3): an offering asset has an immutable maxSupply and only the offering
/// escrow may mint it. Legacy assets (createAsset) keep issuer minting until sales v2 replaces them.
contract AssetTokenSupplyTest is OnchainIdBase {
    address issuer = address(0x155);
    address minter = address(0x317);
    address alice = address(0xA1);
    AssetFactory factory;

    function setUp() public {
        _deployOnchainId();
        factory = new AssetFactory(admin, issuer, address(idRegistry));
        _onboard(alice, 1, ClaimTopics.VIETNAM);
    }

    function _offeringAsset(uint256 maxSupply) internal returns (AssetToken t) {
        vm.prank(admin);
        factory.setOfferingMinter(minter);
        vm.prank(issuer);
        t = AssetToken(factory.createOfferingAsset("Lam Son", "LSR", "ipfs://x", bytes32(0), maxSupply));
    }

    function test_legacyAssetStillMintedByIssuer() public {
        vm.prank(issuer);
        AssetToken t = AssetToken(factory.createAsset("Legacy", "LG", "ipfs://lg"));
        assertEq(t.maxSupply(), 0);
        vm.prank(issuer);
        t.mint(alice, 5e18);
        assertEq(t.balanceOf(alice), 5e18);
    }

    function test_offeringAssetNeedsMinterConfigured() public {
        vm.prank(issuer);
        vm.expectRevert(AssetFactory.OfferingMinterNotSet.selector);
        factory.createOfferingAsset("X", "X", "ipfs://x", bytes32(0), 100e18);
    }

    function test_onlyAdminSetsOfferingMinter() public {
        vm.prank(issuer);
        vm.expectRevert();
        factory.setOfferingMinter(minter);
    }

    function test_supplyRulesEmitEvent() public {
        vm.recordLogs();
        AssetToken t = _offeringAsset(100e18);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        bytes32 sig = keccak256("SupplyRulesSet(uint256,address)");
        bool seen;
        for (uint256 i; i < logs.length; ++i) {
            if (logs[i].emitter == address(t) && logs[i].topics[0] == sig) {
                (uint256 cap, address m) = abi.decode(logs[i].data, (uint256, address));
                assertEq(cap, 100e18);
                assertEq(m, minter);
                seen = true;
            }
        }
        assertTrue(seen, "SupplyRulesSet emitted");
    }

    function test_offeringAssetRules() public {
        AssetToken t = _offeringAsset(100e18);
        assertEq(t.maxSupply(), 100e18);
        assertTrue(t.hasRole(t.MINTER_ROLE(), minter));
        assertTrue(t.isOfferingAsset());
    }

    function test_issuerCannotMintOfferingAsset() public {
        AssetToken t = _offeringAsset(100e18);
        bytes32 minterRole = t.MINTER_ROLE();
        vm.prank(issuer);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, issuer, minterRole)
        );
        t.mint(alice, 1e18);
    }

    function test_minterMintsUpToMaxSupply() public {
        AssetToken t = _offeringAsset(100e18);
        vm.startPrank(minter);
        t.mint(alice, 60e18);
        t.mint(alice, 40e18);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.MaxSupplyExceeded.selector, 101e18, 100e18));
        t.mint(alice, 1e18);
        vm.stopPrank();
    }

    function test_supplyRulesSetOnceByDeployerOnly() public {
        AssetToken t = _offeringAsset(100e18);
        vm.prank(issuer);
        vm.expectRevert(AssetToken.NotDeployer.selector);
        t.initSupplyRules(5e18, issuer);
        vm.prank(address(factory));
        vm.expectRevert(AssetToken.SupplyRulesAlreadySet.selector);
        t.initSupplyRules(5e18, minter);
    }

    function test_mintWithLockLocksRetainedTokens() public {
        AssetToken t = _offeringAsset(100e18);
        uint64 until = uint64(block.timestamp + 180 days); // inside the 1-year KYC claim
        vm.prank(minter);
        t.mintWithLock(alice, 20e18, until);
        assertEq(t.lockedBalanceOf(alice), 20e18);
        assertEq(t.lockedUntil(alice), until);

        address bob = address(0xB0B);
        _onboard(bob, 1, ClaimTopics.VIETNAM);
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.TokensLocked.selector, alice, until));
        t.transfer(bob, 1e18);

        vm.warp(until);
        vm.prank(alice);
        t.transfer(bob, 1e18);
        assertEq(t.balanceOf(bob), 1e18);
    }

    function test_mintWithLockOnlyForOfferingAssets() public {
        vm.prank(issuer);
        AssetToken t = AssetToken(factory.createAsset("Legacy", "LG", "ipfs://lg"));
        vm.prank(issuer);
        vm.expectRevert(AssetToken.NotOfferingAsset.selector);
        t.mintWithLock(alice, 1e18, uint64(block.timestamp + 1 days));
    }

    function test_tokenUsesClaimRegistryForTransfers() public {
        AssetToken t = _offeringAsset(100e18);
        vm.prank(minter);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotVerified.selector, address(0xD00)));
        t.mint(address(0xD00), 1e18);
    }
}
