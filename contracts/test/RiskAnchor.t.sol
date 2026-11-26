// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {RiskAnchor} from "../src/RiskAnchor.sol";

contract RiskAnchorTest is Test {
    IdentityRegistry registry;
    RiskAnchor anchor;

    address admin = address(0xA11);
    address compliance = address(0xC0);
    address stranger = address(0xD00);
    address investor = address(0xA0);
    address asset = address(0xA55E7);

    bytes32 constant HASH = keccak256("aml-report-v1");

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        anchor = new RiskAnchor(address(registry));
    }

    function test_constructorSetsRegistry() public view {
        assertEq(address(anchor.identityRegistry()), address(registry));
    }

    function test_revertZeroRegistry() public {
        vm.expectRevert(bytes("registry=0"));
        new RiskAnchor(address(0));
    }

    function test_complianceCanAnchorAndEmits() public {
        vm.prank(compliance);
        vm.expectEmit(true, true, true, true, address(anchor));
        emit RiskAnchor.DecisionAnchored(HASH, compliance, investor, asset, 2, 17);
        anchor.anchor(HASH, investor, asset, 2, 17);
    }

    function test_strangerCannotAnchor() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.NotCompliance.selector, stranger));
        anchor.anchor(HASH, investor, asset, 0, 1);
    }

    function test_adminIsNotCompliance() public {
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.NotCompliance.selector, admin));
        anchor.anchor(HASH, investor, asset, 1, 1);
    }

    function test_revertZeroHash() public {
        vm.prank(compliance);
        vm.expectRevert(RiskAnchor.ZeroHash.selector);
        anchor.anchor(bytes32(0), investor, asset, 0, 1);
    }

    function test_revertInvalidDecision() public {
        vm.prank(compliance);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.InvalidDecision.selector, 3));
        anchor.anchor(HASH, investor, asset, 3, 1);
    }

    function test_allValidDecisions() public {
        vm.startPrank(compliance);
        anchor.anchor(keccak256("d0"), investor, asset, 0, 1);
        anchor.anchor(keccak256("d1"), investor, asset, 1, 2);
        anchor.anchor(keccak256("d2"), investor, asset, 2, 3);
        vm.stopPrank();
    }
}
