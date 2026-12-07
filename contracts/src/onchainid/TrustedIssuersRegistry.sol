// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "../SeparatedAccessControl.sol";

/// @title TrustedIssuersRegistry — which ClaimIssuers are trusted, and for which topics (ERC-3643)
contract TrustedIssuersRegistry is SeparatedAccessControl {
    uint256 public constant MAX_ISSUERS = 50;
    uint256 public constant MAX_TOPICS_PER_ISSUER = 15;

    address[] private _issuers;
    mapping(address => uint256[]) private _issuerTopics;

    event TrustedIssuerAdded(address indexed issuer, uint256[] topics);
    event TrustedIssuerRemoved(address indexed issuer);
    event ClaimTopicsUpdated(address indexed issuer, uint256[] topics);

    error IssuerExists();
    error IssuerNotFound();
    error BadTopics();
    error TooManyIssuers();

    constructor(address admin) {
        require(admin != address(0), "admin=0");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](0);
    }

    function addTrustedIssuer(address issuer, uint256[] calldata topics) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (issuer == address(0)) revert IssuerNotFound();
        if (isTrustedIssuer(issuer)) revert IssuerExists();
        if (topics.length == 0 || topics.length > MAX_TOPICS_PER_ISSUER) revert BadTopics();
        if (_issuers.length >= MAX_ISSUERS) revert TooManyIssuers();
        _issuers.push(issuer);
        _issuerTopics[issuer] = topics;
        emit TrustedIssuerAdded(issuer, topics);
    }

    function removeTrustedIssuer(address issuer) external onlyRole(DEFAULT_ADMIN_ROLE) {
        for (uint256 i = 0; i < _issuers.length; i++) {
            if (_issuers[i] == issuer) {
                _issuers[i] = _issuers[_issuers.length - 1];
                _issuers.pop();
                delete _issuerTopics[issuer];
                emit TrustedIssuerRemoved(issuer);
                return;
            }
        }
        revert IssuerNotFound();
    }

    function updateIssuerClaimTopics(address issuer, uint256[] calldata topics) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (!isTrustedIssuer(issuer)) revert IssuerNotFound();
        if (topics.length == 0 || topics.length > MAX_TOPICS_PER_ISSUER) revert BadTopics();
        _issuerTopics[issuer] = topics;
        emit ClaimTopicsUpdated(issuer, topics);
    }

    function getTrustedIssuers() external view returns (address[] memory) {
        return _issuers;
    }

    function isTrustedIssuer(address issuer) public view returns (bool) {
        return _issuerTopics[issuer].length > 0;
    }

    function getTrustedIssuerClaimTopics(address issuer) external view returns (uint256[] memory) {
        return _issuerTopics[issuer];
    }

    function hasClaimTopic(address issuer, uint256 topic) public view returns (bool) {
        uint256[] storage t = _issuerTopics[issuer];
        for (uint256 i = 0; i < t.length; i++) {
            if (t[i] == topic) return true;
        }
        return false;
    }

    function getTrustedIssuersForClaimTopic(uint256 topic) external view returns (address[] memory out) {
        uint256 n = 0;
        for (uint256 i = 0; i < _issuers.length; i++) {
            if (hasClaimTopic(_issuers[i], topic)) n++;
        }
        out = new address[](n);
        n = 0;
        for (uint256 i = 0; i < _issuers.length; i++) {
            if (hasClaimTopic(_issuers[i], topic)) out[n++] = _issuers[i];
        }
    }
}
