// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {ValuationOracle} from "../src/ValuationOracle.sol";

/// @notice Adds the appraiser oracle (docs/dinh-gia-ai-oracle.md) to a lab, fresh or deployed earlier.
/// demo-up.sh runs it when the deployments JSON has no ValuationOracle with code, then merges
/// VALUATION_OUT into that JSON.
///
/// - DEFAULT_ADMIN_ROLE: the admin wallet, like every other lab contract until the handover moves it
///   to AdminTimelock (POST /governance/admin/handover now includes this contract).
/// - GUARDIAN_ROLE: AdminMultisig (2-of-3) — suspends an appraiser at once (emergencyRevoke).
/// - Two licensed lab appraisers (public test mnemonic index 12 and 13). Index 14 is left out on
///   purpose so the demo can add a third appraiser through the admin path.
contract DeployValuationOracle is Script {
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant APPRAISER_1 = 0xFABB0ac9d68B0B445fB7357272Ff202C5651694a;
    address constant APPRAISER_2 = 0x1CBd3b2770909D4e10f157cABC84C7264073C9Ec;

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY", uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address guardian = vm.envOr("ADMIN_MULTISIG", address(0));
        vm.startBroadcast(deployerKey);
        ValuationOracle oracle = new ValuationOracle(
            ADMIN,
            guardian,
            vm.envOr("VAL_MIN_APPRAISERS", uint256(1)),
            vm.envOr("VAL_MAX_SPREAD_BPS", uint256(1500)),
            vm.envOr("VAL_MAX_VALIDITY", uint256(180 days))
        );
        uint64 until = uint64(block.timestamp + 730 days);
        oracle.addAppraiser(APPRAISER_1, "LAB-TDV-001", until);
        oracle.addAppraiser(APPRAISER_2, "LAB-TDV-002", until);
        vm.stopBroadcast();
        vm.writeFile(vm.envString("VALUATION_OUT"), vm.toString(address(oracle)));
        console2.log("ValuationOracle", address(oracle), "guardian", guardian);
    }
}
