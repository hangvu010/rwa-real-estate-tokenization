// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {GovernanceBase} from "./GovernanceBase.sol";
import {AssetToken} from "../src/AssetToken.sol";

/// @notice Vote checkpoints inside AssetToken (IERC5805).
contract AssetVotesTest is GovernanceBase {
    function test_holdersAreSelfDelegatedWithoutTx() public view {
        assertEq(token.getVotes(A), 600e18);
        assertEq(token.getVotes(B), 300e18);
        assertEq(token.delegates(A), A);
    }

    function test_issuerInventoryHasNoVotesAndIsNotVotableSupply() public view {
        assertEq(token.getVotes(issuer), 0);
        assertEq(token.delegates(issuer), address(0));
        assertEq(token.totalSupply(), 1_900e18);
        assertEq(token.votableSupply(), 900e18);
    }

    function test_clockIsBlockNumber() public view {
        assertEq(token.clock(), block.number);
        assertEq(token.CLOCK_MODE(), "mode=blocknumber&from=default");
    }

    function test_delegationIsDisabled() public {
        vm.prank(A);
        vm.expectRevert(AssetToken.SelfDelegationOnly.selector);
        token.delegate(B);
        vm.expectRevert(AssetToken.SelfDelegationOnly.selector);
        token.delegateBySig(B, 0, 0, 0, bytes32(0), bytes32(0));
    }

    function test_pastVotesSurviveLaterTransfers() public {
        uint256 before = block.number;
        vm.roll(before + 1);
        vm.prank(A);
        token.transfer(C, 100e18);
        vm.roll(before + 2);
        assertEq(token.getPastVotes(A, before), 600e18);
        assertEq(token.getPastVotes(C, before), 0);
        assertEq(token.getPastVotes(A, before + 1), 500e18);
        assertEq(token.getPastVotes(C, before + 1), 100e18);
        assertEq(token.getPastTotalSupply(before + 1), 900e18);
    }

    function test_futureLookupReverts() public {
        vm.expectRevert(abi.encodeWithSelector(AssetToken.ERC5805FutureLookup.selector, block.number, block.number));
        token.getPastVotes(A, block.number);
        vm.expectRevert();
        token.getPastTotalSupply(block.number + 5);
    }

    function test_primarySaleFromIssuerAddsVotableSupply() public {
        vm.prank(issuer);
        token.transfer(C, 50e18);
        assertEq(token.getVotes(C), 50e18);
        assertEq(token.votableSupply(), 950e18);
    }

    function test_grantingIssuerRoleRemovesVotesAndRevokingRestores() public {
        bytes32 role = token.ISSUER_ROLE();
        vm.prank(admin);
        token.grantRole(role, A);
        assertEq(token.getVotes(A), 0);
        assertEq(token.votableSupply(), 300e18);
        vm.prank(admin);
        token.revokeRole(role, A);
        assertEq(token.getVotes(A), 600e18);
        assertEq(token.votableSupply(), 900e18);
    }

    function test_forcedTransferMovesVotes() public {
        vm.prank(compliance);
        token.forcedTransfer(A, C, 600e18);
        assertEq(token.getVotes(A), 0);
        assertEq(token.getVotes(C), 600e18);
        assertEq(token.votableSupply(), 900e18);
    }

    function test_selfTransferDoesNotDoubleVotes() public {
        vm.prank(A);
        token.transfer(A, 600e18);
        assertEq(token.getVotes(A), 600e18);
        assertEq(token.votableSupply(), 900e18);
    }

    function test_transferStillComplianceGated() public {
        vm.prank(compliance);
        registry.removeFromWhitelist(C);
        vm.prank(A);
        vm.expectRevert(abi.encodeWithSelector(AssetToken.NotVerified.selector, C));
        token.transfer(C, 1e18);
    }

    function testFuzz_votesTrackBalances(uint96 x, uint96 y) public {
        uint256 a = bound(uint256(x), 0, 600e18);
        uint256 b = bound(uint256(y), 0, 300e18);
        vm.prank(A);
        token.transfer(C, a);
        vm.prank(B);
        token.transfer(issuer, b);
        assertEq(token.getVotes(A), token.balanceOf(A));
        assertEq(token.getVotes(B), token.balanceOf(B));
        assertEq(token.getVotes(C), token.balanceOf(C));
        assertEq(token.votableSupply(), token.totalSupply() - token.balanceOf(issuer));
    }
}
