// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";

contract IdentityRegistryTest is Test {
    IdentityRegistry registry;
    address admin = address(0xA11);
    address compliance = address(0xC0);
    address investor = address(0xB0B);

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
    }

    function test_addAndRemoveWhitelist() public {
        assertFalse(registry.isVerified(investor));
        vm.prank(compliance);
        registry.addToWhitelist(investor);
        assertTrue(registry.isVerified(investor));
        vm.prank(compliance);
        registry.removeFromWhitelist(investor);
        assertFalse(registry.isVerified(investor));
    }

    function test_nonComplianceCannotWhitelist() public {
        vm.prank(investor);
        vm.expectRevert();
        registry.addToWhitelist(investor);
    }

    function test_constructorRejectsZeroAdmin() public {
        vm.expectRevert(bytes("admin=0"));
        new IdentityRegistry(address(0), compliance);
    }

    function test_constructorRejectsZeroCompliance() public {
        vm.expectRevert(bytes("compliance=0"));
        new IdentityRegistry(admin, address(0));
    }

    function test_isCompliance() public view {
        assertTrue(registry.isCompliance(compliance));
        assertFalse(registry.isCompliance(admin));
    }

    function test_zeroAccountRejected() public {
        vm.startPrank(compliance);
        vm.expectRevert(bytes("account=0"));
        registry.addToWhitelist(address(0));
        vm.expectRevert(bytes("account=0"));
        registry.registerInvestor(address(0), true);
        vm.expectRevert(bytes("account=0"));
        registry.setForeign(address(0), true);
        vm.expectRevert(bytes("account=0"));
        registry.removeFromWhitelist(address(0));
        vm.stopPrank();
    }

    function test_registerInvestorSetsNationality() public {
        vm.prank(compliance);
        registry.registerInvestor(investor, true);
        assertTrue(registry.isVerified(investor));
        assertTrue(registry.isForeign(investor));
        vm.prank(compliance);
        registry.setForeign(investor, false);
        assertFalse(registry.isForeign(investor));
        assertTrue(registry.isVerified(investor));
    }

    function test_nonComplianceCannotManage() public {
        vm.startPrank(admin);
        vm.expectRevert();
        registry.registerInvestor(investor, false);
        vm.expectRevert();
        registry.setForeign(investor, true);
        vm.expectRevert();
        registry.removeFromWhitelist(investor);
        vm.stopPrank();
    }
}
