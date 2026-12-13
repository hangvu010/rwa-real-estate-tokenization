// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IGovernor} from "@openzeppelin/contracts/governance/IGovernor.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {AssetGovernor} from "../src/AssetGovernor.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {Marketplace} from "../src/Marketplace.sol";

/// @dev P2-04: tokens escrowed in Marketplace still count as seller votes at the proposal snapshot.
contract GovernorEscrowVotesTest is GovernanceBase {
    Marketplace market;
    address treasury = address(0xFEE);
    uint256 constant PRICE = 50e6;

    function setUp() public override {
        super.setUp();
        market = new Marketplace(address(usdc), address(registry), admin, treasury, 0);
        vm.prank(compliance);
        registry.addToWhitelist(address(market));

        // Production path: factory wires marketplace onto every new governor.
        vm.prank(admin);
        govFactory.setMarketplace(address(market));
        // Existing governor (created in GovernanceBase before setMarketplace) still needs a one-shot wire.
        vm.prank(admin);
        governor.setMarketplace(address(market));

        vm.prank(A);
        token.approve(address(market), type(uint256).max);

        vm.startPrank(B);
        usdc.faucet(100_000e6);
        usdc.approve(address(market), type(uint256).max);
        vm.stopPrank();
    }

    function test_factoryWiresMarketplaceOnCreateGovernance() public {
        vm.prank(issuer);
        AssetToken newToken = AssetToken(factory.createAsset("Escrow Wire", "EW", "ipfs://ew"));
        vm.prank(issuer);
        newToken.mint(A, 100e18);
        vm.prank(issuer);
        (address g,,) = govFactory.createGovernance(address(newToken));
        assertEq(AssetGovernor(payable(g)).marketplace(), address(market));
    }

    function test_escrowedTokensStillCountForSellerVotes() public {
        // A lists 200 of 600 → wallet votes 400, escrow votes 200; total still 600 at snapshot.
        vm.prank(A);
        market.list(address(token), 200e18, PRICE);
        vm.roll(block.number + 1);

        assertEq(token.getVotes(A), 400e18);
        assertEq(market.escrowedVotesOf(address(token), A, block.number - 1), 200e18);

        uint256 id = _propose(A);
        _openVoting();

        uint256 snap = governor.proposalSnapshot(id);
        assertEq(governor.getVotes(A, snap), 600e18, "wallet + escrow");

        vm.prank(A);
        governor.castVote(id, 1);
        (, uint256 forVotes,) = governor.proposalVotes(id);
        assertEq(forVotes, 600e18);
        assertEq(uint8(governor.state(id)), uint8(IGovernor.ProposalState.Active));
    }

    function test_listAllTokensStillCanProposeAndVote() public {
        vm.prank(A);
        market.list(address(token), 600e18, PRICE);
        vm.roll(block.number + 1);

        assertEq(token.getVotes(A), 0);
        assertEq(token.balanceOf(A), 0);

        uint256 id = _propose(A);
        _openVoting();
        assertEq(governor.getVotes(A, governor.proposalSnapshot(id)), 600e18);

        vm.prank(A);
        governor.castVote(id, 1);
        (, uint256 forVotes,) = governor.proposalVotes(id);
        assertEq(forVotes, 600e18);
    }

    function test_partialBuyBeforeSnapshot_preservesSellerAndBuyerVotes() public {
        vm.prank(A);
        uint256 listingId = market.list(address(token), 200e18, PRICE);
        vm.prank(B);
        market.buy(listingId, 50e18); // A: 400 wallet + 150 escrow; B: 300 + 50
        vm.roll(block.number + 1);

        uint256 id = _propose(A);
        _openVoting();
        uint256 snap = governor.proposalSnapshot(id);
        assertEq(governor.getVotes(A, snap), 550e18);
        assertEq(governor.getVotes(B, snap), 350e18);
        assertEq(governor.getVotes(A, snap) + governor.getVotes(B, snap), 900e18);
    }

    function test_fullBuyAfterSnapshot_sellerKeepsEscrowVotesAtSnap() public {
        vm.prank(A);
        uint256 listingId = market.list(address(token), 200e18, PRICE);
        vm.roll(block.number + 1);

        uint256 id = _propose(A);
        _openVoting();
        uint256 snap = governor.proposalSnapshot(id);
        assertEq(governor.getVotes(A, snap), 600e18);

        // Fill after snapshot: buyer gets tokens now but not votes at the old snap.
        vm.prank(B);
        market.buy(listingId, 200e18);
        vm.roll(block.number + 1);

        assertEq(governor.getVotes(A, snap), 600e18, "seller still has snap votes");
        assertEq(governor.getVotes(B, snap), 300e18, "buyer only had pre-buy balance at snap");

        vm.prank(A);
        governor.castVote(id, 1);
        (, uint256 forVotes,) = governor.proposalVotes(id);
        assertEq(forVotes, 600e18);
    }

    function test_withoutMarketplaceConfigured_behaviourUnchanged() public {
        vm.prank(admin);
        governor.setMarketplace(address(0));

        vm.prank(A);
        market.list(address(token), 200e18, PRICE);
        vm.roll(block.number + 1);

        uint256 id = _propose(B); // B still has 300 in wallet
        _openVoting();
        uint256 snap = governor.proposalSnapshot(id);
        assertEq(governor.getVotes(A, snap), 400e18, "only wallet; escrow ignored");
    }

    function test_cancelRestoresWalletVotesAndClearsEscrow() public {
        vm.prank(A);
        uint256 listingId = market.list(address(token), 200e18, PRICE);
        vm.roll(block.number + 1);

        vm.prank(A);
        market.cancel(listingId);
        vm.roll(block.number + 1);

        assertEq(token.getVotes(A), 600e18);
        assertEq(market.escrowedVotesOf(address(token), A, block.number - 1), 0);

        uint256 id = _propose(A);
        _openVoting();
        assertEq(governor.getVotes(A, governor.proposalSnapshot(id)), 600e18);
    }

    function test_setMarketplaceOnlyAssetAdminOrFactory() public {
        vm.prank(A);
        vm.expectRevert(abi.encodeWithSelector(AssetGovernor.NotAssetAdmin.selector, A));
        governor.setMarketplace(address(market));
    }

    function test_quorumUnchangedWhenTokensEscrowed() public {
        vm.prank(A);
        market.list(address(token), 200e18, PRICE);
        vm.roll(block.number + 1);

        uint256 id = _propose(A);
        _openVoting();
        // 20% of 900 votable (A600+B300); issuer 1000 excluded; escrow does not change supply.
        assertEq(governor.quorum(governor.proposalSnapshot(id)), 180e18);
    }
}
