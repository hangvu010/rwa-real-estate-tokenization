// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {PrimarySale} from "../src/PrimarySale.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {SeparatedAccessControl} from "../src/SeparatedAccessControl.sol";

/// @notice Separation of duties: admin manages roles and pause only; compliance
/// does KYC/whitelist/freeze only; neither can step into the other's job.
contract RoleSeparationTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    PrimarySale sale;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address compliance2 = address(0xC2);
    address investorA = address(0xA);
    address investorB = address(0xB);

    bytes32 COMPLIANCE_ROLE;
    bytes32 ISSUER_ROLE;
    bytes32 constant ADMIN_ROLE = 0x00;

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        sale = new PrimarySale(admin, issuer, address(new MockUSDC()));
        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can Ho Demo", "CHD", "ipfs://demo"));
        COMPLIANCE_ROLE = registry.COMPLIANCE_ROLE();
        ISSUER_ROLE = factory.ISSUER_ROLE();

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        vm.stopPrank();
        vm.prank(issuer);
        token.mint(investorA, 100 ether);
    }

    function _unauthorized(address who, bytes32 role) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, who, role);
    }

    // ---------- admin is refused compliance work ----------

    function test_adminCannotWhitelist() public {
        vm.prank(admin);
        vm.expectRevert(_unauthorized(admin, COMPLIANCE_ROLE));
        registry.addToWhitelist(investorB);
    }

    function test_adminCannotRemoveFromWhitelist() public {
        vm.prank(admin);
        vm.expectRevert(_unauthorized(admin, COMPLIANCE_ROLE));
        registry.removeFromWhitelist(investorA);
    }

    function test_adminCannotFreeze() public {
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, admin));
        token.setFrozen(investorA, true);
    }

    function test_adminCannotForcedTransfer() public {
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, admin));
        token.forcedTransfer(investorA, investorB, 1 ether);
    }

    function test_adminCannotGrantItselfCompliance() public {
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, admin, COMPLIANCE_ROLE));
        registry.grantRole(COMPLIANCE_ROLE, admin);
    }

    function test_adminCannotGrantItselfIssuer() public {
        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, admin, ISSUER_ROLE));
        factory.grantRole(ISSUER_ROLE, admin);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, admin, ISSUER_ROLE));
        token.grantRole(ISSUER_ROLE, admin);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, admin, ISSUER_ROLE));
        sale.grantRole(ISSUER_ROLE, admin);
        vm.stopPrank();
    }

    function test_adminCannotMakeComplianceAnAdmin() public {
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, compliance, ADMIN_ROLE));
        registry.grantRole(ADMIN_ROLE, compliance);
    }

    // ---------- compliance is refused role management ----------

    function test_complianceCannotGrantRoles() public {
        vm.startPrank(compliance);
        vm.expectRevert(_unauthorized(compliance, ADMIN_ROLE));
        registry.grantRole(COMPLIANCE_ROLE, compliance2);
        vm.expectRevert(_unauthorized(compliance, ADMIN_ROLE));
        factory.grantRole(ISSUER_ROLE, compliance2);
        vm.expectRevert(_unauthorized(compliance, ADMIN_ROLE));
        token.grantRole(ISSUER_ROLE, compliance2);
        vm.stopPrank();
    }

    function test_complianceCannotRevokeIssuer() public {
        vm.prank(compliance);
        vm.expectRevert(_unauthorized(compliance, ADMIN_ROLE));
        factory.revokeRole(ISSUER_ROLE, issuer);
    }

    function test_complianceCannotPause() public {
        vm.prank(compliance);
        vm.expectRevert(_unauthorized(compliance, ADMIN_ROLE));
        token.pause();
    }

    function test_complianceCannotMint() public {
        vm.prank(compliance);
        vm.expectRevert(_unauthorized(compliance, ISSUER_ROLE));
        token.mint(compliance, 1 ether);
    }

    // ---------- each role can do its own job ----------

    function test_complianceCanFreezeAndUnfreeze() public {
        vm.prank(compliance);
        token.setFrozen(investorA, true);
        assertTrue(token.isFrozen(investorA));
        vm.prank(compliance);
        token.setFrozen(investorA, false);
        assertFalse(token.isFrozen(investorA));
    }

    function test_adminCanPauseAndUnpause() public {
        vm.prank(admin);
        token.pause();
        vm.prank(investorA);
        vm.expectRevert();
        token.transfer(issuer, 1 ether);
        vm.prank(admin);
        token.unpause();
        vm.prank(investorA);
        assertTrue(token.transfer(issuer, 1 ether));
    }

    function test_adminRotatesComplianceThroughRegistry() public {
        vm.startPrank(admin);
        registry.grantRole(COMPLIANCE_ROLE, compliance2);
        registry.revokeRole(COMPLIANCE_ROLE, compliance);
        vm.stopPrank();

        // the new compliance wallet can whitelist and freeze on every asset token
        vm.prank(compliance2);
        registry.addToWhitelist(investorB);
        vm.prank(compliance2);
        token.setFrozen(investorA, true);

        // the revoked one cannot
        vm.prank(compliance);
        vm.expectRevert(_unauthorized(compliance, COMPLIANCE_ROLE));
        registry.addToWhitelist(address(0xDEAD));
        vm.prank(compliance);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, compliance));
        token.setFrozen(investorA, false);
    }

    function test_adminRevokesIssuer() public {
        vm.prank(admin);
        factory.revokeRole(ISSUER_ROLE, issuer);
        vm.prank(issuer);
        vm.expectRevert(_unauthorized(issuer, ISSUER_ROLE));
        factory.createAsset("X", "X", "ipfs://x");
    }

    function test_noAccountCanBeComplianceAndAdmin() public {
        // even a fresh account cannot be admin and compliance at once
        vm.startPrank(admin);
        registry.grantRole(COMPLIANCE_ROLE, compliance2);
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, compliance2, ADMIN_ROLE));
        registry.grantRole(ADMIN_ROLE, compliance2);
        vm.stopPrank();
    }
}
