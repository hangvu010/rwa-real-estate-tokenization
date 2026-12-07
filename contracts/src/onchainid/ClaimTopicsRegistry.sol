// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SeparatedAccessControl} from "../SeparatedAccessControl.sol";

/// @title ClaimTopicsRegistry — topics every investor identity must hold (ERC-3643)
contract ClaimTopicsRegistry is SeparatedAccessControl {
    uint256 public constant MAX_TOPICS = 15;
    uint256[] private _topics;

    event ClaimTopicAdded(uint256 indexed topic);
    event ClaimTopicRemoved(uint256 indexed topic);

    error TopicExists();
    error TopicNotFound();
    error TooManyTopics();

    constructor(address admin) {
        require(admin != address(0), "admin=0");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function _operationalRoles() internal pure override returns (bytes32[] memory roles) {
        roles = new bytes32[](0);
    }

    function addClaimTopic(uint256 topic) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (_topics.length >= MAX_TOPICS) revert TooManyTopics();
        for (uint256 i = 0; i < _topics.length; i++) {
            if (_topics[i] == topic) revert TopicExists();
        }
        _topics.push(topic);
        emit ClaimTopicAdded(topic);
    }

    function removeClaimTopic(uint256 topic) external onlyRole(DEFAULT_ADMIN_ROLE) {
        for (uint256 i = 0; i < _topics.length; i++) {
            if (_topics[i] == topic) {
                _topics[i] = _topics[_topics.length - 1];
                _topics.pop();
                emit ClaimTopicRemoved(topic);
                return;
            }
        }
        revert TopicNotFound();
    }

    function getClaimTopics() external view returns (uint256[] memory) {
        return _topics;
    }
}
