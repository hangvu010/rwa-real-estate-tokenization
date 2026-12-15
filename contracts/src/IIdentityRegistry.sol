// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @notice What AssetToken and the sale contracts need from an identity registry. Implemented by
/// the legacy whitelist (IdentityRegistry) and by the ONCHAINID registry (ClaimIdentityRegistry),
/// so both can run side by side during the migration (spec P0).
interface IIdentityRegistry {
    function isVerified(address account) external view returns (bool);
    function isCompliance(address account) external view returns (bool);
    function isForeign(address account) external view returns (bool);
}
