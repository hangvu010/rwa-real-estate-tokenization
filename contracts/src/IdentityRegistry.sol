// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title IdentityRegistry — KYC whitelist for RWA lab
/// @notice COMPLIANCE_ROLE manages whitelist; DEFAULT_ADMIN_ROLE manages roles.
contract IdentityRegistry is AccessControl {
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");

    mapping(address => bool) private _whitelisted;

    event Whitelisted(address indexed account, bool status);

    constructor(address admin, address compliance) {
        require(admin != address(0), "admin=0");
        require(compliance != address(0), "compliance=0");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(COMPLIANCE_ROLE, compliance);
    }

    function isVerified(address account) external view returns (bool) {
        return _whitelisted[account];
    }

    function addToWhitelist(address account) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _whitelisted[account] = true;
        emit Whitelisted(account, true);
    }

    function removeFromWhitelist(address account) external onlyRole(COMPLIANCE_ROLE) {
        require(account != address(0), "account=0");
        _whitelisted[account] = false;
        emit Whitelisted(account, false);
    }
}
