// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetGovernanceFactory} from "../src/AssetGovernanceFactory.sol";
import {GovernorDeployer, TimelockDeployer} from "../src/GovernanceDeployers.sol";
import {AdminMultisig} from "../src/AdminMultisig.sol";

/// @notice OfferingAssetFactory tokens revert NotAnAsset on the legacy governance factory and
/// succeed on a second AssetGovernanceFactory bound to the offering factory (P1-02).
contract OfferingGovernanceFactoryTest is Test {
    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);

    AssetFactory legacyFactory;
    AssetFactory offeringFactory;
    AssetGovernanceFactory legacyGov;
    AssetGovernanceFactory offeringGov;
    AssetToken offeringToken;

    function setUp() public {
        IdentityRegistry registry = new IdentityRegistry(admin, compliance);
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
            AssetGovernanceFactory.Config(1, 20, 1e18, 20, 60);

        legacyGov = new AssetGovernanceFactory(admin, legacyFactory, govDeployer, tlDeployer, cfg, address(multisig));
        offeringGov =
            new AssetGovernanceFactory(admin, offeringFactory, govDeployer, tlDeployer, cfg, address(multisig));

        // createOfferingAsset requires an offering minter (OfferingEscrow in lab); any non-zero works here.
        vm.prank(admin);
        offeringFactory.setOfferingMinter(address(0xE5C));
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
}
