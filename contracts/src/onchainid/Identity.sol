// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IClaimIssuer} from "./IClaimIssuer.sol";

/// @title Identity — ONCHAINID-style identity contract (ERC-734 keys + ERC-735 claims)
/// @notice One per investor (or issuer). Keys are keccak256(abi.encode(address)).
/// Purposes: 1 MANAGEMENT (manages keys, implies every purpose), 2 ACTION (calls other contracts),
/// 3 CLAIM (adds/removes claims), 4 ENCRYPTION. The investor wallet is the management key; the
/// platform's compliance wallet gets a CLAIM key so it can attach and remove KYC claims.
/// A claim is accepted only if its issuer (a ClaimIssuer) says the signature is valid.
contract Identity {
    uint256 internal constant MANAGEMENT = 1;
    uint256 internal constant ACTION = 2;
    uint256 internal constant CLAIM = 3;

    struct Key {
        uint256[] purposes;
        uint256 keyType;
        bytes32 key;
    }

    struct Claim {
        uint256 topic;
        uint256 scheme;
        address issuer;
        bytes signature;
        bytes data;
        string uri;
    }

    struct Execution {
        address to;
        uint256 value;
        bytes data;
        bool approved;
        bool executed;
    }

    mapping(bytes32 => Key) private _keys;
    mapping(uint256 => bytes32[]) private _keysByPurpose;
    mapping(bytes32 => Claim) private _claims;
    mapping(uint256 => bytes32[]) private _claimsByTopic;
    mapping(uint256 => Execution) private _executions;
    uint256 private _executionNonce;

    event KeyAdded(bytes32 indexed key, uint256 indexed purpose, uint256 indexed keyType);
    event KeyRemoved(bytes32 indexed key, uint256 indexed purpose, uint256 indexed keyType);
    event ClaimAdded(
        bytes32 indexed claimId,
        uint256 indexed topic,
        uint256 scheme,
        address indexed issuer,
        bytes signature,
        bytes data,
        string uri
    );
    event ClaimChanged(
        bytes32 indexed claimId,
        uint256 indexed topic,
        uint256 scheme,
        address indexed issuer,
        bytes signature,
        bytes data,
        string uri
    );
    event ClaimRemoved(
        bytes32 indexed claimId,
        uint256 indexed topic,
        uint256 scheme,
        address indexed issuer,
        bytes signature,
        bytes data,
        string uri
    );
    event ExecutionRequested(uint256 indexed executionId, address indexed to, uint256 indexed value, bytes data);
    event Approved(uint256 indexed executionId, bool approved);
    event Executed(uint256 indexed executionId, address indexed to, uint256 indexed value, bytes data);
    event ExecutionFailed(uint256 indexed executionId, address indexed to, uint256 indexed value, bytes data);

    error NotManagementKey();
    error NotClaimKey();
    error NotActionKey();
    error KeyAlreadyHasPurpose();
    error KeyNotFound();
    error InvalidClaim();
    error ClaimNotFound();
    error AlreadyExecuted();
    error ZeroAddress();

    constructor(address managementKey, address claimAgent) {
        if (managementKey == address(0)) revert ZeroAddress();
        _addKey(keccak256(abi.encode(managementKey)), MANAGEMENT, 1);
        if (claimAgent != address(0)) _addKey(keccak256(abi.encode(claimAgent)), CLAIM, 1);
    }

    modifier onlyManager() {
        if (msg.sender != address(this) && !keyHasPurpose(keccak256(abi.encode(msg.sender)), MANAGEMENT)) {
            revert NotManagementKey();
        }
        _;
    }

    modifier onlyClaimKey() {
        if (msg.sender != address(this) && !keyHasPurpose(keccak256(abi.encode(msg.sender)), CLAIM)) {
            revert NotClaimKey();
        }
        _;
    }

    // ------------------------------------------------------------ ERC-734 keys

    function getKey(bytes32 key) external view returns (uint256[] memory purposes, uint256 keyType, bytes32 k) {
        Key storage s = _keys[key];
        return (s.purposes, s.keyType, s.key);
    }

    function getKeysByPurpose(uint256 purpose) external view returns (bytes32[] memory) {
        return _keysByPurpose[purpose];
    }

    /// @notice A MANAGEMENT key has every purpose (ONCHAINID convention).
    function keyHasPurpose(bytes32 key, uint256 purpose) public view returns (bool) {
        Key storage s = _keys[key];
        if (s.key == bytes32(0)) return false;
        for (uint256 i = 0; i < s.purposes.length; i++) {
            if (s.purposes[i] == MANAGEMENT || s.purposes[i] == purpose) return true;
        }
        return false;
    }

    function addKey(bytes32 key, uint256 purpose, uint256 keyType) external onlyManager returns (bool) {
        _addKey(key, purpose, keyType);
        return true;
    }

    function removeKey(bytes32 key, uint256 purpose) external onlyManager returns (bool) {
        Key storage s = _keys[key];
        if (s.key == bytes32(0)) revert KeyNotFound();
        uint256[] storage p = s.purposes;
        bool found = false;
        for (uint256 i = 0; i < p.length; i++) {
            if (p[i] == purpose) {
                p[i] = p[p.length - 1];
                p.pop();
                found = true;
                break;
            }
        }
        if (!found) revert KeyNotFound();
        bytes32[] storage byP = _keysByPurpose[purpose];
        for (uint256 i = 0; i < byP.length; i++) {
            if (byP[i] == key) {
                byP[i] = byP[byP.length - 1];
                byP.pop();
                break;
            }
        }
        uint256 keyType = s.keyType;
        if (p.length == 0) delete _keys[key];
        emit KeyRemoved(key, purpose, keyType);
        return true;
    }

    function _addKey(bytes32 key, uint256 purpose, uint256 keyType) internal {
        Key storage s = _keys[key];
        if (s.key == key) {
            for (uint256 i = 0; i < s.purposes.length; i++) {
                if (s.purposes[i] == purpose) revert KeyAlreadyHasPurpose();
            }
        } else {
            s.key = key;
            s.keyType = keyType;
        }
        s.purposes.push(purpose);
        _keysByPurpose[purpose].push(key);
        emit KeyAdded(key, purpose, keyType);
    }

    // ------------------------------------------------------------ ERC-734 execute / approve

    /// @notice MANAGEMENT keys run any call at once; ACTION keys run calls to other contracts at once.
    /// Anything else waits for approve() by a key with the right purpose.
    function execute(address to, uint256 value, bytes calldata data) external payable returns (uint256 executionId) {
        executionId = _executionNonce++;
        _executions[executionId] = Execution({to: to, value: value, data: data, approved: false, executed: false});
        emit ExecutionRequested(executionId, to, value, data);
        bytes32 sender = keccak256(abi.encode(msg.sender));
        if (keyHasPurpose(sender, MANAGEMENT) || (to != address(this) && keyHasPurpose(sender, ACTION))) {
            _approve(executionId, true);
        }
    }

    function approve(uint256 executionId, bool approved) external returns (bool) {
        Execution storage e = _executions[executionId];
        bytes32 sender = keccak256(abi.encode(msg.sender));
        if (e.to == address(this)) {
            if (!keyHasPurpose(sender, MANAGEMENT)) revert NotManagementKey();
        } else if (!keyHasPurpose(sender, ACTION)) {
            revert NotActionKey();
        }
        return _approve(executionId, approved);
    }

    function _approve(uint256 executionId, bool approved) internal returns (bool) {
        Execution storage e = _executions[executionId];
        if (e.executed) revert AlreadyExecuted();
        emit Approved(executionId, approved);
        e.approved = approved;
        if (!approved) return false;
        e.executed = true;
        // slither-disable-next-line arbitrary-send-eth,low-level-calls (approved by a MANAGEMENT/ACTION key)
        (bool ok,) = e.to.call{value: e.value}(e.data);
        // The outcome event can only be emitted after the call; state was finalised before it.
        // slither-disable-next-line reentrancy-events
        if (ok) emit Executed(executionId, e.to, e.value, e.data);
        // slither-disable-next-line reentrancy-events
        else emit ExecutionFailed(executionId, e.to, e.value, e.data);
        return ok;
    }

    // ------------------------------------------------------------ ERC-735 claims

    /// @notice claimId = keccak256(abi.encode(issuer, topic)): one claim per issuer and topic, re-adding replaces it.
    function addClaim(
        uint256 topic,
        uint256 scheme,
        address issuer,
        bytes calldata signature,
        bytes calldata data,
        string calldata uri
    ) external onlyClaimKey returns (bytes32 claimId) {
        if (issuer != address(this) && !IClaimIssuer(issuer).isClaimValid(address(this), topic, signature, data)) {
            revert InvalidClaim();
        }
        claimId = keccak256(abi.encode(issuer, topic));
        Claim storage c = _claims[claimId];
        bool existed = c.issuer != address(0);
        c.topic = topic;
        c.scheme = scheme;
        c.issuer = issuer;
        c.signature = signature;
        c.data = data;
        c.uri = uri;
        if (existed) {
            emit ClaimChanged(claimId, topic, scheme, issuer, signature, data, uri);
        } else {
            _claimsByTopic[topic].push(claimId);
            emit ClaimAdded(claimId, topic, scheme, issuer, signature, data, uri);
        }
    }

    function removeClaim(bytes32 claimId) external onlyClaimKey returns (bool) {
        Claim storage c = _claims[claimId];
        if (c.issuer == address(0)) revert ClaimNotFound();
        uint256 topic = c.topic;
        bytes32[] storage ids = _claimsByTopic[topic];
        for (uint256 i = 0; i < ids.length; i++) {
            if (ids[i] == claimId) {
                ids[i] = ids[ids.length - 1];
                ids.pop();
                break;
            }
        }
        emit ClaimRemoved(claimId, topic, c.scheme, c.issuer, c.signature, c.data, c.uri);
        delete _claims[claimId];
        return true;
    }

    function getClaim(bytes32 claimId)
        external
        view
        returns (
            uint256 topic,
            uint256 scheme,
            address issuer,
            bytes memory signature,
            bytes memory data,
            string memory uri
        )
    {
        Claim storage c = _claims[claimId];
        return (c.topic, c.scheme, c.issuer, c.signature, c.data, c.uri);
    }

    function getClaimIdsByTopic(uint256 topic) external view returns (bytes32[] memory) {
        return _claimsByTopic[topic];
    }
}
