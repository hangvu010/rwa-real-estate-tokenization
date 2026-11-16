// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Marketplace} from "../src/Marketplace.sol";
import {PrimarySale} from "../src/PrimarySale.sol";

/// @notice Deploys lab stack to Anvil and writes ../deployments/local.json
contract Deploy is Script {
    // Anvil default mnemonic accounts 0–2
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant ISSUER = 0x70997970C51812dc3A010C7d01b50e0d17dc79C8;
    address constant COMPLIANCE = 0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC;

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY",
            uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );

        vm.startBroadcast(deployerKey);

        IdentityRegistry registry = new IdentityRegistry(ADMIN, COMPLIANCE);
        AssetFactory factory = new AssetFactory(ADMIN, ISSUER, COMPLIANCE, address(registry));
        MockUSDC usdc = new MockUSDC();
        Marketplace market = new Marketplace(address(usdc), address(registry));
        // One PrimarySale for every property. Issuer opens a sale per asset later.
        PrimarySale sale = new PrimarySale(ADMIN, ISSUER, address(usdc));

        vm.stopBroadcast();

        string memory json = string.concat(
            "{\n",
            '  "chainId": 31337,\n',
            '  "rpcUrl": "http://127.0.0.1:8545",\n',
            '  "IdentityRegistry": "',
            vm.toString(address(registry)),
            '",\n',
            '  "AssetFactory": "',
            vm.toString(address(factory)),
            '",\n',
            '  "MockUSDC": "',
            vm.toString(address(usdc)),
            '",\n',
            '  "Marketplace": "',
            vm.toString(address(market)),
            '",\n',
            '  "PrimarySale": "',
            vm.toString(address(sale)),
            '",\n',
            '  "accounts": {\n',
            '    "admin": "',
            vm.toString(ADMIN),
            '",\n',
            '    "issuer": "',
            vm.toString(ISSUER),
            '",\n',
            '    "compliance": "',
            vm.toString(COMPLIANCE),
            '"\n',
            "  }\n",
            "}\n"
        );

        vm.writeFile("../deployments/local.json", json);
        console2.log("Wrote deployments/local.json");
        console2.log("IdentityRegistry", address(registry));
        console2.log("AssetFactory", address(factory));
        console2.log("MockUSDC", address(usdc));
        console2.log("Marketplace", address(market));
        console2.log("PrimarySale", address(sale));
    }
}
