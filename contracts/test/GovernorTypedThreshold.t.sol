// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IGovernor} from "@openzeppelin/contracts/governance/IGovernor.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {AssetGovernor} from "../src/AssetGovernor.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";

/// @dev P2-07: proposeTyped stores a template; SELL_ASSET needs ≥ 66.7% for/(for+against).
contract GovernorTypedThresholdTest is GovernanceBase {
    function _typedProposal(string memory desc)
        internal
        view
        returns (address[] memory targets, uint256[] memory values, bytes[] memory calldatas)
    {
        targets = new address[](1);
        values = new uint256[](1);
        calldatas = new bytes[](1);
        targets[0] = address(record);
        calldatas[0] = abi.encodeCall(record.setStatus, (PropertyRecord.Status.ForSale, "ban tai san"));
        // desc unused here; caller passes it to proposeTyped
        desc;
    }

    function _proposeTyped(address proposer, uint8 template, string memory desc) internal returns (uint256 id) {
        (address[] memory t, uint256[] memory v, bytes[] memory c) = _typedProposal(desc);
        vm.prank(proposer);
        id = governor.proposeTyped(template, t, v, c, desc);
    }

    function test_proposeTyped_storesTemplate() public {
        uint256 id = _proposeTyped(A, governor.TEMPLATE_SELL_ASSET(), "Ban can ho");
        assertEq(governor.proposalTemplate(id), governor.TEMPLATE_SELL_ASSET());
    }

    function test_propose_unchanged_defaultsToOther() public {
        uint256 id = _propose(A);
        assertEq(governor.proposalTemplate(id), governor.TEMPLATE_OTHER());
    }

    function test_sellAsset_belowTwoThirds_defeated() public {
        // A 500 for, B 400 against → 500*3=1500 < 900*2=1800 → Defeated
        vm.prank(A);
        token.transfer(B, 100e18);
        vm.roll(block.number + 1);

        uint256 id = _proposeTyped(A, governor.TEMPLATE_SELL_ASSET(), "Ban can ho thieu phieu");
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        vm.prank(B);
        governor.castVote(id, 0);
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Defeated));
    }

    function test_sellAsset_exactlyTwoThirds_passes() public {
        // A 600 for, B 300 against → 1800 >= 1800 → Succeeded (≥ 2/3 by integer rule)
        uint256 id = _proposeTyped(A, governor.TEMPLATE_SELL_ASSET(), "Ban can ho dung 2/3");
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        vm.prank(B);
        governor.castVote(id, 0);
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Succeeded));
    }

    function test_sellAsset_sixtySixPointSix_defeated() public {
        // 666 for / 334 against: 1998 < 2000 → Defeated (66.6% không qua)
        vm.prank(A);
        token.transfer(C, 600e18);
        vm.prank(B);
        token.transfer(A, 300e18);
        vm.prank(issuer);
        token.transfer(A, 366e18);
        vm.prank(issuer);
        token.transfer(B, 334e18);
        vm.roll(block.number + 1);

        uint256 id = _proposeTyped(A, governor.TEMPLATE_SELL_ASSET(), "Ban 66.6");
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        vm.prank(B);
        governor.castVote(id, 0);
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Defeated));
    }

    function test_otherTemplate_keepsSimpleMajority() public {
        // A 500 for, B 400 against → 55.6% passes simple majority but would fail 2/3 sell rule
        vm.prank(A);
        token.transfer(B, 100e18);
        vm.roll(block.number + 1);

        uint256 id = _proposeTyped(A, governor.TEMPLATE_MAJOR_RENOVATION(), "Sua lon");
        _openVoting();
        vm.prank(A);
        governor.castVote(id, 1);
        vm.prank(B);
        governor.castVote(id, 0);
        _closeVoting();
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Succeeded));
    }

    function test_acceptBuyback_excludesIssuerVotes_evenIfHolderProposes() public {
        uint256 id = _proposeTyped(A, governor.TEMPLATE_ACCEPT_BUYBACK(), "Chap nhan buyback");
        assertTrue(governor.proposalIssuerVoteExcluded(id));
        _openVoting();
        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.IssuerVoteExcluded.selector, issuer));
        governor.castVote(id, 1);
        vm.prank(A);
        governor.castVote(id, 1);
        assertTrue(governor.hasVoted(id, A));
    }

    function test_proposeTyped_rejectsUnknownTemplate() public {
        (address[] memory t, uint256[] memory v, bytes[] memory c) = _typedProposal("x");
        vm.prank(A);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.UnknownProposalTemplate.selector, uint8(99)));
        governor.proposeTyped(99, t, v, c, "bad");
    }
}
