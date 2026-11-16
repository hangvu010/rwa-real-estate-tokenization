// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title AssetToken — compliance-gated ERC-20 for one real-estate asset
contract AssetToken is ERC20, AccessControl, Pausable {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");

    IdentityRegistry public immutable identityRegistry;
    string public metadataURI;
    /// @notice sha256 of the exact metadata bytes addressed by `metadataURI`.
    bytes32 public metadataHash;
    mapping(address => bool) private _frozen;
    bool private _forcing;

    event Frozen(address indexed account, bool status);
    event MetadataURIUpdated(string uri);
    event MetadataUpdated(string uri, bytes32 contentHash);
    event ForcedTransfer(address indexed from, address indexed to, uint256 amount);

    error NotVerified(address account);
    error AccountFrozen(address account);

    constructor(
        string memory name_,
        string memory symbol_,
        address admin,
        address issuer,
        address compliance,
        address identityRegistry_,
        string memory metadataURI_,
        bytes32 metadataHash_
    ) ERC20(name_, symbol_) {
        require(admin != address(0) && issuer != address(0) && compliance != address(0), "role=0");
        require(identityRegistry_ != address(0), "registry=0");

        identityRegistry = IdentityRegistry(identityRegistry_);
        metadataURI = metadataURI_;
        metadataHash = metadataHash_;

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ISSUER_ROLE, issuer);
        _grantRole(COMPLIANCE_ROLE, compliance);
    }

    function setMetadataURI(string calldata uri) external onlyRole(ISSUER_ROLE) {
        metadataURI = uri;
        emit MetadataURIUpdated(uri);
    }

    /// @notice Issuer publishes a new metadata CID and the sha256 of those exact bytes.
    function setMetadata(string calldata uri, bytes32 contentHash) external onlyRole(ISSUER_ROLE) {
        metadataURI = uri;
        metadataHash = contentHash;
        emit MetadataURIUpdated(uri);
        emit MetadataUpdated(uri, contentHash);
    }

    function mint(address to, uint256 amount) external onlyRole(ISSUER_ROLE) {
        _mint(to, amount);
    }

    function setFrozen(address account, bool frozen) external onlyRole(COMPLIANCE_ROLE) {
        _frozen[account] = frozen;
        emit Frozen(account, frozen);
    }

    function isFrozen(address account) external view returns (bool) {
        return _frozen[account];
    }

    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _pause();
    }

    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _unpause();
    }

    /// @notice Admin recovery — bypasses whitelist/frozen/pause checks.
    function forcedTransfer(address from, address to, uint256 amount)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
    {
        _forcing = true;
        _update(from, to, amount);
        _forcing = false;
        emit ForcedTransfer(from, to, amount);
    }

    /// @dev Compliance gate: verified + not frozen + not paused (skipped during forcedTransfer).
    function _update(address from, address to, uint256 amount) internal override {
        if (!_forcing) {
            _requireNotPaused();
            if (from != address(0)) {
                if (_frozen[from]) revert AccountFrozen(from);
                if (!identityRegistry.isVerified(from)) revert NotVerified(from);
            }
            if (to != address(0)) {
                if (_frozen[to]) revert AccountFrozen(to);
                if (!identityRegistry.isVerified(to)) revert NotVerified(to);
            }
        }
        super._update(from, to, amount);
    }
}
