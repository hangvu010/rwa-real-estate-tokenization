// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {ClaimIssuer} from "../src/onchainid/ClaimIssuer.sol";
import {ClaimTopicsRegistry} from "../src/onchainid/ClaimTopicsRegistry.sol";
import {TrustedIssuersRegistry} from "../src/onchainid/TrustedIssuersRegistry.sol";
import {ClaimIdentityRegistry} from "../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";
import {MigrateIdentity} from "../script/MigrateIdentity.s.sol";

/// Migration from the legacy whitelist: every whitelisted wallet gets an ONCHAINID identity with
/// KYC, tier-1 and residency claims signed by the platform ClaimIssuer.
contract MigrateIdentityTest is Test {
    address admin = address(0xA11);
    uint256 compliancePk = 0xC0C0;
    address compliance;
    address alice = address(0xA1);
    address kim = address(0x410);
    address stranger = address(0xD00);

    IdentityRegistry legacy;
    ClaimIdentityRegistry reg;
    ClaimIssuer issuer;
    MigrateIdentity script;

    function setUp() public {
        compliance = vm.addr(compliancePk);
        legacy = new IdentityRegistry(admin, compliance);
        vm.startPrank(compliance);
        legacy.registerInvestor(alice, false);
        legacy.registerInvestor(kim, true);
        vm.stopPrank();

        ClaimTopicsRegistry topics = new ClaimTopicsRegistry(admin);
        TrustedIssuersRegistry trusted = new TrustedIssuersRegistry(admin);
        issuer = new ClaimIssuer(compliance);
        uint256[] memory all = new uint256[](3);
        all[0] = ClaimTopics.KYC;
        all[1] = ClaimTopics.TIER;
        all[2] = ClaimTopics.RESIDENCY;
        vm.startPrank(admin);
        topics.addClaimTopic(ClaimTopics.KYC);
        trusted.addTrustedIssuer(address(issuer), all);
        vm.stopPrank();
        reg = new ClaimIdentityRegistry(admin, compliance, address(topics), address(trusted));
        script = new MigrateIdentity();
    }

    function _wallets() internal view returns (address[] memory w) {
        w = new address[](3);
        w[0] = alice;
        w[1] = kim;
        w[2] = stranger;
    }

    function test_migratesWhitelistedWallets() public {
        uint64 until = uint64(block.timestamp + 365 days);
        uint256 migrated = script.migrate(legacy, reg, address(issuer), _wallets(), compliancePk, until);
        assertEq(migrated, 2);
        assertTrue(reg.isVerified(alice));
        assertTrue(reg.isVerified(kim));
        assertFalse(reg.contains(stranger), "not whitelisted: skipped");
        assertEq(reg.investorTier(alice), 1);
        assertFalse(reg.isForeign(alice));
        assertTrue(reg.isForeign(kim), "foreign flag becomes a foreign residency claim");
        assertEq(reg.investorCountry(alice), ClaimTopics.VIETNAM);
    }

    function test_rerunSkipsMigratedWallets() public {
        uint64 until = uint64(block.timestamp + 365 days);
        script.migrate(legacy, reg, address(issuer), _wallets(), compliancePk, until);
        address aliceId = reg.identity(alice);
        uint256 again = script.migrate(legacy, reg, address(issuer), _wallets(), compliancePk, until);
        assertEq(again, 0);
        assertEq(reg.identity(alice), aliceId);
    }
}
