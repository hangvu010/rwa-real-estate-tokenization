// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {DocumentRegistry} from "../src/DocumentRegistry.sol";

/// @notice Adds DocumentRegistry to a lab that was deployed before EIP-712 signing existed,
/// keeping every other contract (and the assets / KYC already on chain).
/// demo-up.sh runs it when the deployments JSON has no DocumentRegistry with code, then
/// merges DOCREG_OUT into that JSON.
contract DeployDocumentRegistry is Script {
    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY",
            uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        vm.startBroadcast(deployerKey);
        DocumentRegistry documents = new DocumentRegistry(registry);
        vm.stopBroadcast();
        vm.writeFile(vm.envString("DOCREG_OUT"), vm.toString(address(documents)));
        console2.log("DocumentRegistry", address(documents));
    }
}
