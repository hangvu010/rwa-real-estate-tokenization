// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IGovernor} from "@openzeppelin/contracts/governance/IGovernor.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetGovernor} from "../src/AssetGovernor.sol";
import {AssetGovernanceFactory} from "../src/AssetGovernanceFactory.sol";
import {GovernorDeployer, TimelockDeployer} from "../src/GovernanceDeployers.sol";
import {AdminMultisig} from "../src/AdminMultisig.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";

/// @notice OfferingAssetFactory tokens revert NotAnAsset on the legacy governance factory and
/// succeed on a second AssetGovernanceFactory bound to the offering factory (P1-02).
/// Also proves propose + vote work on the offering governor after mint.
contract OfferingGovernanceFactoryTest is Test {
    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address minter = address(0xE5C);
    address holder = address(0xA1);

    IdentityRegistry registry;
    AssetFactory legacyFactory;
    AssetFactory offeringFactory;
    AssetGovernanceFactory legacyGov;
    AssetGovernanceFactory offeringGov;
    AssetToken offeringToken;

    uint48 constant VOTING_DELAY = 1;
    uint32 constant VOTING_PERIOD = 20;

    function setUp() public {
        vm.roll(1_000);
        registry = new IdentityRegistry(admin, compliance);
        legacyFactory = new AssetFactory(admin, issuer, address(registry));
        offeringFactory = new AssetFactory(admin, issuer, address(registry));

        address[] memory owners = new address[](3);
        owners[0] = address(0xB1);
        owners[1] = address(0xB2);
        owners[2] = address(0xB3);
        AdminMultisig multisig = new AdminMultisig(owners, 2);
        GovernorDeployer govDeployer = new GovernorDeployer();
        TimelockDeployer tlDeployer = new TimelockDeployer();
        AssetGovernanceFactory.Config memory cfg =
            AssetGovernanceFactory.Config(VOTING_DELAY, VOTING_PERIOD, 1e18, 20, 60);

        legacyGov = new AssetGovernanceFactory(admin, legacyFactory, govDeployer, tlDeployer, cfg, address(multisig));
        offeringGov =
            new AssetGovernanceFactory(admin, offeringFactory, govDeployer, tlDeployer, cfg, address(multisig));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(holder);
        registry.addToWhitelist(minter);
        vm.stopPrank();

        // createOfferingAsset requires an offering minter (OfferingEscrow in lab).
        vm.prank(admin);
        offeringFactory.setOfferingMinter(minter);
        vm.prank(issuer);
        offeringToken = AssetToken(
            offeringFactory.createOfferingAsset("Lam Son", "LSR02", "ipfs://lsr02", bytes32(uint256(1)), 1000e18)
        );
    }

    function test_offering_token_reverts_on_legacy_governance_factory() public {
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernanceFactory.NotAnAsset.selector, address(offeringToken)));
        legacyGov.createGovernance(address(offeringToken));
    }

    function test_offering_token_enables_on_offering_governance_factory() public {
        vm.prank(issuer);
        (address governor, address timelock, address record) = offeringGov.createGovernance(address(offeringToken));
        assertTrue(governor != address(0));
        assertTrue(timelock != address(0));
        assertTrue(record != address(0));
        (address g2,,) = offeringGov.governanceOf(address(offeringToken));
        assertEq(g2, governor);
    }

    function test_legacy_factory_token_unaffected() public {
        vm.prank(issuer);
        AssetToken legacy = AssetToken(legacyFactory.createAsset("Sunrise", "SUN", "ipfs://sun"));
        vm.prank(issuer);
        (address governor,,) = legacyGov.createGovernance(address(legacy));
        assertTrue(governor != address(0));
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernanceFactory.NotAnAsset.selector, address(legacy)));
        offeringGov.createGovernance(address(legacy));
    }

    function test_offering_holder_can_propose_and_vote() public {
        vm.prank(minter);
        offeringToken.mint(holder, 600e18);
        vm.roll(block.number + 1);

        vm.prank(issuer);
        (address g, address tl, address r) = offeringGov.createGovernance(address(offeringToken));
        AssetGovernor governor = AssetGovernor(payable(g));
        PropertyRecord record = PropertyRecord(r);
        assertTrue(tl != address(0));

        address[] memory targets = new address[](1);
        uint256[] memory values = new uint256[](1);
        bytes[] memory calldatas = new bytes[](1);
        targets[0] = address(record);
        calldatas[0] = abi.encodeCall(record.setStatus, (PropertyRecord.Status.UnderRenovation, "bao tri"));
        string memory desc = "Bao tri thang may LSR02";

        vm.prank(holder);
        uint256 id = governor.propose(targets, values, calldatas, desc);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Pending));

        vm.roll(block.number + VOTING_DELAY + 1);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Active));

        vm.prank(holder);
        governor.castVote(id, 1); // For
        (, uint256 forVotes,) = governor.proposalVotes(id);
        assertEq(forVotes, 600e18);

        vm.roll(block.number + VOTING_PERIOD + 1);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Succeeded));
    }
}
