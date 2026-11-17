// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";

/// @title IdentityRegistry — KYC whitelist for RWA lab
/// @notice COMPLIANCE_ROLE manages the whitelist (and, through AssetToken, freezing).
/// DEFAULT_ADMIN_ROLE only grants/revokes roles and cannot hold COMPLIANCE_ROLE.
/// This registry is the single source of truth for who is compliance.
contract IdentityRegistry is SeparatedAccessControl {
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");

    mapping(address => bool) private _whitelisted;
    /// @notice true = foreign investor (người nước ngoài), false = Vietnamese.
    /// Used by AssetToken's foreign-ownership cap.
    mapping(address => bool) private _foreign;

    event Whitelisted(address indexed account, bool status);
    event InvestorNationality(address indexed account, bool foreign);

    constructor(address admin, address compliance) {
        require(admin != address(0), "admin=0");
        require(compliance != address(0), "compliance=0");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(COMPLIANCE_ROLE, compliance);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = COMPLIANCE_ROLE;
    }

    function isVerified(address account) external view returns (bool) {
        return _whitelisted[account];
    }

    function isCompliance(address account) external view returns (bool) {
        return hasRole(COMPLIANCE_ROLE, account);
    }

    function isForeign(address account) external view returns (bool) {
        return _foreign[account];
    }

    function addToWhitelist(address account) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _whitelisted[account] = true;
        emit Whitelisted(account, true);
    }

    /// @notice Whitelist and record nationality in one call (KYC approval).
    function registerInvestor(address account, bool foreign) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _whitelisted[account] = true;
        _foreign[account] = foreign;
        emit Whitelisted(account, true);
        emit InvestorNationality(account, foreign);
    }

    /// @notice Change nationality later. Tokens already held are re-counted per asset
    /// on the holder's next transfer or by AssetToken.syncForeignStatus(account).
    function setForeign(address account, bool foreign) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _foreign[account] = foreign;
        emit InvestorNationality(account, foreign);
    }

    function removeFromWhitelist(address account) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _whitelisted[account] = false;
        emit Whitelisted(account, false);
    }
}
