// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {RiskAnchor} from "../src/RiskAnchor.sol";

/// @notice Adds RiskAnchor to a lab deployed before AML anchoring existed,
/// keeping every other contract and on-chain state.
/// demo-up.sh runs it when the deployments JSON has no RiskAnchor with code, then
/// merges RISKANCHOR_OUT into that JSON.
contract DeployRiskAnchor is Script {
    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY",
            uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        vm.startBroadcast(deployerKey);
        RiskAnchor risk = new RiskAnchor(registry);
        vm.stopBroadcast();
        vm.writeFile(vm.envString("RISKANCHOR_OUT"), vm.toString(address(risk)));
        console2.log("RiskAnchor", address(risk));
    }
}
