// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";

contract AssetTokenTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address investorA = address(0xA);
    address investorB = address(0xB);

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, compliance, address(registry));

        vm.prank(issuer);
        address tokenAddr = factory.createAsset("Can Ho Demo", "CHD", "ipfs://demo");
        token = AssetToken(tokenAddr);

        // Whitelist issuer so mint destination / treasury paths work when needed
        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        vm.stopPrank();
    }

    function test_transferRevertsWithoutKYC() public {
        vm.prank(compliance);
        registry.addToWhitelist(investorA);

        vm.prank(issuer);
        token.mint(investorA, 100 ether);

        // investorB not whitelisted
        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotVerified.selector, investorB));
        token.transfer(investorB, 10 ether);
    }

    function test_transferWorksAfterWhitelist() public {
        vm.startPrank(compliance);
        registry.addToWhitelist(investorA);
        registry.addToWhitelist(investorB);
        vm.stopPrank();

        vm.prank(issuer);
        token.mint(investorA, 100 ether);

        vm.prank(investorA);
        token.transfer(investorB, 25 ether);

        assertEq(token.balanceOf(investorA), 75 ether);
        assertEq(token.balanceOf(investorB), 25 ether);
    }

    function test_frozenBlocksTransfer() public {
        vm.startPrank(compliance);
        registry.addToWhitelist(investorA);
        registry.addToWhitelist(investorB);
        vm.stopPrank();

        vm.prank(issuer);
        token.mint(investorA, 100 ether);

        vm.prank(compliance);
        token.setFrozen(investorA, true);

        vm.prank(investorA);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.AccountFrozen.selector, investorA));
        token.transfer(investorB, 1 ether);
    }

    function test_forcedTransferBypassesCompliance() public {
        vm.prank(compliance);
        registry.addToWhitelist(investorA);

        vm.prank(issuer);
        token.mint(investorA, 50 ether);

        // investorB not verified — forced transfer still works
        vm.prank(admin);
        token.forcedTransfer(investorA, investorB, 10 ether);
        assertEq(token.balanceOf(investorB), 10 ether);
    }
}
