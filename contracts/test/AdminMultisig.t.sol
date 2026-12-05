// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {AdminMultisig} from "../src/AdminMultisig.sol";
import {AssetToken} from "../src/AssetToken.sol";

contract Target {
    uint256 public value;

    function set(uint256 v) external {
        value = v;
    }

    function boom() external pure {
        revert("boom");
    }
}

contract AdminMultisigTest is GovernanceBase {
    Target target;

    function setUp() public override {
        super.setUp();
        target = new Target();
    }

    function _submit(address who) internal returns (uint256 id) {
        vm.prank(who);
        id = multisig.submit(address(target), 0, abi.encodeCall(Target.set, (42)), "set 42");
    }

    function test_twoOfThree_submitConfirmExecute() public {
        uint256 id = _submit(owner1);
        assertEq(multisig.confirmations(id), 1); // proposer auto-confirms
        vm.prank(owner2);
        multisig.confirm(id);
        vm.prank(owner3);
        multisig.execute(id);
        assertEq(target.value(), 42);
        (AdminMultisig.Transaction memory t, uint256 n) = multisig.getTransaction(id);
        assertTrue(t.executed);
        assertEq(n, 2);
        assertEq(t.proposer, owner1);
    }

    function test_attack_belowThreshold() public {
        uint256 id = _submit(owner1);
        vm.prank(owner1);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.BelowThreshold.selector, id, 1, 2));
        multisig.execute(id);
    }

    function test_attack_nonOwner() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.NotOwner.selector, stranger));
        multisig.submit(address(target), 0, "", "x");
        uint256 id = _submit(owner1);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.NotOwner.selector, stranger));
        multisig.confirm(id);
        vm.prank(owner2);
        multisig.confirm(id);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.NotOwner.selector, stranger));
        multisig.execute(id);
    }

    function test_attack_doubleConfirmDoesNotCountTwice() public {
        uint256 id = _submit(owner1);
        vm.prank(owner1);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.AlreadyConfirmed.selector, id, owner1));
        multisig.confirm(id);
    }

    function test_revokeDropsBelowThreshold() public {
        uint256 id = _submit(owner1);
        vm.prank(owner2);
        multisig.confirm(id);
        vm.prank(owner2);
        multisig.revoke(id);
        vm.prank(owner1);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.BelowThreshold.selector, id, 1, 2));
        multisig.execute(id);
        vm.prank(owner3);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.NotConfirmed.selector, id, owner3));
        multisig.revoke(id);
    }

    function test_attack_executeTwice() public {
        uint256 id = _submit(owner1);
        vm.prank(owner2);
        multisig.confirm(id);
        vm.prank(owner1);
        multisig.execute(id);
        vm.prank(owner1);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.AlreadyExecuted.selector, id));
        multisig.execute(id);
        vm.prank(owner3);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.AlreadyExecuted.selector, id));
        multisig.confirm(id);
    }

    function test_failedCallRevertsAndCanBeRetried() public {
        vm.prank(owner1);
        uint256 id = multisig.submit(address(target), 0, abi.encodeCall(Target.boom, ()), "boom");
        vm.prank(owner2);
        multisig.confirm(id);
        vm.prank(owner1);
        vm.expectRevert();
        multisig.execute(id);
        (AdminMultisig.Transaction memory t,) = multisig.getTransaction(id);
        assertFalse(t.executed);
    }

    // ------------------------------------------------------------ EIP-712 confirmations

    function test_confirmBySig_relayedByAnyone() public {
        uint256 id = _submit(owner1);
        bytes memory sig = _sign(pkOwner2, multisig.confirmDigest(id));
        vm.prank(stranger);
        multisig.confirmBySig(id, owner2, sig);
        assertTrue(multisig.isConfirmed(id, owner2));
        vm.prank(owner1);
        multisig.execute(id);
        assertEq(target.value(), 42);
    }

    function test_attack_replaySameSignature() public {
        uint256 id = _submit(owner1);
        bytes memory sig = _sign(pkOwner2, multisig.confirmDigest(id));
        multisig.confirmBySig(id, owner2, sig);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.AlreadyConfirmed.selector, id, owner2));
        multisig.confirmBySig(id, owner2, sig);
    }

    function test_attack_replaySignatureOnAnotherTransaction() public {
        uint256 id0 = _submit(owner1);
        uint256 id1 = _submit(owner1); // same to/value/data, different txId
        bytes memory sig = _sign(pkOwner2, multisig.confirmDigest(id0));
        vm.expectRevert(AdminMultisig.InvalidSignature.selector);
        multisig.confirmBySig(id1, owner2, sig);
    }

    function test_attack_replaySignatureOnAnotherMultisig() public {
        address[] memory owners = new address[](3);
        owners[0] = owner1;
        owners[1] = owner2;
        owners[2] = owner3;
        AdminMultisig other = new AdminMultisig(owners, 2);
        uint256 id = _submit(owner1);
        vm.prank(owner1);
        other.submit(address(target), 0, abi.encodeCall(Target.set, (42)), "set 42");
        bytes memory sig = _sign(pkOwner2, multisig.confirmDigest(id));
        vm.expectRevert(AdminMultisig.InvalidSignature.selector);
        other.confirmBySig(id, owner2, sig);
    }

    function test_attack_signatureFromNonOwnerOrWrongClaim() public {
        uint256 id = _submit(owner1);
        bytes memory sigC = _sign(pkC, multisig.confirmDigest(id));
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.NotOwner.selector, C));
        multisig.confirmBySig(id, C, sigC);
        vm.expectRevert(AdminMultisig.InvalidSignature.selector);
        multisig.confirmBySig(id, owner3, sigC); // C's signature claimed as owner3
    }

    // ------------------------------------------------------------ self-administration

    function test_ownersAndThresholdOnlyViaMultisig() public {
        vm.prank(owner1);
        vm.expectRevert(AdminMultisig.OnlySelf.selector);
        multisig.changeThreshold(1);

        address owner4 = address(0x4444);
        uint256 id = _msSubmitAndApprove(address(multisig), abi.encodeCall(AdminMultisig.addOwner, (owner4)));
        vm.prank(owner1);
        multisig.execute(id);
        assertTrue(multisig.isOwner(owner4));

        id = _msSubmitAndApprove(address(multisig), abi.encodeCall(AdminMultisig.changeThreshold, (3)));
        vm.prank(owner1);
        multisig.execute(id);
        assertEq(multisig.threshold(), 3);
    }

    function test_batchIsAtomicAndOnlySelf() public {
        AdminMultisig.Call[] memory calls = new AdminMultisig.Call[](2);
        calls[0] = AdminMultisig.Call(address(target), 0, abi.encodeCall(Target.set, (7)));
        calls[1] = AdminMultisig.Call(address(target), 0, abi.encodeCall(Target.boom, ()));
        vm.prank(owner1);
        vm.expectRevert(AdminMultisig.OnlySelf.selector);
        multisig.batch(calls);

        uint256 id = _msSubmitAndApprove(address(multisig), abi.encodeCall(AdminMultisig.batch, (calls)));
        vm.prank(owner1);
        vm.expectRevert(); // second call fails -> whole batch reverts
        multisig.execute(id);
        assertEq(target.value(), 0);

        calls[1] = AdminMultisig.Call(address(target), 0, abi.encodeCall(Target.set, (9)));
        id = _msSubmitAndApprove(address(multisig), abi.encodeCall(AdminMultisig.batch, (calls)));
        vm.prank(owner1);
        multisig.execute(id);
        assertEq(target.value(), 9);
    }

    function test_removedOwnerConfirmationNoLongerCounts() public {
        uint256 pending = _submit(owner3); // owner3 confirmed
        uint256 id = _msSubmitAndApprove(address(multisig), abi.encodeCall(AdminMultisig.removeOwner, (owner3)));
        vm.prank(owner1);
        multisig.execute(id);
        assertEq(multisig.confirmations(pending), 0);
        assertFalse(multisig.isOwner(owner3));
    }

    function test_constructorRejectsBadSetups() public {
        address[] memory dup = new address[](2);
        dup[0] = owner1;
        dup[1] = owner1;
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.InvalidOwner.selector, owner1));
        new AdminMultisig(dup, 1);
        address[] memory one = new address[](1);
        one[0] = owner1;
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.InvalidThreshold.selector, 2, 1));
        new AdminMultisig(one, 2);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.InvalidThreshold.selector, 0, 1));
        new AdminMultisig(one, 0);
    }

    function testFuzz_cannotExecuteWithFewerThanThreshold(uint8 mask) public {
        uint256 id = _submit(owner1);
        vm.prank(owner1);
        multisig.revoke(id);
        address[3] memory os = [owner1, owner2, owner3];
        uint256 n;
        for (uint256 i = 0; i < 3; i++) {
            if (mask & (1 << i) != 0) {
                vm.prank(os[i]);
                multisig.confirm(id);
                n++;
            }
        }
        vm.prank(owner1);
        if (n < 2) {
            vm.expectRevert(abi.encodeWithSelector(AdminMultisig.BelowThreshold.selector, id, n, 2));
            multisig.execute(id);
        } else {
            multisig.execute(id);
            assertEq(target.value(), 42);
        }
    }
}

/// @notice Admin handover: DEFAULT_ADMIN_ROLE -> AdminTimelock (proposer = multisig),
/// PAUSER_ROLE -> multisig (emergency path without delay). Mirrors script/HandoverAdmin.s.sol.
contract AdminHandoverTest is GovernanceBase {
    TimelockController adminTimelock;
    uint256 constant ADMIN_DELAY = 1 days;

    function setUp() public override {
        super.setUp();
        address[] memory proposers = new address[](1);
        proposers[0] = address(multisig);
        address[] memory executors = new address[](1);
        executors[0] = address(0);
        adminTimelock = new TimelockController(ADMIN_DELAY, proposers, executors, address(0));

        bytes32 adminRole = token.DEFAULT_ADMIN_ROLE();
        bytes32 pauser = token.PAUSER_ROLE();
        vm.startPrank(admin);
        registry.grantRole(adminRole, address(adminTimelock));
        factory.grantRole(adminRole, address(adminTimelock));
        govFactory.grantRole(adminRole, address(adminTimelock));
        token.grantRole(adminRole, address(adminTimelock));
        token.grantRole(pauser, address(multisig));
        factory.setAssetRoles(address(adminTimelock), address(multisig));
        registry.renounceRole(adminRole, admin);
        factory.renounceRole(adminRole, admin);
        govFactory.renounceRole(adminRole, admin);
        token.renounceRole(adminRole, admin);
        vm.stopPrank();
    }

    function _schedule(address target, bytes memory data) internal returns (bytes32 opId) {
        bytes memory call =
            abi.encodeCall(adminTimelock.schedule, (target, 0, data, bytes32(0), bytes32(0), ADMIN_DELAY));
        uint256 id = _msSubmitAndApprove(address(adminTimelock), call);
        vm.prank(owner1);
        multisig.execute(id);
        opId = adminTimelock.hashOperation(target, 0, data, bytes32(0), bytes32(0));
    }

    function test_oldAdminEoaHasNoPowerLeft() public {
        bytes32 role = token.ISSUER_ROLE();
        vm.startPrank(admin);
        vm.expectRevert();
        token.grantRole(role, A);
        vm.expectRevert();
        token.pause();
        vm.expectRevert();
        factory.setAssetRoles(admin, address(0));
        vm.stopPrank();
    }

    function test_emergencyPause_isImmediateWithTwoOfThree() public {
        uint256 id = _msSubmitAndApprove(address(token), abi.encodeCall(AssetToken.pause, ()));
        vm.prank(owner2);
        multisig.execute(id);
        assertTrue(token.paused());
        vm.prank(A);
        vm.expectRevert(abi.encodeWithSignature("EnforcedPause()"));
        token.transfer(B, 1);
    }

    function test_attack_singleOwnerCannotPause() public {
        vm.prank(owner1);
        uint256 id = multisig.submit(address(token), 0, abi.encodeCall(AssetToken.pause, ()), "pause");
        vm.prank(owner1);
        vm.expectRevert(abi.encodeWithSelector(AdminMultisig.BelowThreshold.selector, id, 1, 2));
        multisig.execute(id);
        assertFalse(token.paused());
    }

    function test_unpause_onlyThroughTimelockAfterDelay() public {
        uint256 id = _msSubmitAndApprove(address(token), abi.encodeCall(AssetToken.pause, ()));
        vm.prank(owner1);
        multisig.execute(id);

        // The multisig itself is only PAUSER: it cannot unpause directly.
        id = _msSubmitAndApprove(address(token), abi.encodeCall(AssetToken.unpause, ()));
        vm.prank(owner1);
        vm.expectRevert(); // CallFailed(AccessControlUnauthorizedAccount)
        multisig.execute(id);

        bytes memory data = abi.encodeCall(AssetToken.unpause, ());
        _schedule(address(token), data);
        vm.warp(block.timestamp + ADMIN_DELAY - 1);
        vm.expectRevert(); // not ready
        adminTimelock.execute(address(token), 0, data, bytes32(0), bytes32(0));
        vm.warp(block.timestamp + 1);
        adminTimelock.execute(address(token), 0, data, bytes32(0), bytes32(0));
        assertFalse(token.paused());
    }

    function test_roleChange_isTimelocked_andCancellable() public {
        bytes32 role = token.ISSUER_ROLE();
        bytes memory data = abi.encodeCall(token.grantRole, (role, C));
        bytes32 opId = _schedule(address(token), data);
        assertTrue(adminTimelock.isOperationPending(opId));
        // During the delay the council changes its mind (or spots a malicious op): cancel.
        uint256 id = _msSubmitAndApprove(address(adminTimelock), abi.encodeCall(adminTimelock.cancel, (opId)));
        vm.prank(owner1);
        multisig.execute(id);
        vm.warp(block.timestamp + ADMIN_DELAY + 1);
        vm.expectRevert();
        adminTimelock.execute(address(token), 0, data, bytes32(0), bytes32(0));
        assertFalse(token.hasRole(role, C));

        _schedule(address(token), data);
        vm.warp(block.timestamp + ADMIN_DELAY);
        adminTimelock.execute(address(token), 0, data, bytes32(0), bytes32(0));
        assertTrue(token.hasRole(role, C));
    }

    function test_attack_onlyMultisigCanSchedule() public {
        bytes memory data = abi.encodeCall(AssetToken.unpause, ());
        vm.prank(owner1); // a single owner, not the multisig
        vm.expectRevert();
        adminTimelock.schedule(address(token), 0, data, bytes32(0), bytes32(0), ADMIN_DELAY);
    }

    function test_attack_scheduleShorterThanMinDelay() public {
        bytes memory data = abi.encodeCall(AssetToken.unpause, ());
        bytes memory call = abi.encodeCall(adminTimelock.schedule, (address(token), 0, data, bytes32(0), bytes32(0), 1));
        uint256 id = _msSubmitAndApprove(address(adminTimelock), call);
        vm.prank(owner1);
        vm.expectRevert(); // TimelockInsufficientDelay
        multisig.execute(id);
    }

    function test_newAssetsAfterHandover_getTimelockAdminAndMultisigPauser() public {
        vm.prank(issuer);
        AssetToken t2 = AssetToken(factory.createAsset("Nha pho Q1", "Q1", "ipfs://q1"));
        assertTrue(t2.hasRole(t2.DEFAULT_ADMIN_ROLE(), address(adminTimelock)));
        assertTrue(t2.hasRole(t2.PAUSER_ROLE(), address(multisig)));
        assertFalse(t2.hasRole(t2.DEFAULT_ADMIN_ROLE(), admin));
        // Found live: without GUARDIAN on assets created after handover, emergencyRevoke on them
        // reverted and took the whole multisig batch down with it.
        assertTrue(t2.hasRole(t2.GUARDIAN_ROLE(), address(multisig)));
        bytes32 issuerRole = t2.ISSUER_ROLE();
        vm.prank(address(multisig));
        t2.emergencyRevoke(issuerRole, issuer);
        assertFalse(t2.hasRole(issuerRole, issuer));
    }

    function test_operationalRolesStillWork() public {
        // Daily work is unchanged: issuer mints, compliance freezes, holders trade.
        vm.prank(issuer);
        token.mint(C, 1e18);
        vm.prank(compliance);
        token.setFrozen(C, true);
        assertTrue(token.isFrozen(C));
        vm.prank(A);
        token.transfer(B, 1e18);
    }

    function test_timelockCannotTakeOperationalRole() public {
        // Separation of duties survives handover: admin timelock can never also be issuer.
        bytes memory data = abi.encodeCall(token.grantRole, (token.ISSUER_ROLE(), address(adminTimelock)));
        _schedule(address(token), data);
        vm.warp(block.timestamp + ADMIN_DELAY);
        vm.expectRevert();
        adminTimelock.execute(address(token), 0, data, bytes32(0), bytes32(0));
    }
}

/// @notice "Revoke fast, grant slow": the multisig (GUARDIAN_ROLE) pulls a leaked operational key at once.
contract EmergencyRevokeTest is GovernanceBase {
    function setUp() public override {
        super.setUp();
        bytes32 guardian = token.GUARDIAN_ROLE();
        vm.startPrank(admin);
        registry.grantRole(guardian, address(multisig));
        token.grantRole(guardian, address(multisig));
        vm.stopPrank();
    }

    function test_leakedComplianceKey_revokedImmediately() public {
        bytes32 role = registry.COMPLIANCE_ROLE();
        // Pause stops trading, but compliance could still forcedTransfer: pull the key too.
        uint256 id =
            _msSubmitAndApprove(address(registry), abi.encodeCall(registry.emergencyRevoke, (role, compliance)));
        vm.prank(owner1);
        multisig.execute(id);
        assertFalse(registry.hasRole(role, compliance));
        vm.prank(compliance);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotCompliance.selector, compliance));
        token.forcedTransfer(A, compliance, 1e18);
    }

    function test_emergencyRevokeIssuerRestoresItsVotes() public {
        bytes32 role = token.ISSUER_ROLE();
        uint256 id = _msSubmitAndApprove(address(token), abi.encodeCall(token.emergencyRevoke, (role, issuer)));
        vm.prank(owner1);
        multisig.execute(id);
        assertEq(token.getVotes(issuer), 1000e18);
        assertEq(token.votableSupply(), 1900e18);
    }

    function test_attack_guardianCannotRevokeAdminOrGuardian() public {
        bytes32 adminRole = token.DEFAULT_ADMIN_ROLE();
        bytes32 guardian = token.GUARDIAN_ROLE();
        vm.startPrank(address(multisig));
        vm.expectRevert(abi.encodeWithSignature("NotRevocableByGuardian(bytes32)", adminRole));
        token.emergencyRevoke(adminRole, admin);
        vm.expectRevert(abi.encodeWithSignature("NotRevocableByGuardian(bytes32)", guardian));
        token.emergencyRevoke(guardian, address(multisig));
        vm.stopPrank();
    }

    function test_attack_nonGuardianCannotEmergencyRevoke() public {
        bytes32 role = token.ISSUER_ROLE();
        vm.prank(owner1); // one owner alone is not the multisig
        vm.expectRevert();
        token.emergencyRevoke(role, issuer);
        vm.prank(admin); // the admin itself must use the normal (timelocked) revokeRole
        vm.expectRevert();
        token.emergencyRevoke(role, issuer);
    }
}
