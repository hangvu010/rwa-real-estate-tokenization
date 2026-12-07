// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OnchainIdBase} from "./OnchainIdBase.sol";
import {Identity} from "../../src/onchainid/Identity.sol";
import {ClaimIssuer} from "../../src/onchainid/ClaimIssuer.sol";
import {ClaimTopics} from "../../src/onchainid/ClaimTopics.sol";
import {ClaimIdentityRegistry} from "../../src/onchainid/ClaimIdentityRegistry.sol";
import {TrustedIssuersRegistry} from "../../src/onchainid/TrustedIssuersRegistry.sol";
import {ClaimTopicsRegistry} from "../../src/onchainid/ClaimTopicsRegistry.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";

contract ClaimIdentityRegistryTest is OnchainIdBase {
    address alice = address(0xA1);
    address bob = address(0xB0B);
    address stranger = address(0xD00);

    function setUp() public {
        _deployOnchainId();
    }

    function test_verifiedWithValidKycClaim() public {
        _onboard(alice, 1, ClaimTopics.VIETNAM);
        assertTrue(idRegistry.isVerified(alice));
        assertTrue(idRegistry.contains(alice));
        assertEq(idRegistry.investorCountry(alice), ClaimTopics.VIETNAM);
        assertEq(idRegistry.investorTier(alice), 1);
        assertFalse(idRegistry.isForeign(alice));
    }

    function test_unregisteredWalletIsNotVerified() public view {
        assertFalse(idRegistry.isVerified(stranger));
        assertEq(idRegistry.investorTier(stranger), 0);
        assertFalse(idRegistry.isForeign(stranger));
    }

    function test_identityWithoutClaimsIsNotVerified() public {
        Identity id = new Identity(alice, compliance);
        vm.prank(compliance);
        idRegistry.registerIdentity(alice, address(id), ClaimTopics.VIETNAM);
        assertFalse(idRegistry.isVerified(alice));
    }

    function test_expiredKycClaimIsNotVerified() public {
        _onboard(alice, 2, ClaimTopics.VIETNAM);
        vm.warp(block.timestamp + 366 days);
        assertFalse(idRegistry.isVerified(alice));
        assertEq(idRegistry.investorTier(alice), 0, "expired KYC: no tier");
    }

    function test_revokedKycClaimIsNotVerified() public {
        Identity id = _onboard(alice, 1, ClaimTopics.VIETNAM);
        bytes32 claimId = keccak256(abi.encode(address(claimIssuer), ClaimTopics.KYC));
        (,,, bytes memory sig,,) = id.getClaim(claimId);
        vm.prank(compliance);
        claimIssuer.revokeClaimBySignature(sig);
        assertFalse(idRegistry.isVerified(alice));
    }

    function test_claimFromUntrustedIssuerIsIgnored() public {
        ClaimIssuer rogue = new ClaimIssuer(stranger);
        uint256 roguePk = 0xBAD;
        vm.prank(stranger);
        rogue.addKey(_key(vm.addr(roguePk)), 3, 1);

        Identity id = new Identity(alice, compliance);
        bytes memory data = _claimData(1, uint64(block.timestamp + 1 days));
        bytes memory sig = _sign(roguePk, address(id), ClaimTopics.KYC, data);
        vm.prank(compliance);
        id.addClaim(ClaimTopics.KYC, 1, address(rogue), sig, data, "");
        vm.prank(compliance);
        idRegistry.registerIdentity(alice, address(id), ClaimTopics.VIETNAM);
        assertFalse(idRegistry.isVerified(alice));
    }

    function test_issuerTrustedForOtherTopicOnlyIsIgnored() public {
        _onboard(alice, 1, ClaimTopics.VIETNAM);
        uint256[] memory onlyTier = new uint256[](1);
        onlyTier[0] = ClaimTopics.TIER;
        vm.prank(admin);
        issuers.updateIssuerClaimTopics(address(claimIssuer), onlyTier);
        assertFalse(idRegistry.isVerified(alice));
    }

    function test_everyRequiredTopicMustBePresent() public {
        Identity id = new Identity(alice, compliance);
        _addClaim(id, ClaimTopics.KYC, 1, uint64(block.timestamp + 1 days));
        vm.prank(compliance);
        idRegistry.registerIdentity(alice, address(id), ClaimTopics.VIETNAM);
        assertTrue(idRegistry.isVerified(alice));

        vm.prank(admin);
        topics.addClaimTopic(ClaimTopics.RESIDENCY);
        assertFalse(idRegistry.isVerified(alice), "residency now required");
        _addClaim(id, ClaimTopics.RESIDENCY, ClaimTopics.VIETNAM, uint64(block.timestamp + 1 days));
        assertTrue(idRegistry.isVerified(alice));
    }

    function test_foreignResidencyComesFromClaim() public {
        _onboard(bob, 1, 410); // Hàn Quốc
        assertTrue(idRegistry.isForeign(bob));
        (bool has, uint256 country) = idRegistry.residency(bob);
        assertTrue(has);
        assertEq(country, 410);
    }

    function test_storedCountryAloneDoesNotMakeForeign() public {
        Identity id = new Identity(bob, compliance);
        _addClaim(id, ClaimTopics.KYC, 1, uint64(block.timestamp + 1 days));
        vm.prank(compliance);
        idRegistry.registerIdentity(bob, address(id), 410);
        assertFalse(idRegistry.isForeign(bob), "no residency claim, no NQ05 foreign status");
    }

    function test_oneIdentityManyWallets() public {
        Identity id = _onboard(alice, 2, ClaimTopics.VIETNAM);
        address second = address(0xA2);
        vm.prank(compliance);
        idRegistry.registerIdentity(second, address(id), ClaimTopics.VIETNAM);
        assertTrue(idRegistry.isVerified(second));
        assertEq(idRegistry.identity(second), address(id));
        assertEq(idRegistry.investorTier(second), 2);
    }

    function test_onlyComplianceManagesIdentities() public {
        Identity id = new Identity(alice, compliance);
        bytes32 role = idRegistry.COMPLIANCE_ROLE();
        vm.prank(stranger);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, role)
        );
        idRegistry.registerIdentity(alice, address(id), ClaimTopics.VIETNAM);
        assertTrue(idRegistry.isCompliance(compliance));
        assertFalse(idRegistry.isCompliance(admin));
    }

    function test_registerTwiceReverts() public {
        _onboard(alice, 1, ClaimTopics.VIETNAM);
        Identity other = new Identity(alice, compliance);
        vm.prank(compliance);
        vm.expectRevert(ClaimIdentityRegistry.AlreadyRegistered.selector);
        idRegistry.registerIdentity(alice, address(other), ClaimTopics.VIETNAM);
    }

    function test_deleteAndUpdateIdentity() public {
        _onboard(alice, 1, ClaimTopics.VIETNAM);
        vm.prank(compliance);
        idRegistry.deleteIdentity(alice);
        assertFalse(idRegistry.isVerified(alice));
        assertFalse(idRegistry.contains(alice));

        Identity fresh = _onboard(bob, 2, ClaimTopics.VIETNAM);
        vm.startPrank(compliance);
        idRegistry.registerIdentity(alice, address(fresh), ClaimTopics.VIETNAM);
        idRegistry.updateCountry(alice, 410);
        vm.stopPrank();
        assertEq(idRegistry.investorCountry(alice), 410);
        assertTrue(idRegistry.isVerified(alice));
    }

    function test_malformedClaimDataIsIgnored() public {
        Identity id = new Identity(alice, compliance);
        bytes memory data = hex"01";
        bytes memory sig = _sign(signerPk, address(id), ClaimTopics.KYC, data);
        vm.prank(compliance);
        id.addClaim(ClaimTopics.KYC, 1, address(claimIssuer), sig, data, "");
        vm.prank(compliance);
        idRegistry.registerIdentity(alice, address(id), ClaimTopics.VIETNAM);
        assertFalse(idRegistry.isVerified(alice));
    }

    function test_topicAndIssuerRegistriesAdminOnly() public {
        vm.startPrank(stranger);
        vm.expectRevert();
        topics.addClaimTopic(9);
        vm.expectRevert();
        issuers.removeTrustedIssuer(address(claimIssuer));
        vm.stopPrank();

        vm.startPrank(admin);
        topics.addClaimTopic(9);
        vm.expectRevert(ClaimTopicsRegistry.TopicExists.selector);
        topics.addClaimTopic(9);
        topics.removeClaimTopic(9);
        assertEq(topics.getClaimTopics().length, 1);

        assertTrue(issuers.isTrustedIssuer(address(claimIssuer)));
        assertTrue(issuers.hasClaimTopic(address(claimIssuer), ClaimTopics.TIER));
        assertEq(issuers.getTrustedIssuersForClaimTopic(ClaimTopics.KYC).length, 1);
        vm.expectRevert(TrustedIssuersRegistry.IssuerExists.selector);
        issuers.addTrustedIssuer(address(claimIssuer), new uint256[](1));
        issuers.removeTrustedIssuer(address(claimIssuer));
        assertFalse(issuers.isTrustedIssuer(address(claimIssuer)));
        assertEq(issuers.getTrustedIssuers().length, 0);
        vm.stopPrank();
    }
}
