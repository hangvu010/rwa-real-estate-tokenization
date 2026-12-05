// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IGovernor} from "@openzeppelin/contracts/governance/IGovernor.sol";
import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {AssetGovernor} from "../src/AssetGovernor.sol";
import {AssetGovernanceFactory} from "../src/AssetGovernanceFactory.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";

contract AssetGovernorTest is GovernanceBase {
    // ------------------------------------------------------------ happy path

    function test_fullFlow_treasuryPayoutAndStatusChange() public {
        uint256 id = _propose(A);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Pending));
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1); // For 600
        vm.prank(B);
        governor.castVote(id, 0); // Against 300
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Succeeded));

        _queue();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Queued));

        vm.warp(block.timestamp + TL_DELAY + 1);
        _execute();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Executed));
        assertEq(usdc.balanceOf(contractor), 1_500e6);
        assertEq(usdc.balanceOf(address(timelock)), 500e6);
        assertEq(uint8(record.status()), uint8(PropertyRecord.Status.UnderRenovation));
    }

    function test_quorumIsShareOfVotableSupplyNotIssuerInventory() public {
        uint256 id = _propose(A);
        _openVoting();
        // 20% of 900 votable = 180 (would be 380 if the issuer's 1000 counted).
        assertEq(governor.quorum(governor.proposalSnapshot(id)), 180e18);
    }

    function test_defeatedWithoutQuorum() public {
        vm.prank(A);
        token.transfer(C, 590e18); // A keeps 10
        vm.roll(block.number + 1);
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1); // 10 < quorum 180
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Defeated));
    }

    function test_majorityAgainstDefeats() public {
        uint256 id = _propose(B);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 0);
        vm.prank(B);
        governor.castVote(id, 1);
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Defeated));
    }

    function test_issuerCanProposeWithoutVotes() public {
        uint256 id = _propose(issuer);
        assertEq(governor.proposalProposer(id), issuer);
    }

    // ------------------------------------------------------------ attacks

    function test_attack_voteAfterTransfer_usesSnapshot() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        // A moves all tokens to C and C tries to vote with the same tokens.
        vm.prank(A);
        token.transfer(C, 600e18);
        uint256 snap = governor.proposalSnapshot(id);
        vm.prank(C);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.NoVotingPower.selector, C, snap));
        governor.castVote(id, 1);
        (, uint256 forVotes,) = governor.proposalVotes(id);
        assertEq(forVotes, 600e18);
    }

    function test_attack_buyAfterSnapshot_hasNoVotes() public {
        uint256 id = _propose(A);
        _openVoting(); // snapshot block is now in the past
        vm.prank(issuer);
        token.transfer(C, 1000e18); // last-minute buy from inventory
        uint256 snap = governor.proposalSnapshot(id);
        vm.prank(C);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.NoVotingPower.selector, C, snap));
        governor.castVote(id, 1);
    }

    function test_attack_flashLoanInsideOneBlock_netsToZero() public {
        uint256 id = _propose(A);
        // Borrow and repay inside the snapshot block: the checkpoint keeps only the end-of-block balance.
        vm.roll(governor.proposalSnapshot(id));
        vm.prank(A);
        token.transfer(C, 600e18);
        vm.prank(C);
        token.transfer(A, 600e18);
        vm.roll(block.number + 1);
        uint256 snap = governor.proposalSnapshot(id);
        assertEq(token.getPastVotes(C, snap), 0);
        vm.prank(C);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.NoVotingPower.selector, C, snap));
        governor.castVote(id, 1);
    }

    function test_attack_doubleVote() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.startPrank(A);
        governor.castVote(id, 1);
        vm.expectRevert(abi.encodeWithSelector(IGovernor.GovernorAlreadyCastVote.selector, A));
        governor.castVote(id, 0);
        vm.stopPrank();
    }

    function test_attack_unverifiedVoter() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(compliance);
        registry.removeFromWhitelist(B);
        vm.prank(B);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.VoterNotVerified.selector, B));
        governor.castVote(id, 1);
    }

    function test_attack_frozenVoter() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(compliance);
        token.setFrozen(B, true);
        vm.prank(B);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.VoterFrozen.selector, B));
        governor.castVote(id, 1);
    }

    function test_attack_unverifiedOrFrozenCannotPropose() public {
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        vm.prank(compliance);
        token.setFrozen(A, true);
        vm.prank(A);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.VoterFrozen.selector, A));
        governor.propose(t, v, c, d);

        vm.prank(compliance);
        registry.removeFromWhitelist(B);
        vm.prank(B);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.VoterNotVerified.selector, B));
        governor.propose(t, v, c, d);

        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.VoterNotVerified.selector, stranger));
        governor.propose(t, v, c, d);
    }

    function test_attack_belowThresholdCannotPropose() public {
        vm.prank(A);
        token.transfer(C, 0.5e18);
        vm.roll(block.number + 1);
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        vm.prank(C);
        vm.expectRevert(
            abi.encodeWithSelector(IGovernor.GovernorInsufficientProposerVotes.selector, C, 0.5e18, THRESHOLD)
        );
        governor.propose(t, v, c, d);
    }

    function test_attack_executeBeforeTimelockDelay() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        _closeVoting();
        _queue();
        vm.warp(block.timestamp + TL_DELAY - 1);
        vm.expectRevert(); // TimelockUnexpectedOperationState: not ready yet
        _execute();
        assertEq(usdc.balanceOf(contractor), 0);
    }

    function test_attack_executeWithoutQueue() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        _closeVoting();
        vm.expectRevert();
        _execute();
    }

    function test_attack_bypassGovernorDirectlyOnTimelock() public {
        (address[] memory t, uint256[] memory v, bytes[] memory c,) = _repairProposal();
        bytes32 role = timelock.PROPOSER_ROLE();
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSignature("AccessControlUnauthorizedAccount(address,bytes32)", issuer, role));
        timelock.scheduleBatch(t, v, c, bytes32(0), bytes32(0), TL_DELAY);
    }

    function test_attack_recordOnlyWritableByTimelock() public {
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(PropertyRecord.NotGovernance.selector, issuer));
        record.setStatus(PropertyRecord.Status.Sold, "x");
    }

    function test_attack_castVoteBySigReplay() public {
        uint256 id = _propose(A);
        _openVoting();
        bytes32 typehash = keccak256("Ballot(uint256 proposalId,uint8 support,address voter,uint256 nonce)");
        bytes32 structHash = keccak256(abi.encode(typehash, id, uint8(1), A, governor.nonces(A)));
        bytes32 domain = keccak256(
            abi.encode(
                keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
                keccak256(bytes(governor.name())),
                keccak256(bytes(governor.version())),
                block.chainid,
                address(governor)
            )
        );
        bytes memory sig = _sign(pkA, keccak256(abi.encodePacked("\x19\x01", domain, structHash)));
        vm.prank(stranger); // relayer pays gas
        governor.castVoteBySig(id, 1, A, sig);
        assertTrue(governor.hasVoted(id, A));
        vm.expectRevert(abi.encodeWithSelector(IGovernor.GovernorInvalidSignature.selector, A));
        governor.castVoteBySig(id, 1, A, sig);
    }

    function test_guardianMultisigCanCancelQueuedProposal() public {
        uint256 id = _propose(A);
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        _closeVoting();
        _queue();
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _repairProposal();
        bytes32 opId =
            timelock.hashOperationBatch(t, v, c, bytes32(0), bytes32(bytes20(address(governor))) ^ keccak256(bytes(d)));
        uint256 msTx = _msSubmitAndApprove(address(timelock), abi.encodeCall(timelock.cancel, (opId)));
        vm.prank(owner1);
        multisig.execute(msTx);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Canceled));
        vm.warp(block.timestamp + TL_DELAY + 1);
        vm.expectRevert();
        _execute();
    }

    // ------------------------------------------------------------ factory

    function test_factory_timelockHasNoAdminLeft() public view {
        assertFalse(timelock.hasRole(timelock.DEFAULT_ADMIN_ROLE(), address(govFactory)));
        assertTrue(timelock.hasRole(timelock.DEFAULT_ADMIN_ROLE(), address(timelock)));
        assertTrue(timelock.hasRole(timelock.PROPOSER_ROLE(), address(governor)));
        assertTrue(timelock.hasRole(timelock.CANCELLER_ROLE(), address(multisig)));
        assertFalse(timelock.hasRole(timelock.PROPOSER_ROLE(), address(multisig)));
        assertTrue(timelock.hasRole(timelock.EXECUTOR_ROLE(), address(0)));
        assertEq(timelock.getMinDelay(), TL_DELAY);
    }

    function test_factory_settings() public view {
        assertEq(governor.votingDelay(), VOTING_DELAY);
        assertEq(governor.votingPeriod(), VOTING_PERIOD);
        assertEq(governor.proposalThreshold(), THRESHOLD);
        assertEq(governor.name(), "SUN Governor");
        assertEq(address(governor.token()), address(token));
        assertEq(governor.timelock(), address(timelock));
    }

    function test_factory_onlyIssuerOrAdmin_once_onlyRealAssets() public {
        vm.prank(issuer);
        address other = factory.createAsset("Nha pho Q1", "Q1", "ipfs://q1");
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernanceFactory.NotAssetIssuer.selector, stranger, other));
        govFactory.createGovernance(other);

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernanceFactory.GovernanceExists.selector, address(token)));
        govFactory.createGovernance(address(token));

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernanceFactory.NotAnAsset.selector, address(usdc)));
        govFactory.createGovernance(address(usdc));

        vm.prank(admin);
        govFactory.createGovernance(other);
        assertEq(govFactory.governedCount(), 2);
    }

    function test_factory_configOnlyAdmin_andBounded() public {
        AssetGovernanceFactory.Config memory c = AssetGovernanceFactory.Config(1, 10, 0, 101, 60);
        vm.prank(admin);
        vm.expectRevert(AssetGovernanceFactory.InvalidConfig.selector);
        govFactory.setConfig(c);
        c.quorumPercent = 30;
        vm.prank(issuer);
        vm.expectRevert();
        govFactory.setConfig(c);
        vm.prank(admin);
        govFactory.setConfig(c);
        (,,, uint256 q,) = govFactory.config();
        assertEq(q, 30);
    }

    function test_governanceCanChangeItsOwnSettings() public {
        address[] memory t = new address[](1);
        uint256[] memory v = new uint256[](1);
        bytes[] memory c = new bytes[](1);
        t[0] = address(governor);
        c[0] = abi.encodeCall(governor.setVotingPeriod, (40));
        vm.prank(A);
        uint256 id = governor.propose(t, v, c, "Tang thoi gian bo phieu");
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        _closeVoting();
        governor.queue(t, v, c, keccak256("Tang thoi gian bo phieu"));
        vm.warp(block.timestamp + TL_DELAY + 1);
        governor.execute(t, v, c, keccak256("Tang thoi gian bo phieu"));
        assertEq(governor.votingPeriod(), 40);
        // Nobody else can change it directly.
        vm.prank(admin);
        vm.expectRevert();
        governor.setVotingPeriod(1);
    }
}
