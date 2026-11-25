// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {AssetFactory} from "../src/AssetFactory.sol";

contract ValuationTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address investorA = address(0xA);

    event ValuationUpdated(uint256 oldValuation, uint256 newValuation, address indexed issuer);

    function setUp() public {
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        vm.prank(issuer);
        token = AssetToken(factory.createAssetWithHash("Can Ho V", "CHV", "ipfs://v", bytes32(uint256(1))));
        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        registry.addToWhitelist(investorA);
        vm.stopPrank();
    }

    function test_startsUnvalued() public view {
        assertEq(token.valuation(), 0);
        assertEq(token.valuationUpdatedAt(), 0);
        assertEq(token.valuationPerToken(), 0);
    }

    function test_issuerUpdatesValuation() public {
        vm.warp(1_000_000);
        vm.expectEmit(true, true, true, true, address(token));
        emit ValuationUpdated(0, 5_000_000_000e6, issuer);
        vm.prank(issuer);
        token.updateValuation(5_000_000_000e6);
        assertEq(token.valuation(), 5_000_000_000e6);
        assertEq(token.valuationUpdatedAt(), 1_000_000);

        vm.expectEmit(true, true, true, true, address(token));
        emit ValuationUpdated(5_000_000_000e6, 6_000_000_000e6, issuer);
        vm.prank(issuer);
        token.updateValuation(6_000_000_000e6);
        assertEq(token.valuation(), 6_000_000_000e6);
    }

    function test_zeroValuationRejected() public {
        vm.prank(issuer);
        vm.expectRevert(AssetToken.InvalidValuation.selector);
        token.updateValuation(0);
    }

    function test_onlyIssuerUpdatesValuation() public {
        bytes32 role = token.ISSUER_ROLE();
        address[3] memory others = [admin, compliance, investorA];
        for (uint256 i = 0; i < others.length; i++) {
            vm.prank(others[i]);
            vm.expectRevert(
                abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, others[i], role)
            );
            token.updateValuation(1e6);
        }
    }

    function test_valuationPerToken() public {
        vm.startPrank(issuer);
        token.updateValuation(1_000_000e6); // 1,000,000 mUSDC for the whole property
        token.mint(issuer, 1000 ether);
        vm.stopPrank();
        assertEq(token.valuationPerToken(), 1000e6); // 1,000 mUSDC per token
    }

    function test_valuationDoesNotTouchTransfers() public {
        vm.startPrank(issuer);
        token.mint(investorA, 10 ether);
        token.updateValuation(7e6);
        vm.stopPrank();
        vm.prank(investorA);
        token.transfer(issuer, 1 ether);
        assertEq(token.balanceOf(investorA), 9 ether);
    }
}
