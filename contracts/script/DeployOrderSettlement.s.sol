// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {OrderSettlement} from "../src/OrderSettlement.sol";

/// @notice Deploys OrderSettlement next to an existing MockUSDC and ClaimIdentityRegistry.
contract DeployOrderSettlement is Script {
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant ISSUER = 0x70997970C51812dc3A010C7d01b50e0d17dc79C8;

    function run() external {
        uint256 deployerKey = (block.chainid == 31337 || block.chainid == 2026)
            ? vm.envOr(
                "DEPLOYER_PRIVATE_KEY",
                uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
            )
            : vm.envUint("DEPLOYER_PRIVATE_KEY");
        address usdc = vm.envAddress("MOCK_USDC");
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        address admin = vm.envOr("ORDER_SETTLEMENT_ADMIN", ADMIN);
        address operator = vm.envOr("ORDER_SETTLEMENT_OPERATOR", ISSUER);
        address feeRecipient = vm.envOr("ORDER_SETTLEMENT_FEE_RECIPIENT", admin);
        address taxWallet = vm.envOr("ORDER_SETTLEMENT_TAX_WALLET", admin);
        address valuationOracle = vm.envOr("VALUATION_ORACLE", address(0));

        vm.startBroadcast(deployerKey);
        OrderSettlement settlement =
            new OrderSettlement(usdc, registry, admin, operator, feeRecipient, taxWallet, valuationOracle);
        vm.stopBroadcast();

        string memory out = vm.envOr("ORDER_SETTLEMENT_OUT", string(""));
        if (bytes(out).length > 0) {
            vm.writeFile(out, vm.toString(address(settlement)));
        }
        console2.log("OrderSettlement", address(settlement));
    }
}
