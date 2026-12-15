// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OnchainIdBase} from "./OnchainIdBase.sol";
import {Identity} from "../../src/onchainid/Identity.sol";
import {ClaimTopics} from "../../src/onchainid/ClaimTopics.sol";

contract Target {
    uint256 public hits;

    function hit() external {
        hits += 1;
    }
}

contract IdentityTest is OnchainIdBase {
    address wallet = address(0xBEEF);
    address stranger = address(0xD00);
    Identity id;

    function setUp() public {
        _deployOnchainId();
        id = new Identity(wallet, compliance);
    }

    function test_constructorKeys() public view {
        assertTrue(id.keyHasPurpose(_key(wallet), 1), "wallet is management");
        assertTrue(id.keyHasPurpose(_key(wallet), 3), "management implies every purpose");
        assertTrue(id.keyHasPurpose(_key(compliance), 3), "claim agent");
        assertFalse(id.keyHasPurpose(_key(compliance), 1), "claim agent is not management");
        assertEq(id.getKeysByPurpose(1).length, 1);
    }

    function test_onlyManagementAddsKeys() public {
        vm.prank(stranger);
        vm.expectRevert(Identity.NotManagementKey.selector);
        id.addKey(_key(stranger), 2, 1);

        vm.prank(wallet);
        id.addKey(_key(stranger), 2, 1);
        assertTrue(id.keyHasPurpose(_key(stranger), 2));
        (uint256[] memory purposes,,) = id.getKey(_key(stranger));
        assertEq(purposes.length, 1);

        vm.prank(wallet);
        id.removeKey(_key(stranger), 2);
        assertFalse(id.keyHasPurpose(_key(stranger), 2));
    }

    function test_addClaimRequiresClaimKeyAndValidSignature() public {
        bytes memory data = _claimData(1, uint64(block.timestamp + 1 days));
        bytes memory sig = _sign(signerPk, address(id), ClaimTopics.KYC, data);

        vm.prank(stranger);
        vm.expectRevert(Identity.NotClaimKey.selector);
        id.addClaim(ClaimTopics.KYC, 1, address(claimIssuer), sig, data, "");

        bytes memory forged = _sign(0xBAD, address(id), ClaimTopics.KYC, data);
        vm.prank(compliance);
        vm.expectRevert(Identity.InvalidClaim.selector);
        id.addClaim(ClaimTopics.KYC, 1, address(claimIssuer), forged, data, "");

        vm.prank(compliance);
        bytes32 claimId = id.addClaim(ClaimTopics.KYC, 1, address(claimIssuer), sig, data, "ipfs://kyc");
        assertEq(claimId, keccak256(abi.encode(address(claimIssuer), ClaimTopics.KYC)));
        (uint256 topic,, address issuer,, bytes memory gotData, string memory uri) = id.getClaim(claimId);
        assertEq(topic, ClaimTopics.KYC);
        assertEq(issuer, address(claimIssuer));
        assertEq(gotData, data);
        assertEq(uri, "ipfs://kyc");
        assertEq(id.getClaimIdsByTopic(ClaimTopics.KYC).length, 1);
    }

    function test_claimForAnotherIdentityIsInvalid() public {
        Identity other = new Identity(stranger, compliance);
        bytes memory data = _claimData(1, uint64(block.timestamp + 1 days));
        bytes memory sigForOther = _sign(signerPk, address(other), ClaimTopics.KYC, data);
        vm.prank(compliance);
        vm.expectRevert(Identity.InvalidClaim.selector);
        id.addClaim(ClaimTopics.KYC, 1, address(claimIssuer), sigForOther, data, "");
    }

    function test_reAddingSameIssuerTopicReplacesClaim() public {
        _addClaim(id, ClaimTopics.TIER, 1, uint64(block.timestamp + 1 days));
        bytes memory sig2 = _addClaim(id, ClaimTopics.TIER, 2, uint64(block.timestamp + 1 days));
        bytes32[] memory ids = id.getClaimIdsByTopic(ClaimTopics.TIER);
        assertEq(ids.length, 1);
        (,,, bytes memory sig,,) = id.getClaim(ids[0]);
        assertEq(sig, sig2);
    }

    function test_removeClaim() public {
        _addClaim(id, ClaimTopics.KYC, 1, uint64(block.timestamp + 1 days));
        bytes32 claimId = keccak256(abi.encode(address(claimIssuer), ClaimTopics.KYC));
        vm.prank(stranger);
        vm.expectRevert(Identity.NotClaimKey.selector);
        id.removeClaim(claimId);
        vm.prank(compliance);
        id.removeClaim(claimId);
        assertEq(id.getClaimIdsByTopic(ClaimTopics.KYC).length, 0);
        vm.expectRevert(Identity.ClaimNotFound.selector);
        vm.prank(compliance);
        id.removeClaim(claimId);
    }

    function test_revokedClaimIsInvalid() public {
        bytes memory data = _claimData(1, uint64(block.timestamp + 1 days));
        bytes memory sig = _addClaim(id, ClaimTopics.KYC, 1, uint64(block.timestamp + 1 days));
        assertTrue(claimIssuer.isClaimValid(address(id), ClaimTopics.KYC, sig, data));
        vm.prank(stranger);
        vm.expectRevert(Identity.NotManagementKey.selector);
        claimIssuer.revokeClaimBySignature(sig);
        vm.prank(compliance);
        claimIssuer.revokeClaimBySignature(sig);
        assertTrue(claimIssuer.isClaimRevoked(sig));
        assertFalse(claimIssuer.isClaimValid(address(id), ClaimTopics.KYC, sig, data));
    }

    function test_executeByActionKeyRunsAtOnce() public {
        Target t = new Target();
        vm.prank(wallet);
        id.execute(address(t), 0, abi.encodeCall(Target.hit, ()));
        assertEq(t.hits(), 1);
    }

    function test_executeByStrangerWaitsForApproval() public {
        Target t = new Target();
        vm.prank(stranger);
        uint256 reqId = id.execute(address(t), 0, abi.encodeCall(Target.hit, ()));
        assertEq(t.hits(), 0);

        vm.prank(stranger);
        vm.expectRevert(Identity.NotActionKey.selector);
        id.approve(reqId, true);

        vm.prank(wallet);
        id.approve(reqId, true);
        assertEq(t.hits(), 1);

        vm.prank(wallet);
        vm.expectRevert(Identity.AlreadyExecuted.selector);
        id.approve(reqId, true);
    }

    function test_selfCallNeedsManagementApproval() public {
        // An action key may call other contracts but not change the identity's own keys.
        address actor = address(0xAC7);
        vm.prank(wallet);
        id.addKey(_key(actor), 2, 1);
        vm.prank(actor);
        uint256 reqId = id.execute(address(id), 0, abi.encodeCall(Identity.addKey, (_key(actor), 1, 1)));
        assertFalse(id.keyHasPurpose(_key(actor), 1));
        vm.prank(wallet);
        id.approve(reqId, true);
        assertTrue(id.keyHasPurpose(_key(actor), 1));
    }
}
