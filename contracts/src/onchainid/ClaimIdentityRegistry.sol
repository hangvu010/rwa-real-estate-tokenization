// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "../SeparatedAccessControl.sol";
import {IIdentityRegistry} from "../IIdentityRegistry.sol";
import {Identity} from "./Identity.sol";
import {IClaimIssuer} from "./IClaimIssuer.sol";
import {ClaimTopics} from "./ClaimTopics.sol";
import {ClaimTopicsRegistry} from "./ClaimTopicsRegistry.sol";
import {TrustedIssuersRegistry} from "./TrustedIssuersRegistry.sol";

/// @title ClaimIdentityRegistry — ERC-3643 identity registry on ONCHAINID claims
/// @notice Maps wallets to Identity contracts (many wallets may share one identity). A wallet is
/// verified when its identity holds, for every topic in ClaimTopicsRegistry, a claim from an issuer
/// TrustedIssuersRegistry trusts for that topic, that the issuer still says is valid (signed by a
/// current CLAIM key, not revoked) and whose validUntil is in the future.
/// Investor tier and residency (NQ05, foreign cap) are read from TIER and RESIDENCY claims the same way.
/// COMPLIANCE_ROLE registers wallets (the T-REX "agent"); DEFAULT_ADMIN_ROLE only manages roles.
contract ClaimIdentityRegistry is SeparatedAccessControl, IIdentityRegistry {
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");

    ClaimTopicsRegistry public immutable topicsRegistry;
    TrustedIssuersRegistry public immutable issuersRegistry;

    mapping(address => address) private _identity;
    mapping(address => uint16) private _country;

    event IdentityRegistered(address indexed wallet, address indexed identity);
    event IdentityRemoved(address indexed wallet, address indexed identity);
    event IdentityUpdated(address indexed wallet, address indexed oldIdentity, address indexed newIdentity);
    event CountryUpdated(address indexed wallet, uint16 country);

    error AlreadyRegistered();
    error NotRegistered();
    error ZeroAddress();

    constructor(address admin, address compliance, address topicsRegistry_, address issuersRegistry_) {
        if (admin == address(0) || compliance == address(0)) revert ZeroAddress();
        if (topicsRegistry_ == address(0) || issuersRegistry_ == address(0)) revert ZeroAddress();
        topicsRegistry = ClaimTopicsRegistry(topicsRegistry_);
        issuersRegistry = TrustedIssuersRegistry(issuersRegistry_);
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(COMPLIANCE_ROLE, compliance);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = COMPLIANCE_ROLE;
    }

    // ------------------------------------------------------------ agent actions

    function registerIdentity(address wallet, address identity_, uint16 country) external onlyRole(COMPLIANCE_ROLE) {
        if (wallet == address(0) || identity_ == address(0)) revert ZeroAddress();
        if (_identity[wallet] != address(0)) revert AlreadyRegistered();
        _identity[wallet] = identity_;
        _country[wallet] = country;
        emit IdentityRegistered(wallet, identity_);
        emit CountryUpdated(wallet, country);
    }

    function deleteIdentity(address wallet) external onlyRole(COMPLIANCE_ROLE) {
        address id = _identity[wallet];
        if (id == address(0)) revert NotRegistered();
        delete _identity[wallet];
        delete _country[wallet];
        emit IdentityRemoved(wallet, id);
    }

    function updateIdentity(address wallet, address identity_) external onlyRole(COMPLIANCE_ROLE) {
        address old = _identity[wallet];
        if (old == address(0)) revert NotRegistered();
        if (identity_ == address(0)) revert ZeroAddress();
        _identity[wallet] = identity_;
        emit IdentityUpdated(wallet, old, identity_);
    }

    function updateCountry(address wallet, uint16 country) external onlyRole(COMPLIANCE_ROLE) {
        if (_identity[wallet] == address(0)) revert NotRegistered();
        _country[wallet] = country;
        emit CountryUpdated(wallet, country);
    }

    // ------------------------------------------------------------ views

    function identity(address wallet) external view returns (address) {
        return _identity[wallet];
    }

    function investorCountry(address wallet) external view returns (uint16) {
        return _country[wallet];
    }

    function contains(address wallet) external view returns (bool) {
        return _identity[wallet] != address(0);
    }

    function isCompliance(address account) external view returns (bool) {
        return hasRole(COMPLIANCE_ROLE, account);
    }

    function isVerified(address wallet) public view returns (bool) {
        address id = _identity[wallet];
        if (id == address(0)) return false;
        uint256[] memory required = topicsRegistry.getClaimTopics();
        for (uint256 i = 0; i < required.length; i++) {
            (bool ok,) = _validClaim(id, required[i]);
            if (!ok) return false;
        }
        return true;
    }

    /// @notice 0 = not verified or no valid TIER claim; otherwise the highest valid tier.
    function investorTier(address wallet) external view returns (uint8) {
        if (!isVerified(wallet)) return 0;
        (bool ok, uint256 value) = _validClaim(_identity[wallet], ClaimTopics.TIER);
        if (!ok || value > type(uint8).max) return 0;
        return uint8(value);
    }

    /// @notice Country of residence from a valid RESIDENCY claim.
    function residency(address wallet) public view returns (bool has, uint256 country) {
        address id = _identity[wallet];
        if (id == address(0)) return (false, 0);
        return _validClaim(id, ClaimTopics.RESIDENCY);
    }

    /// @notice Foreign = a valid residency claim for a country other than Việt Nam. The country stored
    /// by compliance alone is not enough: NQ05 and the foreign cap rely on the signed claim.
    function isForeign(address wallet) external view returns (bool) {
        (bool has, uint256 country) = residency(wallet);
        return has && country != ClaimTopics.VIETNAM;
    }

    /// @dev The best valid claim value for `topic` among trusted issuers (highest value wins).
    function _validClaim(address id, uint256 topic) internal view returns (bool found, uint256 best) {
        bytes32[] memory ids = Identity(id).getClaimIdsByTopic(topic);
        for (uint256 i = 0; i < ids.length; i++) {
            (uint256 t,, address issuer, bytes memory sig, bytes memory data,) = Identity(id).getClaim(ids[i]);
            if (t != topic || data.length != 64) continue;
            if (!issuersRegistry.hasClaimTopic(issuer, topic)) continue;
            (uint256 value, uint256 validUntil) = abi.decode(data, (uint256, uint256));
            if (validUntil <= block.timestamp) continue;
            if (!_issuerSaysValid(issuer, id, topic, sig, data)) continue;
            if (!found || value > best) best = value;
            found = true;
        }
    }

    function _issuerSaysValid(address issuer, address id, uint256 topic, bytes memory sig, bytes memory data)
        internal
        view
        returns (bool)
    {
        try IClaimIssuer(issuer).isClaimValid(id, topic, sig, data) returns (bool ok) {
            return ok;
        } catch {
            return false;
        }
    }
}
