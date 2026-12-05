// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AdminMultisig} from "../src/AdminMultisig.sol";
import {AssetGovernanceFactory} from "../src/AssetGovernanceFactory.sol";
import {GovernorDeployer, TimelockDeployer} from "../src/GovernanceDeployers.sol";

/// @notice Adds holder governance + admin multisig/timelock to a lab (fresh or deployed earlier).
/// demo-up.sh runs it when the deployments JSON has no AssetGovernanceFactory with code, then merges
/// GOVERNANCE_OUT (a JSON object) into that JSON.
///
/// - AssetFactory deployed before governance creates AssetTokens without vote checkpoints. If the
///   current factory is that old version (no assetPauser()), a new AssetFactory is deployed and the
///   old address is kept as AssetFactoryLegacy: old assets keep working but cannot enable voting.
/// - AdminMultisig 2-of-3: admin (Anvil #0) + two board signers (mnemonic index 10, 11). The board
///   signers never send transactions; they sign EIP-712 confirmations that anyone relays.
/// - AdminTimelock: TimelockController, proposer/canceller = multisig, executor = anyone.
///   Nothing is handed over here: the admin EOA keeps its roles until HandoverAdmin runs, so the
///   rest of the lab (and its tests) behaves exactly as before.
contract DeployGovernance is Script {
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant ISSUER = 0x70997970C51812dc3A010C7d01b50e0d17dc79C8;
    // Public test mnemonic, index 10 and 11 (lab only).
    address constant BOARD_1 = 0xBcd4042DE499D14e55001CcbB24a551F3b954096;
    address constant BOARD_2 = 0x71bE63f3384f5fb98995898A86B02Fb2426c5788;

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY", uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        address factoryAddr = vm.envAddress("ASSET_FACTORY");
        uint256 adminDelay = vm.envOr("ADMIN_TIMELOCK_DELAY", uint256(120));
        AssetGovernanceFactory.Config memory cfg = AssetGovernanceFactory.Config({
            votingDelay: uint48(vm.envOr("GOV_VOTING_DELAY", uint256(1))),
            votingPeriod: uint32(vm.envOr("GOV_VOTING_PERIOD", uint256(20))),
            proposalThreshold: vm.envOr("GOV_PROPOSAL_THRESHOLD", uint256(1e18)),
            quorumPercent: vm.envOr("GOV_QUORUM_PERCENT", uint256(20)),
            timelockDelay: vm.envOr("GOV_TIMELOCK_DELAY", uint256(60))
        });

        bool factoryHasGovernance;
        try AssetFactory(factoryAddr).assetPauser() returns (address) {
            factoryHasGovernance = true;
        } catch {}

        vm.startBroadcast(deployerKey);
        address legacy;
        if (!factoryHasGovernance) {
            legacy = factoryAddr;
            factoryAddr = address(new AssetFactory(ADMIN, ISSUER, registry));
        }
        address[] memory owners = new address[](3);
        owners[0] = ADMIN;
        owners[1] = BOARD_1;
        owners[2] = BOARD_2;
        AdminMultisig multisig = new AdminMultisig(owners, 2);

        address[] memory proposers = new address[](1);
        proposers[0] = address(multisig);
        address[] memory executors = new address[](1);
        executors[0] = address(0);
        TimelockController adminTimelock = new TimelockController(adminDelay, proposers, executors, address(0));

        GovernorDeployer gd = new GovernorDeployer();
        TimelockDeployer td = new TimelockDeployer();
        AssetGovernanceFactory govFactory =
            new AssetGovernanceFactory(ADMIN, AssetFactory(factoryAddr), gd, td, cfg, address(multisig));
        vm.stopBroadcast();

        string memory k = "gov";
        vm.serializeAddress(k, "AssetFactory", factoryAddr);
        if (legacy != address(0)) vm.serializeAddress(k, "AssetFactoryLegacy", legacy);
        vm.serializeAddress(k, "AdminMultisig", address(multisig));
        vm.serializeAddress(k, "AdminTimelock", address(adminTimelock));
        vm.serializeAddress(k, "GovernorDeployer", address(gd));
        vm.serializeAddress(k, "TimelockDeployer", address(td));
        string memory json = vm.serializeAddress(k, "AssetGovernanceFactory", address(govFactory));
        vm.writeJson(json, vm.envString("GOVERNANCE_OUT"));

        console2.log("AssetFactory", factoryAddr, legacy != address(0) ? "(new, old kept as legacy)" : "");
        console2.log("AdminMultisig", address(multisig));
        console2.log("AdminTimelock", address(adminTimelock));
        console2.log("AssetGovernanceFactory", address(govFactory));
    }
}
