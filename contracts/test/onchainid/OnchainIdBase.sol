// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";
import {Identity} from "../../src/onchainid/Identity.sol";
import {ClaimIssuer} from "../../src/onchainid/ClaimIssuer.sol";
import {ClaimTopicsRegistry} from "../../src/onchainid/ClaimTopicsRegistry.sol";
import {TrustedIssuersRegistry} from "../../src/onchainid/TrustedIssuersRegistry.sol";
import {ClaimIdentityRegistry} from "../../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../../src/onchainid/ClaimTopics.sol";

/// @dev Shared ONCHAINID fixture: a platform ClaimIssuer whose signing key is `signerPk`,
/// trusted for KYC, TIER and RESIDENCY; KYC is the only required topic.
abstract contract OnchainIdBase is Test {
    address admin = address(0xA11);
    address compliance = address(0xC0);
    uint256 signerPk = 0xC1A1;
    address signer;

    ClaimTopicsRegistry topics;
    TrustedIssuersRegistry issuers;
    ClaimIssuer claimIssuer;
    ClaimIdentityRegistry idRegistry;

    function _deployOnchainId() internal {
        signer = vm.addr(signerPk);
        topics = new ClaimTopicsRegistry(admin);
        issuers = new TrustedIssuersRegistry(admin);
        claimIssuer = new ClaimIssuer(compliance);
        vm.prank(compliance);
        claimIssuer.addKey(_key(signer), 3, 1);

        uint256[] memory all = new uint256[](3);
        all[0] = ClaimTopics.KYC;
        all[1] = ClaimTopics.TIER;
        all[2] = ClaimTopics.RESIDENCY;
        vm.startPrank(admin);
        topics.addClaimTopic(ClaimTopics.KYC);
        issuers.addTrustedIssuer(address(claimIssuer), all);
        vm.stopPrank();

        idRegistry = new ClaimIdentityRegistry(admin, compliance, address(topics), address(issuers));
    }

    function _key(address a) internal pure returns (bytes32) {
        return keccak256(abi.encode(a));
    }

    function _sign(uint256 pk, address identity, uint256 topic, bytes memory data)
        internal
        pure
        returns (bytes memory)
    {
        bytes32 h = MessageHashUtils.toEthSignedMessageHash(keccak256(abi.encode(identity, topic, data)));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, h);
        return abi.encodePacked(r, s, v);
    }

    function _claimData(uint256 value, uint64 validUntil) internal pure returns (bytes memory) {
        return abi.encode(value, validUntil);
    }

    /// @dev Adds a signed claim (as the compliance claim agent) and returns the signature.
    function _addClaim(Identity id, uint256 topic, uint256 value, uint64 validUntil)
        internal
        returns (bytes memory sig)
    {
        bytes memory data = _claimData(value, validUntil);
        sig = _sign(signerPk, address(id), topic, data);
        vm.prank(compliance);
        id.addClaim(topic, 1, address(claimIssuer), sig, data, "");
    }

    /// @dev Full onboarding: identity (wallet = management key, compliance = claim agent),
    /// KYC + tier + residency claims valid for a year, registered in the claim registry.
    function _onboard(address wallet, uint8 tier, uint16 country) internal returns (Identity id) {
        id = new Identity(wallet, compliance);
        uint64 until = uint64(block.timestamp + 365 days);
        _addClaim(id, ClaimTopics.KYC, 1, until);
        _addClaim(id, ClaimTopics.TIER, tier, until);
        _addClaim(id, ClaimTopics.RESIDENCY, country, until);
        vm.prank(compliance);
        idRegistry.registerIdentity(wallet, address(id), country);
    }
}
