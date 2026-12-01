// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {DividendDistributor} from "../src/DividendDistributor.sol";

/// @notice Adds DividendDistributor to a lab deployed before Merkle dividends existed,
/// keeping every other contract and on-chain state.
/// demo-up.sh runs it when the deployments JSON has no DividendDistributor with code, then
/// merges DIVIDENDS_OUT into that JSON.
contract DeployDividendDistributor is Script {
    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY",
            uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address usdc = vm.envAddress("MOCK_USDC");
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        vm.startBroadcast(deployerKey);
        DividendDistributor dividends = new DividendDistributor(usdc, registry);
        vm.stopBroadcast();
        vm.writeFile(vm.envString("DIVIDENDS_OUT"), vm.toString(address(dividends)));
        console2.log("DividendDistributor", address(dividends));
    }
}
