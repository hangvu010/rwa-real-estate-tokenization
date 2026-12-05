// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {AssetToken} from "../src/AssetToken.sol";

/// @dev Random transfers / mints / forced transfers / issuer-role changes across a fixed actor set.
contract VotesHandler is Test {
    AssetToken public token;
    address public issuer;
    address public admin;
    address public compliance;
    address[] public actors;

    constructor(AssetToken token_, address issuer_, address admin_, address compliance_, address[] memory actors_) {
        token = token_;
        issuer = issuer_;
        admin = admin_;
        compliance = compliance_;
        actors = actors_;
    }

    function actorCount() external view returns (uint256) {
        return actors.length;
    }

    function _actor(uint256 seed) internal view returns (address) {
        return actors[seed % actors.length];
    }

    function transfer(uint256 fromSeed, uint256 toSeed, uint256 amount) external {
        address from = _actor(fromSeed);
        address to = _actor(toSeed);
        amount = bound(amount, 0, token.balanceOf(from));
        vm.prank(from);
        token.transfer(to, amount);
        vm.roll(block.number + 1);
    }

    function mint(uint256 toSeed, uint256 amount) external {
        amount = bound(amount, 0, 1_000e18);
        vm.prank(issuer);
        token.mint(_actor(toSeed), amount);
        vm.roll(block.number + 1);
    }

    function forced(uint256 fromSeed, uint256 toSeed, uint256 amount) external {
        address from = _actor(fromSeed);
        amount = bound(amount, 0, token.balanceOf(from));
        vm.prank(compliance);
        token.forcedTransfer(from, _actor(toSeed), amount);
    }

    function toggleIssuer(uint256 seed) external {
        address who = _actor(seed);
        if (who == issuer) return;
        bytes32 role = token.ISSUER_ROLE();
        vm.prank(admin);
        if (token.hasRole(role, who)) token.revokeRole(role, who);
        else token.grantRole(role, who);
    }
}

contract GovernanceInvariantTest is GovernanceBase {
    VotesHandler handler;
    address[] actors;

    function setUp() public override {
        super.setUp();
        actors.push(A);
        actors.push(B);
        actors.push(C);
        actors.push(issuer);
        actors.push(contractor);
        handler = new VotesHandler(token, issuer, admin, compliance, actors);
        targetContract(address(handler));
    }

    /// Votable supply == sum of voting power == supply held by non-issuer wallets.
    function invariant_votesEqualNonIssuerBalances() public view {
        uint256 sumVotes;
        uint256 nonIssuer;
        bytes32 role = token.ISSUER_ROLE();
        for (uint256 i = 0; i < actors.length; i++) {
            address a = actors[i];
            uint256 v = token.getVotes(a);
            sumVotes += v;
            if (token.hasRole(role, a)) {
                assertEq(v, 0, "issuer wallet has votes");
            } else {
                assertEq(v, token.balanceOf(a), "votes != balance");
                nonIssuer += token.balanceOf(a);
            }
        }
        assertEq(sumVotes, token.votableSupply(), "sum votes != votable supply");
        assertEq(nonIssuer, token.votableSupply(), "votable supply != non-issuer balances");
        assertLe(token.votableSupply(), token.totalSupply());
    }
}
