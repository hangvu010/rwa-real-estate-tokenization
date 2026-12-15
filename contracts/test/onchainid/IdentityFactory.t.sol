// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OnchainIdBase} from "./OnchainIdBase.sol";
import {Identity} from "../../src/onchainid/Identity.sol";
import {IdentityFactory} from "../../src/onchainid/IdentityFactory.sol";
import {ClaimTopics} from "../../src/onchainid/ClaimTopics.sol";

/// The backend deploys one ONCHAINID per investor through this factory (it has no contract bytecode).
contract IdentityFactoryTest is OnchainIdBase {
    IdentityFactory factory;
    address alice = address(0xA1);

    event IdentityCreated(address indexed identity, address indexed managementKey, address claimAgent);

    function setUp() public {
        _deployOnchainId();
        factory = new IdentityFactory();
    }

    function test_createsIdentityWithWalletAndClaimAgentKeys() public {
        vm.expectEmit(false, true, false, true);
        emit IdentityCreated(address(0), alice, compliance);
        Identity id = Identity(factory.createIdentity(alice, compliance));
        assertTrue(id.keyHasPurpose(_key(alice), 1), "wallet is the management key");
        assertTrue(id.keyHasPurpose(_key(compliance), 3), "compliance is the claim agent");
        assertFalse(id.keyHasPurpose(_key(address(factory)), 1), "factory keeps no key");
    }

    function test_identityFromFactoryWorksWithTheRegistry() public {
        Identity id = Identity(factory.createIdentity(alice, compliance));
        uint64 until = uint64(block.timestamp + 365 days);
        _addClaim(id, ClaimTopics.KYC, 1, until);
        _addClaim(id, ClaimTopics.TIER, 2, until);
        _addClaim(id, ClaimTopics.RESIDENCY, 704, until);
        vm.prank(compliance);
        idRegistry.registerIdentity(alice, address(id), 704);
        assertTrue(idRegistry.isVerified(alice));
        assertEq(idRegistry.investorTier(alice), 2);
    }

    function test_zeroWalletRejected() public {
        vm.expectRevert(Identity.ZeroAddress.selector);
        factory.createIdentity(address(0), compliance);
    }
}
