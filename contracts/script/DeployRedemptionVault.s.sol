// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {RedemptionVault} from "../src/RedemptionVault.sol";

/// @notice Deploys RedemptionVault next to an existing MockUSDC.
/// Per-asset admins must still grant AssetToken.BURNER_ROLE to the vault, compliance must
/// whitelist the vault, and admin/governance must registerPropertyRecord per asset.
contract DeployRedemptionVault is Script {
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;

    function run() external {
        uint256 deployerKey = (block.chainid == 31337 || block.chainid == 2026)
            ? vm.envOr(
                "DEPLOYER_PRIVATE_KEY",
                uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
            )
            : vm.envUint("DEPLOYER_PRIVATE_KEY");
        address usdc = vm.envAddress("MOCK_USDC");
        address admin = vm.envOr("REDEMPTION_VAULT_ADMIN", ADMIN);

        vm.startBroadcast(deployerKey);
        RedemptionVault vault = new RedemptionVault(usdc, admin);
        vm.stopBroadcast();

        string memory out = vm.envOr("REDEMPTION_VAULT_OUT", string(""));
        if (bytes(out).length > 0) {
            vm.writeFile(out, vm.toString(address(vault)));
        }
        console2.log("RedemptionVault", address(vault));
    }
}
