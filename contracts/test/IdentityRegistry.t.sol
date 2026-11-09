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
}
