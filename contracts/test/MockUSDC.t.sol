// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {MockUSDC} from "../src/MockUSDC.sol";

contract MockUSDCTest is Test {
    MockUSDC usdc;

    function setUp() public {
        usdc = new MockUSDC();
    }

    function test_metadata() public view {
        assertEq(usdc.name(), "Mock USDC");
        assertEq(usdc.symbol(), "mUSDC");
        assertEq(usdc.decimals(), 6);
    }

    function test_faucetMintsToCaller() public {
        vm.prank(address(0xA));
        usdc.faucet(123e6);
        assertEq(usdc.balanceOf(address(0xA)), 123e6);
        assertEq(usdc.totalSupply(), 123e6);
    }
}
