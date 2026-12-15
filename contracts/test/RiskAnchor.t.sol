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

    // ------------------------------------------------------------ audit-log head (P0)

    bytes32 constant HEAD1 = keccak256("audit-head-1");
    bytes32 constant HEAD2 = keccak256("audit-head-2");

    function test_complianceAnchorsAuditHead() public {
        vm.warp(1_800_000_000);
        vm.prank(compliance);
        vm.expectEmit(true, true, true, true, address(anchor));
        emit RiskAnchor.AuditHeadAnchored(HEAD1, 12, compliance, 0);
        anchor.anchorAudit(HEAD1, 12);
        (bytes32 head, uint64 entries, uint64 at) = anchor.latestAudit();
        assertEq(head, HEAD1);
        assertEq(entries, 12);
        assertEq(at, 1_800_000_000);
        assertEq(anchor.auditAnchorCount(), 1);
        vm.prank(compliance);
        anchor.anchorAudit(HEAD2, 30);
        (head, entries,) = anchor.latestAudit();
        assertEq(head, HEAD2);
        assertEq(entries, 30);
        assertEq(anchor.auditAnchorCount(), 2);
    }

    function test_auditAnchorOnlyCompliance() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.NotCompliance.selector, stranger));
        anchor.anchorAudit(HEAD1, 1);
    }

    function test_auditAnchorRejectsZeroHeadAndEmptyLog() public {
        vm.startPrank(compliance);
        vm.expectRevert(RiskAnchor.ZeroHash.selector);
        anchor.anchorAudit(bytes32(0), 1);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.StaleAudit.selector, 0, 0));
        anchor.anchorAudit(HEAD1, 0);
        vm.stopPrank();
    }

    function test_auditLogOnlyGrows() public {
        vm.startPrank(compliance);
        anchor.anchorAudit(HEAD1, 12);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.StaleAudit.selector, 12, 12));
        anchor.anchorAudit(HEAD2, 12);
        vm.expectRevert(abi.encodeWithSelector(RiskAnchor.StaleAudit.selector, 5, 12));
        anchor.anchorAudit(HEAD2, 5);
        vm.stopPrank();
    }

    function testFuzz_auditEntriesStrictlyIncrease(uint64 a, uint64 b) public {
        a = uint64(bound(a, 1, type(uint64).max - 1));
        vm.startPrank(compliance);
        anchor.anchorAudit(HEAD1, a);
        if (b <= a) {
            vm.expectRevert(abi.encodeWithSelector(RiskAnchor.StaleAudit.selector, b, a));
        }
        anchor.anchorAudit(HEAD2, b);
        vm.stopPrank();
    }
}
