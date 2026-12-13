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

    struct Deployed {
        address factory;
        address legacy;
        address multisig;
        address adminTimelock;
        address governorDeployer;
        address timelockDeployer;
        address govFactory;
        address offeringFactory;
        address offeringGovFactory;
    }

    function _config() internal view returns (AssetGovernanceFactory.Config memory) {
        return AssetGovernanceFactory.Config({
            votingDelay: uint48(vm.envOr("GOV_VOTING_DELAY", uint256(1))),
            votingPeriod: uint32(vm.envOr("GOV_VOTING_PERIOD", uint256(20))),
            proposalThreshold: vm.envOr("GOV_PROPOSAL_THRESHOLD", uint256(1e18)),
            quorumPercent: vm.envOr("GOV_QUORUM_PERCENT", uint256(20)),
            timelockDelay: vm.envOr("GOV_TIMELOCK_DELAY", uint256(60))
        });
    }

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY", uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address registry = vm.envAddress("IDENTITY_REGISTRY");
        Deployed memory d;
        d.factory = vm.envAddress("ASSET_FACTORY");
        // Optional: second AssetFactory used by the P0 dossier / OfferingEscrow flow.
        d.offeringFactory = vm.envOr("OFFERING_ASSET_FACTORY", address(0));

        bool factoryHasGovernance;
        try AssetFactory(d.factory).assetPauser() returns (address) {
            factoryHasGovernance = true;
        } catch {}

        vm.startBroadcast(deployerKey);
        if (!factoryHasGovernance) {
            d.legacy = d.factory;
            d.factory = address(new AssetFactory(ADMIN, ISSUER, registry));
        }
        d.multisig = address(_multisig());
        d.adminTimelock = address(_adminTimelock(d.multisig));
        d.governorDeployer = address(new GovernorDeployer());
        d.timelockDeployer = address(new TimelockDeployer());
        d.govFactory = address(
            new AssetGovernanceFactory(
                ADMIN,
                AssetFactory(d.factory),
                GovernorDeployer(d.governorDeployer),
                TimelockDeployer(d.timelockDeployer),
                _config(),
                d.multisig
            )
        );
        // New assets get the multisig as PAUSER from day one (fast 2-of-3 emergency pause even
        // before the admin handover); DEFAULT_ADMIN stays with the admin wallet until handover.
        AssetFactory(d.factory).setAssetRoles(ADMIN, d.multisig);
        if (d.offeringFactory != address(0)) {
            d.offeringGovFactory = address(
                new AssetGovernanceFactory(
                    ADMIN,
                    AssetFactory(d.offeringFactory),
                    GovernorDeployer(d.governorDeployer),
                    TimelockDeployer(d.timelockDeployer),
                    _config(),
                    d.multisig
                )
            );
            AssetFactory(d.offeringFactory).setAssetRoles(ADMIN, d.multisig);
        }
        // P2-04: wire Marketplace so createGovernance auto-sets escrow votes on each governor.
        address market = vm.envOr("MARKETPLACE", address(0));
        if (market != address(0)) {
            AssetGovernanceFactory(d.govFactory).setMarketplace(market);
            if (d.offeringGovFactory != address(0)) {
                AssetGovernanceFactory(d.offeringGovFactory).setMarketplace(market);
            }
        }
        vm.stopBroadcast();
        _write(d);
    }

    function _multisig() internal returns (AdminMultisig) {
        address[] memory owners = new address[](3);
        owners[0] = ADMIN;
        owners[1] = BOARD_1;
        owners[2] = BOARD_2;
        return new AdminMultisig(owners, 2);
    }

    function _adminTimelock(address multisig) internal returns (TimelockController) {
        address[] memory proposers = new address[](1);
        proposers[0] = multisig;
        address[] memory executors = new address[](1);
        executors[0] = address(0);
        return new TimelockController(vm.envOr("ADMIN_TIMELOCK_DELAY", uint256(120)), proposers, executors, address(0));
    }

    function _write(Deployed memory d) internal {
        string memory k = "gov";
        vm.serializeAddress(k, "AssetFactory", d.factory);
        if (d.legacy != address(0)) vm.serializeAddress(k, "AssetFactoryLegacy", d.legacy);
        vm.serializeAddress(k, "AdminMultisig", d.multisig);
        vm.serializeAddress(k, "AdminTimelock", d.adminTimelock);
        vm.serializeAddress(k, "GovernorDeployer", d.governorDeployer);
        vm.serializeAddress(k, "TimelockDeployer", d.timelockDeployer);
        string memory json;
        if (d.offeringGovFactory != address(0)) {
            vm.serializeAddress(k, "AssetGovernanceFactory", d.govFactory);
            json = vm.serializeAddress(k, "OfferingAssetGovernanceFactory", d.offeringGovFactory);
        } else {
            json = vm.serializeAddress(k, "AssetGovernanceFactory", d.govFactory);
        }
        vm.writeJson(json, vm.envString("GOVERNANCE_OUT"));
        console2.log("AssetFactory", d.factory, d.legacy != address(0) ? "(new, old kept as legacy)" : "");
        console2.log("AdminMultisig", d.multisig);
        console2.log("AdminTimelock", d.adminTimelock);
        console2.log("AssetGovernanceFactory", d.govFactory);
        if (d.offeringGovFactory != address(0)) {
            console2.log("OfferingAssetGovernanceFactory", d.offeringGovFactory);
        }
    }
}

/// @notice Incremental: bind a second AssetGovernanceFactory to OfferingAssetFactory when the lab
/// already has governance (AdminMultisig + deployers) but no OfferingAssetGovernanceFactory yet.
contract DeployOfferingGovernance is Script {
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY", uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );
        address offeringFactory = vm.envAddress("OFFERING_ASSET_FACTORY");
        address governorDeployer = vm.envAddress("GOVERNOR_DEPLOYER");
        address timelockDeployer = vm.envAddress("TIMELOCK_DEPLOYER");
        address multisig = vm.envAddress("ADMIN_MULTISIG");
        AssetGovernanceFactory.Config memory cfg = AssetGovernanceFactory.Config({
            votingDelay: uint48(vm.envOr("GOV_VOTING_DELAY", uint256(1))),
            votingPeriod: uint32(vm.envOr("GOV_VOTING_PERIOD", uint256(20))),
            proposalThreshold: vm.envOr("GOV_PROPOSAL_THRESHOLD", uint256(1e18)),
            quorumPercent: vm.envOr("GOV_QUORUM_PERCENT", uint256(20)),
            timelockDelay: vm.envOr("GOV_TIMELOCK_DELAY", uint256(60))
        });

        vm.startBroadcast(deployerKey);
        address offeringGovFactory = address(
            new AssetGovernanceFactory(
                ADMIN,
                AssetFactory(offeringFactory),
                GovernorDeployer(governorDeployer),
                TimelockDeployer(timelockDeployer),
                cfg,
                multisig
            )
        );
        AssetFactory(offeringFactory).setAssetRoles(ADMIN, multisig);
        address market = vm.envOr("MARKETPLACE", address(0));
        if (market != address(0)) {
            AssetGovernanceFactory(offeringGovFactory).setMarketplace(market);
        }
        vm.stopBroadcast();

        string memory k = "offeringGov";
        string memory json = vm.serializeAddress(k, "OfferingAssetGovernanceFactory", offeringGovFactory);
        vm.writeJson(json, vm.envString("GOVERNANCE_OUT"));
        console2.log("OfferingAssetGovernanceFactory", offeringGovFactory);
    }
}
