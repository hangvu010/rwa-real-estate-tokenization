// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {AssetGovernor} from "./AssetGovernor.sol";
import {AssetToken} from "./AssetToken.sol";
import {PropertyRecord} from "./PropertyRecord.sol";

/// @dev Governor bytecode is ~21 KB, so it cannot sit inside AssetGovernanceFactory together with
/// TimelockController (EIP-170 caps a contract at 24,576 bytes). These deployers only run `new`;
/// they hold no state and no rights, so calling them directly just creates unused contracts.
contract GovernorDeployer {
    function deploy(
        string calldata name,
        AssetToken asset,
        TimelockController timelock,
        uint48 votingDelay,
        uint32 votingPeriod,
        uint256 proposalThreshold,
        uint256 quorumPercent
    ) external returns (address) {
        // msg.sender is AssetGovernanceFactory: it may call setMarketplace after deploy.
        return address(
            new AssetGovernor(
                name, asset, timelock, votingDelay, votingPeriod, proposalThreshold, quorumPercent, msg.sender
            )
        );
    }
}

contract TimelockDeployer {
    /// @param admin temporary admin (the factory) that wires roles and then renounces.
    function deployTimelock(uint256 minDelay, address admin) external returns (address) {
        address[] memory proposers = new address[](0);
        address[] memory executors = new address[](1);
        executors[0] = address(0); // ai cũng thực thi được sau khi hết thời gian khóa
        return address(new TimelockController(minDelay, proposers, executors, admin));
    }

    function deployRecord(address asset, address governance) external returns (address) {
        return address(new PropertyRecord(asset, governance));
    }
}
