// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {AssetGovernor} from "../src/AssetGovernor.sol";
import {AssetGovernanceFactory} from "../src/AssetGovernanceFactory.sol";
import {GovernorDeployer, TimelockDeployer} from "../src/GovernanceDeployers.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";
import {AdminMultisig} from "../src/AdminMultisig.sol";

/// @dev Shared lab: one asset, A 600 / B 300 tokens, issuer keeps 1000 unsold, C verified with 0.
abstract contract GovernanceBase is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    AssetGovernanceFactory govFactory;
    AssetGovernor governor;
    TimelockController timelock;
    PropertyRecord record;
    AdminMultisig multisig;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address contractor = address(0xC0DE);
    address stranger = address(0xD00);

    uint256 pkA = 0xA;
    uint256 pkB = 0xB;
    uint256 pkC = 0xC;
    address A;
    address B;
    address C;

    uint256 pkOwner1 = 0x1001;
    uint256 pkOwner2 = 0x1002;
    uint256 pkOwner3 = 0x1003;
    address owner1;
    address owner2;
    address owner3;

    uint48 constant VOTING_DELAY = 1;
    uint32 constant VOTING_PERIOD = 20;
    uint256 constant THRESHOLD = 1e18;
    uint256 constant QUORUM_PCT = 20;
    uint256 constant TL_DELAY = 60;

    function setUp() public virtual {
        vm.roll(1_000);
        vm.warp(1_800_000_000);
        A = vm.addr(pkA);
        B = vm.addr(pkB);
        C = vm.addr(pkC);
        owner1 = vm.addr(pkOwner1);
        owner2 = vm.addr(pkOwner2);
        owner3 = vm.addr(pkOwner3);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();

        address[] memory owners = new address[](3);
        owners[0] = owner1;
        owners[1] = owner2;
        owners[2] = owner3;
        multisig = new AdminMultisig(owners, 2);

        govFactory = new AssetGovernanceFactory(
            admin,
            factory,
            new GovernorDeployer(),
            new TimelockDeployer(),
            AssetGovernanceFactory.Config(VOTING_DELAY, VOTING_PERIOD, THRESHOLD, QUORUM_PCT, TL_DELAY),
            address(multisig)
        );

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can ho Sunrise Q7", "SUN", "ipfs://sun"));

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(A);
        registry.addToWhitelist(B);
        registry.addToWhitelist(C);
        registry.addToWhitelist(contractor);
        vm.stopPrank();

        vm.startPrank(issuer);
        token.mint(A, 600e18);
        token.mint(B, 300e18);
        token.mint(issuer, 1000e18);
        (address g, address t, address r) = govFactory.createGovernance(address(token));
        vm.stopPrank();
        governor = AssetGovernor(payable(g));
        timelock = TimelockController(payable(t));
        record = PropertyRecord(r);

        // Treasury: rental income kept in the asset's timelock.
        usdc.faucet(2_000e6);
        usdc.transfer(address(timelock), 2_000e6);
        vm.roll(block.number + 1);
    }

    // ------------------------------------------------------------ helpers

    function _repairProposal()
        internal
        view
        returns (address[] memory targets, uint256[] memory values, bytes[] memory calldatas, string memory desc)
    {
        targets = new address[](2);
        values = new uint256[](2);
        calldatas = new bytes[](2);
        targets[0] = address(usdc);
        calldatas[0] = abi.encodeCall(usdc.transfer, (contractor, 1_500e6));
        targets[1] = address(record);
        calldatas[1] = abi.encodeCall(record.setStatus, (PropertyRecord.Status.UnderRenovation, "Thay thang may"));
        desc = "Sua chua lon: thay thang may, chi 1500 mUSDC tu quy";
    }

    function _propose(address proposer) internal returns (uint256 id) {
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        vm.prank(proposer);
        id = governor.propose(t, v, c, d);
    }

    function _openVoting() internal {
        vm.roll(block.number + VOTING_DELAY + 1);
    }

    function _closeVoting() internal {
        vm.roll(block.number + VOTING_PERIOD + 1);
    }

    function _queue() internal {
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        governor.queue(t, v, c, keccak256(bytes(d)));
    }

    function _execute() internal {
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        governor.execute(t, v, c, keccak256(bytes(d)));
    }

    function _sign(uint256 pk, bytes32 digest) internal pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, v);
    }

    function _msSubmitAndApprove(address to, bytes memory data) internal returns (uint256 id) {
        vm.prank(owner1);
        id = multisig.submit(to, 0, data, "test");
        vm.prank(owner2);
        multisig.confirm(id);
    }
}
