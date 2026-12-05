// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title SeparatedAccessControl — separation of duties for the lab contracts
/// @notice DEFAULT_ADMIN_ROLE only manages roles (and pause where offered). An
/// account holding DEFAULT_ADMIN_ROLE can never also hold an operational role
/// (issuer, compliance), and an operational account can never become admin.
/// So the admin cannot grant itself COMPLIANCE_ROLE to run KYC, and compliance
/// cannot gain role-management power.
///
/// Emergency revoke ("thu hồi nhanh, cấp chậm"): after the admin handover, granting a role goes
/// through the admin timelock (delay), but GUARDIAN_ROLE (the admin multisig) may revoke an
/// operational role at once, e.g. a leaked compliance key that could still forcedTransfer while
/// the asset is paused. It can never revoke DEFAULT_ADMIN_ROLE or GUARDIAN_ROLE, and never grant.
abstract contract SeparatedAccessControl is AccessControl {
    bytes32 public constant GUARDIAN_ROLE = keccak256("GUARDIAN_ROLE");

    error RoleConflict(address account, bytes32 role);
    error NotRevocableByGuardian(bytes32 role);

    event EmergencyRevoked(bytes32 indexed role, address indexed account, address indexed guardian);

    function emergencyRevoke(bytes32 role, address account) external onlyRole(GUARDIAN_ROLE) {
        if (role == DEFAULT_ADMIN_ROLE || role == GUARDIAN_ROLE) revert NotRevocableByGuardian(role);
        if (_revokeRole(role, account)) emit EmergencyRevoked(role, account, msg.sender);
    }

    /// @dev Roles that must never be combined with DEFAULT_ADMIN_ROLE.
    function _operationalRoles() internal view virtual returns (bytes32[] memory);

    function _holdsOperationalRole(address account) internal view returns (bool) {
        bytes32[] memory roles = _operationalRoles();
        for (uint256 i = 0; i < roles.length; i++) {
            if (hasRole(roles[i], account)) return true;
        }
        return false;
    }

    function _grantRole(bytes32 role, address account) internal virtual override returns (bool) {
        if (role == DEFAULT_ADMIN_ROLE) {
            if (_holdsOperationalRole(account)) revert RoleConflict(account, role);
        } else if (hasRole(DEFAULT_ADMIN_ROLE, account)) {
            revert RoleConflict(account, role);
        }
        return super._grantRole(role, account);
    }
}
