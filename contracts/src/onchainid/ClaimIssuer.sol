// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";
import {Identity} from "./Identity.sol";
import {IClaimIssuer} from "./IClaimIssuer.sol";

/// @title ClaimIssuer — the platform's KYC claim issuer (ONCHAINID)
/// @notice An Identity whose CLAIM keys sign claims. A claim is valid when
/// sig = personal_sign(keccak256(abi.encode(identity, topic, data))) by a current CLAIM key and
/// the signature has not been revoked. Removing the signing key invalidates every claim it signed.
contract ClaimIssuer is Identity, IClaimIssuer {
    mapping(bytes32 => bool) private _revoked;

    event ClaimRevoked(bytes signature);

    constructor(address managementKey) Identity(managementKey, address(0)) {}

    function revokeClaimBySignature(bytes calldata signature) external onlyManager {
        _revoked[keccak256(signature)] = true;
        emit ClaimRevoked(signature);
    }

    function isClaimRevoked(bytes calldata signature) public view returns (bool) {
        return _revoked[keccak256(signature)];
    }

    function isClaimValid(address identity, uint256 topic, bytes calldata sig, bytes calldata data)
        external
        view
        returns (bool)
    {
        bytes32 digest = MessageHashUtils.toEthSignedMessageHash(keccak256(abi.encode(identity, topic, data)));
        (address signer, ECDSA.RecoverError err,) = ECDSA.tryRecover(digest, sig);
        if (err != ECDSA.RecoverError.NoError) return false;
        return keyHasPurpose(keccak256(abi.encode(signer)), CLAIM) && !isClaimRevoked(sig);
    }
}
