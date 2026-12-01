// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {DividendDistributor} from "../src/DividendDistributor.sol";

/// @notice Proofs come from backend/app/services/merkle.py via scripts/gen_dividend_fixture.py
/// (test/fixtures/dividend_merkle.json), so these tests also prove Python == Solidity.
contract DividendDistributorTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    MockUSDC usdc;
    DividendDistributor dist;

    address admin = address(0xA11);
    address issuer = address(0x155);
    address compliance = address(0xC0);
    address stranger = address(0xD00);
    address relayer = address(0xBEEF);

    uint64 constant SNAPSHOT = 99;
    uint64 deadline;

    string fixture;
    bytes32 root;
    uint256 total;
    address[] accounts;
    uint256[] amounts;

    function setUp() public {
        vm.roll(100);
        vm.warp(1_800_000_000);
        deadline = uint64(block.timestamp + 30 days);

        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        usdc = new MockUSDC();
        dist = new DividendDistributor(address(usdc), address(registry));

        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can ho Q7", "CHQ7", "ipfs://chq7"));

        fixture = vm.readFile(string.concat(vm.projectRoot(), "/test/fixtures/dividend_merkle.json"));
        root = vm.parseJsonBytes32(fixture, ".root");
        total = vm.parseJsonUint(fixture, ".total");
        accounts = vm.parseJsonAddressArray(fixture, ".accounts");
        amounts = vm.parseJsonUintArray(fixture, ".amounts");

        vm.startPrank(compliance);
        registry.addToWhitelist(issuer);
        for (uint256 i = 0; i < accounts.length; i++) {
            registry.addToWhitelist(accounts[i]);
        }
        vm.stopPrank();

        vm.startPrank(issuer);
        uint256[] memory balances = vm.parseJsonUintArray(fixture, ".balances");
        for (uint256 i = 0; i < accounts.length; i++) {
            token.mint(accounts[i], balances[i]);
        }
        usdc.faucet(10_000e6);
        usdc.approve(address(dist), type(uint256).max);
        vm.stopPrank();
    }

    function _proof(uint256 i) internal view returns (bytes32[] memory) {
        return vm.parseJsonBytes32Array(fixture, string.concat(".proofs[", vm.toString(i), "]"));
    }

    function _create() internal returns (uint256 id) {
        vm.prank(issuer);
        id = dist.createDistribution(address(token), root, total, SNAPSHOT, deadline);
    }

    // ------------------------------------------------------------------ create

    function test_createPullsFundsAndEmits() public {
        uint256 before = usdc.balanceOf(issuer);
        vm.expectEmit(true, true, true, true, address(dist));
        emit DividendDistributor.DistributionCreated(1, address(token), issuer, root, total, SNAPSHOT, deadline);
        uint256 id = _create();
        assertEq(id, 1);
        assertEq(dist.nextDistributionId(), 2);
        assertEq(usdc.balanceOf(address(dist)), total);
        assertEq(usdc.balanceOf(issuer), before - total);
        (address asset, address funder, bytes32 r, uint256 t, uint256 c, uint64 snap, uint64 dl, bool rec) =
            dist.distributions(id);
        assertEq(asset, address(token));
        assertEq(funder, issuer);
        assertEq(r, root);
        assertEq(t, total);
        assertEq(c, 0);
        assertEq(snap, SNAPSHOT);
        assertEq(dl, deadline);
        assertFalse(rec);
        assertEq(dist.remaining(id), total);
    }

    function test_strangerCannotCreate() public {
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.NotIssuer.selector, stranger, address(token)));
        dist.createDistribution(address(token), root, total, SNAPSHOT, deadline);
    }

    function test_adminCannotCreate() public {
        // Separation of duties: the admin of the asset is never its issuer.
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.NotIssuer.selector, admin, address(token)));
        dist.createDistribution(address(token), root, total, SNAPSHOT, deadline);
    }

    function test_createRejectsBadParams() public {
        vm.startPrank(issuer);
        vm.expectRevert(DividendDistributor.EmptyDistribution.selector);
        dist.createDistribution(address(token), root, 0, SNAPSHOT, deadline);

        vm.expectRevert(DividendDistributor.ZeroMerkleRoot.selector);
        dist.createDistribution(address(token), bytes32(0), total, SNAPSHOT, deadline);

        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.InvalidSnapshot.selector, uint256(100)));
        dist.createDistribution(address(token), root, total, 100, deadline);

        uint64 tooSoon = uint64(block.timestamp + 10 minutes);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.InvalidDeadline.selector, tooSoon));
        dist.createDistribution(address(token), root, total, SNAPSHOT, tooSoon);

        uint64 tooLate = uint64(block.timestamp + 3651 days);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.InvalidDeadline.selector, tooLate));
        dist.createDistribution(address(token), root, total, SNAPSHOT, tooLate);
        vm.stopPrank();
    }

    function test_createNeedsAllowance() public {
        vm.startPrank(issuer);
        usdc.approve(address(dist), total - 1);
        vm.expectRevert();
        dist.createDistribution(address(token), root, total, SNAPSHOT, deadline);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ claim

    function test_validClaim() public {
        uint256 id = _create();
        vm.expectEmit(true, true, false, true, address(dist));
        emit DividendDistributor.Claimed(id, accounts[0], amounts[0]);
        vm.prank(accounts[0]);
        dist.claim(id, accounts[0], amounts[0], _proof(0));
        assertEq(usdc.balanceOf(accounts[0]), amounts[0]);
        assertTrue(dist.isClaimed(id, accounts[0]));
        assertFalse(dist.isClaimed(id, accounts[1]));
        assertEq(dist.remaining(id), total - amounts[0]);
    }

    function test_relayerClaimStillPaysAccount() public {
        uint256 id = _create();
        vm.prank(relayer);
        dist.claim(id, accounts[1], amounts[1], _proof(1));
        assertEq(usdc.balanceOf(accounts[1]), amounts[1]);
        assertEq(usdc.balanceOf(relayer), 0);
    }

    function test_doubleClaimReverts() public {
        uint256 id = _create();
        vm.prank(accounts[0]);
        dist.claim(id, accounts[0], amounts[0], _proof(0));
        vm.prank(accounts[0]);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.AlreadyClaimed.selector, id, accounts[0]));
        dist.claim(id, accounts[0], amounts[0], _proof(0));
    }

    function test_badProofReverts() public {
        uint256 id = _create();
        // Inflated amount with the right proof.
        vm.expectRevert(DividendDistributor.InvalidProof.selector);
        dist.claim(id, accounts[0], amounts[0] + 1, _proof(0));
        // Someone else's proof.
        vm.expectRevert(DividendDistributor.InvalidProof.selector);
        dist.claim(id, accounts[0], amounts[0], _proof(1));
        // Right leaf data, wrong account (stealing a leaf is impossible: the account is in the leaf).
        vm.prank(compliance);
        registry.addToWhitelist(stranger);
        vm.expectRevert(DividendDistributor.InvalidProof.selector);
        dist.claim(id, stranger, amounts[0], _proof(0));
        // Empty proof.
        vm.expectRevert(DividendDistributor.InvalidProof.selector);
        dist.claim(id, accounts[0], amounts[0], new bytes32[](0));
    }

    function test_verifyClaimView() public {
        uint256 id = _create();
        assertTrue(dist.verifyClaim(id, accounts[2], amounts[2], _proof(2)));
        assertFalse(dist.verifyClaim(id, accounts[2], amounts[2] + 1, _proof(2)));
    }

    function test_unverifiedCannotClaimUntilReKyc() public {
        uint256 id = _create();
        vm.prank(compliance);
        registry.removeFromWhitelist(accounts[0]);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.NotVerified.selector, accounts[0]));
        dist.claim(id, accounts[0], amounts[0], _proof(0));

        // The right is kept, not confiscated: after re-KYC the same proof works.
        vm.prank(compliance);
        registry.addToWhitelist(accounts[0]);
        dist.claim(id, accounts[0], amounts[0], _proof(0));
        assertEq(usdc.balanceOf(accounts[0]), amounts[0]);
    }

    function test_frozenCannotClaimUntilUnfrozen() public {
        uint256 id = _create();
        vm.prank(compliance);
        token.setFrozen(accounts[3], true);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.AccountFrozen.selector, accounts[3]));
        dist.claim(id, accounts[3], amounts[3], _proof(3));

        vm.prank(compliance);
        token.setFrozen(accounts[3], false);
        dist.claim(id, accounts[3], amounts[3], _proof(3));
        assertEq(usdc.balanceOf(accounts[3]), amounts[3]);
    }

    function test_claimAfterDeadlineReverts() public {
        uint256 id = _create();
        vm.warp(deadline);
        dist.claim(id, accounts[0], amounts[0], _proof(0)); // still open at exactly the deadline
        vm.warp(uint256(deadline) + 1);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.ClaimClosed.selector, id, deadline));
        dist.claim(id, accounts[1], amounts[1], _proof(1));
    }

    function test_unknownDistributionReverts() public {
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.UnknownDistribution.selector, 7));
        dist.claim(7, accounts[0], amounts[0], _proof(0));
    }

    function test_roundingSumEqualsTotal() public {
        uint256 sum;
        for (uint256 i = 0; i < amounts.length; i++) {
            sum += amounts[i];
        }
        assertEq(sum, total, "allocation must add up to the funded total");
        assertTrue(total % 37 != 0, "fixture total is chosen to leave a remainder");

        uint256 id = _create();
        for (uint256 i = 0; i < accounts.length; i++) {
            dist.claim(id, accounts[i], amounts[i], _proof(i));
            assertEq(usdc.balanceOf(accounts[i]), amounts[i]);
        }
        (,,,, uint256 claimedTotal,,,) = dist.distributions(id);
        assertEq(claimedTotal, total);
        assertEq(dist.remaining(id), 0);
        assertEq(usdc.balanceOf(address(dist)), 0, "no dust left in the contract");
    }

    function test_rootCannotDrainOtherDistributions() public {
        // A one-leaf tree whose leaf is worth more than this distribution holds.
        uint256 id1 = _create();
        bytes32 badLeaf = keccak256(bytes.concat(keccak256(abi.encode(accounts[0], total + 5))));
        vm.prank(issuer);
        uint256 id2 = dist.createDistribution(address(token), badLeaf, 5, SNAPSHOT, deadline);
        assertEq(usdc.balanceOf(address(dist)), total + 5);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.ExceedsDistribution.selector, id2));
        dist.claim(id2, accounts[0], total + 5, new bytes32[](0));
        // id1 is untouched.
        assertEq(dist.remaining(id1), total);
    }

    function test_distributionsAreIndependent() public {
        uint256 id1 = _create();
        uint256 id2 = _create(); // same root, second period: both are funded, both claimable once
        dist.claim(id1, accounts[0], amounts[0], _proof(0));
        dist.claim(id2, accounts[0], amounts[0], _proof(0));
        assertEq(usdc.balanceOf(accounts[0]), 2 * amounts[0]);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.AlreadyClaimed.selector, id2, accounts[0]));
        dist.claim(id2, accounts[0], amounts[0], _proof(0));
    }

    // ------------------------------------------------------------------ reclaim

    function test_reclaimAfterDeadline() public {
        uint256 id = _create();
        dist.claim(id, accounts[0], amounts[0], _proof(0));
        uint256 before = usdc.balanceOf(issuer);

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.ClaimStillOpen.selector, id, deadline));
        dist.reclaim(id);

        vm.warp(uint256(deadline) + 1);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.NotIssuer.selector, stranger, address(token)));
        dist.reclaim(id);

        uint256 left = total - amounts[0];
        vm.expectEmit(true, true, false, true, address(dist));
        emit DividendDistributor.Reclaimed(id, issuer, left);
        vm.prank(issuer);
        assertEq(dist.reclaim(id), left);
        assertEq(usdc.balanceOf(issuer), before + left);
        assertEq(usdc.balanceOf(address(dist)), 0);
        assertEq(dist.remaining(id), 0);

        vm.prank(issuer);
        vm.expectRevert(abi.encodeWithSelector(DividendDistributor.AlreadyReclaimed.selector, id));
        dist.reclaim(id);
    }

    function test_reclaimByNewIssuerPaysFunder() public {
        uint256 id = _create();
        address issuer2 = address(0x1552);
        bytes32 issuerRole = token.ISSUER_ROLE();
        vm.prank(admin);
        token.grantRole(issuerRole, issuer2);
        vm.warp(uint256(deadline) + 1);
        uint256 before = usdc.balanceOf(issuer);
        vm.prank(issuer2);
        dist.reclaim(id);
        assertEq(usdc.balanceOf(issuer), before + total);
        assertEq(usdc.balanceOf(issuer2), 0);
    }

    // ------------------------------------------------------------------ gas (forge test --gas-report)

    /// Old model (backend/app/api/dividends.py distribute): one MockUSDC.transfer per holder,
    /// all signed and paid by the issuer.
    function test_gas_legacyPushPayout() public {
        vm.startPrank(issuer);
        for (uint256 i = 0; i < accounts.length; i++) {
            usdc.transfer(accounts[i], amounts[i]);
        }
        vm.stopPrank();
        assertEq(usdc.balanceOf(accounts[3]), amounts[3]);
    }

    /// New model with 128 holders: create once, then each holder claims with a 7-hash proof.
    function test_gas_claimLargeTree() public {
        bytes32 bigRoot = vm.parseJsonBytes32(fixture, ".large.root");
        uint256 bigTotal = vm.parseJsonUint(fixture, ".large.total");
        address who = vm.parseJsonAddress(fixture, ".large.account");
        uint256 amount = vm.parseJsonUint(fixture, ".large.amount");
        bytes32[] memory proof = vm.parseJsonBytes32Array(fixture, ".large.proof");
        assertEq(proof.length, 7);
        vm.prank(compliance);
        registry.addToWhitelist(who);
        vm.prank(issuer);
        uint256 id = dist.createDistribution(address(token), bigRoot, bigTotal, SNAPSHOT, deadline);
        dist.claim(id, who, amount, proof);
        assertEq(usdc.balanceOf(who), amount);
    }

    function test_revertZeroConstructorArgs() public {
        vm.expectRevert(bytes("payment=0"));
        new DividendDistributor(address(0), address(registry));
        vm.expectRevert(bytes("registry=0"));
        new DividendDistributor(address(usdc), address(0));
    }
}
