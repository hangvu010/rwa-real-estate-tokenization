// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "./SeparatedAccessControl.sol";
import {AssetToken} from "./AssetToken.sol";
import {IIdentityRegistry} from "./IIdentityRegistry.sol";

/// @title AssetFactory — deploys one AssetToken per real-estate listing
contract AssetFactory is SeparatedAccessControl {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    IIdentityRegistry public immutable identityRegistry;
    /// @notice DEFAULT_ADMIN_ROLE given to every new AssetToken (admin EOA, then the admin timelock).
    address public admin;
    /// @notice PAUSER_ROLE given to every new AssetToken (0 = none; the admin multisig after handover).
    address public assetPauser;

    /// @notice The OfferingEscrow: sole minter of assets created with createOfferingAsset (0 = not set).
    address public offeringMinter;

    address[] public allAssets;
    /// @notice true for every AssetToken this factory created (AssetGovernanceFactory checks it).
    mapping(address => bool) public isAsset;

    event AssetCreated(address indexed token, address indexed issuer, string name, string symbol, string metadataURI);
    event AssetRolesUpdated(address admin, address pauser);
    event OfferingMinterUpdated(address minter);
    event OfferingAssetCreated(address indexed token, uint256 maxSupply, address minter);

    error OfferingMinterNotSet();

    constructor(address admin_, address issuer, address identityRegistry_) {
        require(admin_ != address(0) && issuer != address(0), "role=0");
        require(identityRegistry_ != address(0), "registry=0");

        admin = admin_;
        identityRegistry = IIdentityRegistry(identityRegistry_);

        _grantRole(DEFAULT_ADMIN_ROLE, admin_);
        _grantRole(ISSUER_ROLE, issuer);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](1);
        roles[0] = ISSUER_ROLE;
    }

    /// @notice Factory config: who administers / may emergency-pause assets created from now on.
    /// Assets created earlier keep their roles (move them with grantRole on each asset).
    // slither-disable-next-line missing-zero-check (pauser = 0 disables emergency pause on new assets)
    function setAssetRoles(address admin_, address pauser) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(admin_ != address(0), "admin=0");
        admin = admin_;
        assetPauser = pauser;
        emit AssetRolesUpdated(admin_, pauser);
    }

    function createAsset(string calldata name, string calldata symbol, string calldata metadataURI)
        external
        onlyRole(ISSUER_ROLE)
        returns (address token)
    {
        return _createAsset(name, symbol, metadataURI, bytes32(0));
    }

    /// @notice Same as createAsset, plus the sha256 of the metadata bytes at `metadataURI`.
    function createAssetWithHash(
        string calldata name,
        string calldata symbol,
        string calldata metadataURI,
        bytes32 metadataHash
    ) external onlyRole(ISSUER_ROLE) returns (address token) {
        return _createAsset(name, symbol, metadataURI, metadataHash);
    }

    function _createAsset(
        string calldata name,
        string calldata symbol,
        string calldata metadataURI,
        bytes32 metadataHash
    ) internal returns (address token) {
        AssetToken t = new AssetToken(
            name, symbol, admin, msg.sender, address(identityRegistry), metadataURI, metadataHash, assetPauser
        );
        token = address(t);
        allAssets.push(token);
        isAsset[token] = true;
        emit AssetCreated(token, msg.sender, name, symbol, metadataURI);
    }

    function setOfferingMinter(address minter) external onlyRole(DEFAULT_ADMIN_ROLE) {
        // address(0) is allowed on purpose: it stops new offering assets until a minter is set.
        // slither-disable-next-line missing-zero-check
        offeringMinter = minter;
        emit OfferingMinterUpdated(minter);
    }

    /// @notice New-flow asset (spec F3): supply fixed at `maxSupply`, minted only by the offering escrow
    /// when an offering succeeds. No issuer minting.
    function createOfferingAsset(
        string calldata name,
        string calldata symbol,
        string calldata metadataURI,
        bytes32 metadataHash,
        uint256 maxSupply
    ) external onlyRole(ISSUER_ROLE) returns (address token) {
        address minter = offeringMinter;
        if (minter == address(0)) revert OfferingMinterNotSet();
        token = _createAsset(name, symbol, metadataURI, metadataHash);
        emit OfferingAssetCreated(token, maxSupply, minter);
        AssetToken(token).initSupplyRules(maxSupply, minter);
    }

    function assetCount() external view returns (uint256) {
        return allAssets.length;
    }
}
