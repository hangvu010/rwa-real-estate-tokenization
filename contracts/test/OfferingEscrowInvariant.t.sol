// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {OfferingBase} from "./OfferingBase.sol";
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";

/// Random subscribe / cancel / pause / time / finalize / settle / refund sequences.
contract OfferingHandler is Test {
    OfferingEscrow public escrow;
    AssetToken public token;
    MockUSDC public usdc;
    uint256 public id;
    address public compliance;
    address[] public actors;

    constructor(OfferingEscrow e, AssetToken t, MockUSDC u, uint256 id_, address compliance_, address[] memory a) {
        escrow = e;
        token = t;
        usdc = u;
        id = id_;
        compliance = compliance_;
        actors = a;
    }

    function actorCount() external view returns (uint256) {
        return actors.length;
    }

    function subscribe(uint256 who, uint256 tokens) external {
        address a = actors[who % actors.length];
        tokens = bound(tokens, 2, 400);
        vm.prank(a);
        try escrow.subscribe(id, tokens * 1e18) {} catch {}
    }

    function cancel(uint256 who) external {
        vm.prank(actors[who % actors.length]);
        try escrow.cancelSubscription(id) {} catch {}
    }

    function togglePause(bool p) external {
        vm.prank(compliance);
        if (p) {
            try escrow.pause(id) {} catch {}
        } else {
            try escrow.resume(id) {} catch {}
        }
    }

    function wait(uint256 secs) external {
        vm.warp(block.timestamp + bound(secs, 1 hours, 6 days));
    }

    function finalize() external {
        try escrow.finalize(id) {} catch {}
    }

    function settle(uint256 n) external {
        try escrow.settle(id, bound(n, 1, 3)) {} catch {}
    }

    function refund(uint256 who) external {
        vm.prank(actors[who % actors.length]);
        try escrow.claimRefund(id) {} catch {}
    }
}

contract OfferingEscrowInvariant is OfferingBase {
    OfferingHandler handler;
    uint256 id;
    address[] actors;

    function setUp() public {
        _deployOffering();
        id = _openDefault();
        actors.push(alice);
        actors.push(bob);
        actors.push(carol);
        actors.push(kim);
        handler = new OfferingHandler(escrow, token, usdc, id, compliance, actors);
        targetContract(address(handler));
    }

    /// Escrowed money = price x tokens still owed (escrowed or held), always exact.
    function invariant_escrowBalanceMatchesOpenPositions() public view {
        uint256 owedTokens;
        for (uint256 i = 0; i < actors.length; i++) {
            (uint256 amount, uint256 paid, OfferingEscrow.PositionState st) = escrow.positionOf(id, actors[i]);
            if (st == OfferingEscrow.PositionState.Escrowed || st == OfferingEscrow.PositionState.Held) {
                owedTokens += amount;
                assertEq(paid, (amount / U) * escrow.terms(id).price, "paid = tokens x price");
            }
        }
        assertEq(usdc.balanceOf(address(escrow)), (owedTokens / U) * escrow.terms(id).price);
    }

    function invariant_soldWithinHardCap() public view {
        assertLe(escrow.sold(id), escrow.terms(id).hardCap);
    }

    /// Tokens exist only after success, and never more than sold + retained (<= maxSupply).
    function invariant_mintOnlyAfterSuccess() public view {
        OfferingEscrow.Status s = escrow.status(id);
        if (s != OfferingEscrow.Status.Succeeded) assertEq(token.totalSupply(), 0);
        else assertLe(token.totalSupply(), escrow.sold(id) + escrow.terms(id).retainedAmount);
        assertLe(token.totalSupply(), token.maxSupply());
    }

    /// No money is created or lost: investors + escrow + SPV + fee wallet = what was minted to investors.
    function invariant_moneyConserved() public view {
        uint256 total = usdc.balanceOf(address(escrow)) + usdc.balanceOf(spv) + usdc.balanceOf(feeRecipient);
        for (uint256 i = 0; i < actors.length; i++) {
            total += usdc.balanceOf(actors[i]);
        }
        assertEq(total, actors.length * 1_000_000e6);
    }
}
