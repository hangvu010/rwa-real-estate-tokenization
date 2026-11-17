// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title SeparatedAccessControl — separation of duties for the lab contracts
/// @notice DEFAULT_ADMIN_ROLE only manages roles (and pause where offered). An
/// account holding DEFAULT_ADMIN_ROLE can never also hold an operational role
/// (issuer, compliance), and an operational account can never become admin.
/// So the admin cannot grant itself COMPLIANCE_ROLE to run KYC, and compliance
/// cannot gain role-management power.
abstract contract SeparatedAccessControl is AccessControl {
    error RoleConflict(address account, bytes32 role);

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
