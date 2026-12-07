// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Identity} from "./Identity.sol";

/// @title IdentityFactory — deploys one ONCHAINID (ERC-734/735) per investor
/// @notice The wallet becomes the identity's management key and `claimAgent` (the platform's
/// compliance wallet) a claim key, so compliance can add or replace KYC/tier/residency claims.
/// Anyone may deploy an identity; only COMPLIANCE can register it in ClaimIdentityRegistry.
contract IdentityFactory {
    event IdentityCreated(address indexed identity, address indexed managementKey, address claimAgent);

    function createIdentity(address managementKey, address claimAgent) external returns (address identity) {
        identity = address(new Identity(managementKey, claimAgent));
        emit IdentityCreated(identity, managementKey, claimAgent);
    }
}
