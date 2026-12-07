// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";

contract PropertyRecordTest is Test {
    PropertyRecord record;
    address asset = address(0xA55E7);
    address governance = address(0x71E);
    address stranger = address(0xD00);
    address manager = address(0x3A7);

    event StatusChanged(PropertyRecord.Status previous, PropertyRecord.Status current, string note);
    event ManagerChanged(address indexed previous, address indexed current, string name, string note);
    event DecisionRecorded(uint256 indexed id, bytes32 indexed documentHash, string note);

    function setUp() public {
        record = new PropertyRecord(asset, governance);
    }

    function test_constructorRejectsZeroAsset() public {
        vm.expectRevert(bytes("zero"));
        new PropertyRecord(address(0), governance);
    }

    function test_constructorRejectsZeroGovernance() public {
        vm.expectRevert(bytes("zero"));
        new PropertyRecord(asset, address(0));
    }

    function test_initialState() public view {
        assertEq(record.asset(), asset);
        assertEq(record.governance(), governance);
        assertEq(uint8(record.status()), uint8(PropertyRecord.Status.Active));
        assertEq(record.manager(), address(0));
        assertEq(record.decisionCount(), 0);
    }

    function test_governanceSetsStatus() public {
        vm.expectEmit(address(record));
        emit StatusChanged(PropertyRecord.Status.Active, PropertyRecord.Status.ForSale, "bieu quyet #1");
        vm.prank(governance);
        record.setStatus(PropertyRecord.Status.ForSale, "bieu quyet #1");
        assertEq(uint8(record.status()), uint8(PropertyRecord.Status.ForSale));
    }

    function test_strangerCannotSetStatus() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(PropertyRecord.NotGovernance.selector, stranger));
        record.setStatus(PropertyRecord.Status.Sold, "x");
    }

    function test_governanceSetsManager() public {
        vm.expectEmit(address(record));
        emit ManagerChanged(address(0), manager, "Cong ty QL", "hop dong 2027");
        vm.prank(governance);
        record.setManager(manager, "Cong ty QL", "hop dong 2027");
        assertEq(record.manager(), manager);
        assertEq(record.managerName(), "Cong ty QL");
    }

    function test_managerZeroReverts() public {
        vm.prank(governance);
        vm.expectRevert(PropertyRecord.ManagerZero.selector);
        record.setManager(address(0), "x", "y");
    }

    function test_strangerCannotSetManager() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(PropertyRecord.NotGovernance.selector, stranger));
        record.setManager(manager, "x", "y");
    }

    function test_recordDecisionCounts() public {
        bytes32 h = keccak256("bien-ban.pdf");
        vm.expectEmit(address(record));
        emit DecisionRecorded(1, h, "sua mai");
        vm.startPrank(governance);
        assertEq(record.recordDecision(h, "sua mai"), 1);
        assertEq(record.recordDecision(bytes32(0), "lan 2"), 2);
        vm.stopPrank();
        assertEq(record.decisionCount(), 2);
    }

    function test_strangerCannotRecordDecision() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(PropertyRecord.NotGovernance.selector, stranger));
        record.recordDecision(bytes32(0), "x");
    }
}
