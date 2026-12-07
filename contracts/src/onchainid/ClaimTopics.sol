// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @notice Claim topics issued by the platform ClaimIssuer. Every claim's data is
/// `abi.encode(uint256 value, uint64 validUntil)`:
/// - KYC: value 1 = identity verified (eKYC + AML passed).
/// - TIER: investor tier, 1 = phổ thông (retail), 2 = chuyên nghiệp (professional).
/// - RESIDENCY: ISO 3166-1 numeric country of residence (704 = Việt Nam). Any other value makes the
///   investor foreign for the foreign-ownership cap and NQ05 foreign-only offerings.
library ClaimTopics {
    uint256 internal constant KYC = 1;
    uint256 internal constant TIER = 2;
    uint256 internal constant RESIDENCY = 3;

    uint16 internal constant VIETNAM = 704;
}
