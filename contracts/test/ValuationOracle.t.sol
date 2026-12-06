// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TimelockController} from "@openzeppelin/contracts/governance/TimelockController.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {GovernanceBase} from "./GovernanceBase.sol";
import {ValuationOracle} from "../src/ValuationOracle.sol";
import {PropertyRecord} from "../src/PropertyRecord.sol";
import {SeparatedAccessControl} from "../src/SeparatedAccessControl.sol";

/// @dev Appraiser oracle: EIP-712 appraisals relayed by anyone, registry under multisig + timelock,
/// attack cases (replay, expiry, revoked appraiser, wrong domain, malleability, front-running,
/// rollback), the AI cross-check flag, and the governance sale guard.
contract ValuationOracleTest is GovernanceBase {
    ValuationOracle oracle;
    TimelockController adminTimelock;

    uint256 constant ADMIN_DELAY = 120;
    uint256 constant SPREAD = 1_500; // 15 %
    uint256 constant VALIDITY = 365 days;
    bytes32 constant MODEL = keccak256("valuation-ridge-v1");
    bytes32 constant REPORT = sha256("bao cao tham dinh");
    uint256 constant SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141;

    uint256 pkAp1 = 0xA9901;
    uint256 pkAp2 = 0xA9902;
    uint256 pkAp3 = 0xA9903;
    address ap1;
    address ap2;
    address ap3;
    address relayer = address(0x7E1A7);

    event ValuationRecorded(
        address indexed asset,
        uint256 indexed index,
        uint256 valueUSDC,
        uint256 aiEstimateUSDC,
        uint256 appraisers,
        bool flagged,
        uint64 validUntil,
        address relayer
    );

    function setUp() public override {
        super.setUp();
        ap1 = vm.addr(pkAp1);
        ap2 = vm.addr(pkAp2);
        ap3 = vm.addr(pkAp3);
        address[] memory proposers = new address[](1);
        proposers[0] = address(multisig);
        address[] memory executors = new address[](1);
        executors[0] = address(0);
        adminTimelock = new TimelockController(ADMIN_DELAY, proposers, executors, address(0));
        // After the handover the admin is the AdminTimelock; the multisig is the guardian.
        oracle = new ValuationOracle(address(adminTimelock), address(multisig), 1, SPREAD, VALIDITY);
        vm.startPrank(address(adminTimelock));
        oracle.addAppraiser(ap1, "TDV-001", uint64(block.timestamp + 730 days));
        oracle.addAppraiser(ap2, "TDV-002", uint64(block.timestamp + 730 days));
        oracle.addAppraiser(ap3, "TDV-003", uint64(block.timestamp + 730 days));
        vm.stopPrank();
    }

    // ------------------------------------------------------------ helpers

    function _ap(uint256 value, uint256 nonce) internal view returns (ValuationOracle.Appraisal memory a) {
        a = ValuationOracle.Appraisal({
            asset: address(token),
            valueUSDC: value,
            aiEstimateUSDC: 1_000_000e6,
            aiLowUSDC: 600_000e6,
            aiHighUSDC: 1_650_000e6,
            modelHash: MODEL,
            reportHash: REPORT,
            reportCid: "bafkreib3tdvexample",
            issuedAt: uint64(block.timestamp),
            validUntil: uint64(block.timestamp + 180 days),
            nonce: nonce
        });
    }

    /// Independent EIP-712 encoding (what the backend / a wallet computes), per domain.
    function _digest(ValuationOracle.Appraisal memory a, uint256 chainId, address verifying)
        internal
        pure
        returns (bytes32)
    {
        bytes32 domain = keccak256(
            abi.encode(
                keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
                keccak256("ValuationOracle"),
                keccak256("1"),
                chainId,
                verifying
            )
        );
        bytes32 structHash = keccak256(
            bytes.concat(
                abi.encode(
                    keccak256(
                        "Appraisal(address asset,uint256 valueUSDC,uint256 aiEstimateUSDC,uint256 aiLowUSDC,uint256 aiHighUSDC,bytes32 modelHash,bytes32 reportHash,string reportCid,uint64 issuedAt,uint64 validUntil,uint256 nonce)"
                    ),
                    a.asset,
                    a.valueUSDC,
                    a.aiEstimateUSDC,
                    a.aiLowUSDC,
                    a.aiHighUSDC,
                    a.modelHash
                ),
                abi.encode(a.reportHash, keccak256(bytes(a.reportCid)), a.issuedAt, a.validUntil, a.nonce)
            )
        );
        return keccak256(abi.encodePacked("\x19\x01", domain, structHash));
    }

    function _signAp(uint256 pk, ValuationOracle.Appraisal memory a) internal view returns (bytes memory) {
        return _sign(pk, _digest(a, block.chainid, address(oracle)));
    }

    function _one(ValuationOracle.Appraisal memory a, bytes memory sig)
        internal
        pure
        returns (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs)
    {
        as_ = new ValuationOracle.Appraisal[](1);
        sigs = new bytes[](1);
        as_[0] = a;
        sigs[0] = sig;
    }

    /// Batch signed by the given keys, ordered by signer address (as the contract requires).
    function _batch(uint256[] memory pks, uint256[] memory values, uint256 nonce)
        internal
        view
        returns (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs)
    {
        uint256 n = pks.length;
        for (uint256 i = 1; i < n; i++) {
            for (uint256 j = i; j > 0 && vm.addr(pks[j - 1]) > vm.addr(pks[j]); j--) {
                (pks[j - 1], pks[j]) = (pks[j], pks[j - 1]);
                (values[j - 1], values[j]) = (values[j], values[j - 1]);
            }
        }
        as_ = new ValuationOracle.Appraisal[](n);
        sigs = new bytes[](n);
        for (uint256 i = 0; i < n; i++) {
            as_[i] = _ap(values[i], nonce);
            sigs[i] = _signAp(pks[i], as_[i]);
        }
    }

    function _three(uint256 v1, uint256 v2, uint256 v3)
        internal
        view
        returns (ValuationOracle.Appraisal[] memory, bytes[] memory)
    {
        uint256[] memory pks = new uint256[](3);
        uint256[] memory vals = new uint256[](3);
        (pks[0], pks[1], pks[2]) = (pkAp1, pkAp2, pkAp3);
        (vals[0], vals[1], vals[2]) = (v1, v2, v3);
        return _batch(pks, vals, 7);
    }

    function _submitOne(uint256 pk, uint256 value, uint256 nonce) internal returns (uint256) {
        ValuationOracle.Appraisal memory a = _ap(value, nonce);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pk, a));
        vm.prank(relayer);
        return oracle.submitAppraisals(as_, sigs);
    }

    // ------------------------------------------------------------ happy path

    function test_encodingMatchesWalletDigest() public view {
        ValuationOracle.Appraisal memory a = _ap(1_050_000e6, 1);
        assertEq(oracle.appraisalDigest(a), _digest(a, block.chainid, address(oracle)));
    }

    function test_singleAppraisal_relayedByAnyone_isRecorded() public {
        ValuationOracle.Appraisal memory a = _ap(1_050_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.expectEmit(true, true, true, true, address(oracle));
        emit ValuationRecorded(address(token), 1, 1_050_000e6, 1_000_000e6, 1, false, a.validUntil, relayer);
        vm.prank(relayer);
        oracle.submitAppraisals(as_, sigs);

        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertEq(v.valueUSDC, 1_050_000e6);
        assertEq(v.aiEstimateUSDC, 1_000_000e6);
        assertEq(v.appraisers, 1);
        assertFalse(v.flagged);
        assertEq(v.modelHash, MODEL);
        assertEq(v.reportHash, REPORT);
        assertEq(v.validUntil, a.validUntil);
        assertTrue(oracle.isFresh(address(token)));
        assertEq(oracle.requireFreshAppraisal(address(token)), 1_050_000e6);
        assertTrue(oracle.nonceUsed(ap1, 1));
        assertEq(oracle.valuationCount(address(token)), 1);
    }

    function test_threeAppraisers_medianRecorded() public {
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _three(1_000_000e6, 1_100_000e6, 1_040_000e6);
        oracle.submitAppraisals(as_, sigs);
        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertEq(v.valueUSDC, 1_040_000e6);
        assertEq(v.appraisers, 3);
        bytes32[] memory reports = new bytes32[](3);
        (reports[0], reports[1], reports[2]) = (REPORT, REPORT, REPORT);
        assertEq(v.reportHash, keccak256(abi.encodePacked(reports)));
    }

    function test_appraisersDisagree_reverts() public {
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _three(1_000_000e6, 1_200_000e6, 1_050_000e6);
        vm.expectRevert(
            abi.encodeWithSelector(ValuationOracle.AppraisalsDisagree.selector, 1_000_000e6, 1_200_000e6, SPREAD)
        );
        oracle.submitAppraisals(as_, sigs);
    }

    function test_minAppraisers_enforced() public {
        vm.prank(address(adminTimelock));
        oracle.setParams(2, SPREAD, VALIDITY);
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.BadBatch.selector, 1, 1, 2));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_mismatchedLengthsAndEmptyBatch_revert() public {
        ValuationOracle.Appraisal[] memory none = new ValuationOracle.Appraisal[](0);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.BadBatch.selector, 0, 0, 1));
        oracle.submitAppraisals(none, new bytes[](0));
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_,) = _one(a, _signAp(pkAp1, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.BadBatch.selector, 1, 2, 1));
        oracle.submitAppraisals(as_, new bytes[](2));
    }

    // ------------------------------------------------------------ AI cross-check

    function test_outsideAiRange_singleAppraiser_isFlagged_thenSecondOpinionClears() public {
        _submitOne(pkAp1, 2_000_000e6, 1); // AI range tops out at 1.65M
        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertTrue(v.flagged);
        assertTrue(oracle.isFresh(address(token)));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.AppraisalFlagged.selector, address(token)));
        oracle.requireFreshAppraisal(address(token));

        vm.warp(block.timestamp + 1 days);
        uint256[] memory pks = new uint256[](2);
        uint256[] memory vals = new uint256[](2);
        (pks[0], pks[1]) = (pkAp2, pkAp3);
        (vals[0], vals[1]) = (1_950_000e6, 2_050_000e6);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _batch(pks, vals, 2);
        oracle.submitAppraisals(as_, sigs);
        v = oracle.latestValuation(address(token));
        assertFalse(v.flagged, "two independent humans outweigh the AI tripwire");
        assertEq(v.valueUSDC, 2_000_000e6);
        assertEq(oracle.requireFreshAppraisal(address(token)), 2_000_000e6);
    }

    function test_invalidAiRange_reverts() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        a.aiLowUSDC = 1_200_000e6; // low > estimate
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.InvalidAppraisal.selector, 0));
        oracle.submitAppraisals(as_, sigs);
    }

    // ------------------------------------------------------------ attacks

    function test_attack_replaySameBatch() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        oracle.submitAppraisals(as_, sigs);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NonceAlreadyUsed.selector, ap1, 1));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_replayOnAnotherAsset() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        bytes memory sig = _signAp(pkAp1, a);
        a.asset = address(0xBEEF); // same signature, another property
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        address recovered = ECDSA.recover(_digest(a, block.chainid, address(oracle)), sig);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NotAppraiser.selector, recovered));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_tamperedValue() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        bytes memory sig = _signAp(pkAp1, a);
        a.valueUSDC = 1_400_000e6; // relayer inflates the price
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        vm.expectPartialRevert(ValuationOracle.NotAppraiser.selector);
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_expired() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.warp(uint256(a.validUntil) + 1);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.Expired.selector, 0, a.validUntil));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_valuationGoesStaleAfterValidUntil() public {
        _submitOne(pkAp1, 1_000_000e6, 1);
        vm.warp(block.timestamp + 181 days);
        assertFalse(oracle.isFresh(address(token)));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NoFreshAppraisal.selector, address(token)));
        oracle.requireFreshAppraisal(address(token));
    }

    function test_attack_issuedInFuture_and_validityTooLong() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        a.issuedAt = uint64(block.timestamp + 1 hours);
        a.validUntil = uint64(block.timestamp + 10 days);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NotYetIssued.selector, 0, a.issuedAt));
        oracle.submitAppraisals(as_, sigs);

        a = _ap(1_000_000e6, 2);
        a.validUntil = uint64(block.timestamp + VALIDITY + 1);
        (as_, sigs) = _one(a, _signAp(pkAp1, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.ValidityTooLong.selector, 0));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_revokedAppraiser_suspendedByMultisigImmediately() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        // 2-of-3 guardian: emergencyRevoke runs at once, no timelock.
        uint256 id = _msSubmitAndApprove(
            address(oracle), abi.encodeCall(SeparatedAccessControl.emergencyRevoke, (oracle.APPRAISER_ROLE(), ap1))
        );
        vm.prank(owner1);
        multisig.execute(id);
        (,, bool active) = oracle.license(ap1);
        assertFalse(active);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NotAppraiser.selector, ap1));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_singleBoardMemberCannotSuspend() public {
        bytes32 role = oracle.APPRAISER_ROLE();
        bytes32 guardian = oracle.GUARDIAN_ROLE();
        vm.prank(owner1);
        uint256 id = multisig.submit(
            address(oracle), 0, abi.encodeCall(SeparatedAccessControl.emergencyRevoke, (role, ap1)), "x"
        );
        vm.prank(owner1);
        vm.expectRevert();
        multisig.execute(id);
        vm.prank(owner1);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, owner1, guardian)
        );
        oracle.emergencyRevoke(role, ap1);
        (,, bool active) = oracle.license(ap1);
        assertTrue(active);
    }

    function test_attack_removedAppraiser_and_expiredLicense() public {
        vm.prank(address(adminTimelock));
        oracle.removeAppraiser(ap2);
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp2, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NotAppraiser.selector, ap2));
        oracle.submitAppraisals(as_, sigs);

        // licence ran out while the appraisal itself is still within validity
        vm.prank(address(adminTimelock));
        oracle.addAppraiser(ap2, "TDV-002", uint64(block.timestamp + 10 days));
        vm.warp(block.timestamp + 11 days);
        a = _ap(1_000_000e6, 2);
        (as_, sigs) = _one(a, _signAp(pkAp2, a));
        vm.expectRevert(
            abi.encodeWithSelector(ValuationOracle.LicenseExpired.selector, ap2, uint64(block.timestamp - 1 days))
        );
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_wrongChainId() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        // Signed for a test network (chainId 1337) — must not count on this chain.
        bytes memory sig = _sign(pkAp1, _digest(a, 1337, address(oracle)));
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        vm.expectPartialRevert(ValuationOracle.NotAppraiser.selector);
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_chainForkChangesDomain() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        bytes memory sig = _signAp(pkAp1, a);
        vm.chainId(block.chainid + 1); // after a fork the cached separator is rebuilt
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        vm.expectPartialRevert(ValuationOracle.NotAppraiser.selector);
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_signatureForAnotherOracle() public {
        ValuationOracle other = new ValuationOracle(address(adminTimelock), address(multisig), 1, SPREAD, VALIDITY);
        vm.prank(address(adminTimelock));
        other.addAppraiser(ap1, "TDV-001", uint64(block.timestamp + 730 days));
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        bytes memory sig = _sign(pkAp1, _digest(a, block.chainid, address(other)));
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        vm.expectPartialRevert(ValuationOracle.NotAppraiser.selector);
        oracle.submitAppraisals(as_, sigs);
        other.submitAppraisals(as_, sigs); // valid where it was meant to be
        assertTrue(other.isFresh(address(token)));
        assertFalse(oracle.isFresh(address(token)));
    }

    function test_attack_malleableSignature_highS() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pkAp1, _digest(a, block.chainid, address(oracle)));
        bytes32 s2 = bytes32(SECP256K1_N - uint256(s));
        uint8 v2 = v == 27 ? 28 : 27;
        // Same signer mathematically, but the high-s twin is rejected (OZ ECDSA), so a second valid
        // encoding of one approval does not exist.
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, abi.encodePacked(r, s2, v2));
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureS.selector, s2));
        oracle.submitAppraisals(as_, sigs);
        // compact 64-byte (EIP-2098) form is not accepted either
        bytes32 vs = bytes32(uint256(s) | (uint256(v - 27) << 255));
        (as_, sigs) = _one(a, abi.encodePacked(r, vs));
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureLength.selector, 64));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_frontRunRelay_onlyChangesWhoPaysGas() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        uint256 snap = vm.snapshotState();
        vm.prank(relayer);
        oracle.submitAppraisals(as_, sigs);
        ValuationOracle.Valuation memory honest = oracle.latestValuation(address(token));
        vm.revertToState(snap);

        // A mempool watcher copies the calldata and lands first.
        vm.prank(stranger);
        oracle.submitAppraisals(as_, sigs);
        ValuationOracle.Valuation memory raced = oracle.latestValuation(address(token));
        assertEq(abi.encode(raced), abi.encode(honest), "same record whoever relays");
        vm.prank(relayer);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NonceAlreadyUsed.selector, ap1, 1));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_frontRunWithSubsetOfBatch_cannotDropTheSecondOpinion() public {
        vm.prank(address(adminTimelock));
        oracle.setParams(2, SPREAD, VALIDITY);
        uint256[] memory pks = new uint256[](2);
        uint256[] memory vals = new uint256[](2);
        (pks[0], pks[1]) = (pkAp1, pkAp2);
        (vals[0], vals[1]) = (1_000_000e6, 1_050_000e6);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _batch(pks, vals, 3);
        (ValuationOracle.Appraisal[] memory one_, bytes[] memory oneSig) = _one(as_[0], sigs[0]);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.BadBatch.selector, 1, 1, 2));
        oracle.submitAppraisals(one_, oneSig);
        oracle.submitAppraisals(as_, sigs);
        assertEq(oracle.latestValuation(address(token)).appraisers, 2);
    }

    function test_attack_sameAppraiserTwiceOrUnsorted() public {
        ValuationOracle.Appraisal[] memory as_ = new ValuationOracle.Appraisal[](2);
        bytes[] memory sigs = new bytes[](2);
        as_[0] = _ap(1_000_000e6, 1);
        as_[1] = _ap(1_000_000e6, 2);
        sigs[0] = _signAp(pkAp1, as_[0]);
        sigs[1] = _signAp(pkAp1, as_[1]);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.SignersNotSorted.selector, 1));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_attack_rollbackToOlderAppraisal() public {
        ValuationOracle.Appraisal memory older = _ap(900_000e6, 1);
        bytes memory olderSig = _signAp(pkAp1, older);
        vm.warp(block.timestamp + 30 days);
        _submitOne(pkAp2, 1_200_000e6, 1); // newer appraisal recorded
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(older, olderSig);
        vm.expectRevert(
            abi.encodeWithSelector(ValuationOracle.StaleAppraisal.selector, 0, older.issuedAt, uint64(block.timestamp))
        );
        oracle.submitAppraisals(as_, sigs);
        assertEq(oracle.latestValuation(address(token)).valueUSDC, 1_200_000e6);
    }

    function test_attack_mixedAssetsInOneBatch() public {
        ValuationOracle.Appraisal[] memory as_ = new ValuationOracle.Appraisal[](2);
        bytes[] memory sigs = new bytes[](2);
        (uint256 pkLo, uint256 pkHi) = ap1 < ap2 ? (pkAp1, pkAp2) : (pkAp2, pkAp1);
        as_[0] = _ap(1_000_000e6, 1);
        as_[1] = _ap(1_000_000e6, 1);
        as_[1].asset = address(0xBEEF);
        sigs[0] = _signAp(pkLo, as_[0]);
        sigs[1] = _signAp(pkHi, as_[1]);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.AssetMismatch.selector, 1));
        oracle.submitAppraisals(as_, sigs);
    }

    function test_cancelNonce_killsSignedButUnrelayedAppraisal() public {
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 9);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.prank(ap1);
        oracle.cancelNonce(9);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NonceAlreadyUsed.selector, ap1, 9));
        oracle.submitAppraisals(as_, sigs);
    }

    // ------------------------------------------------------------ registry under multisig + timelock

    function test_addAppraiser_onlyViaMultisigAndTimelockDelay() public {
        address newAp = vm.addr(0xA9904);
        bytes memory call_ = abi.encodeCall(oracle.addAppraiser, (newAp, "TDV-004", uint64(block.timestamp + 365 days)));
        bytes32 salt = keccak256("add-tdv-004");
        // the old admin wallet / a board member alone have no power
        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, admin, bytes32(0))
        );
        oracle.addAppraiser(newAp, "TDV-004", uint64(block.timestamp + 365 days));

        uint256 id = _msSubmitAndApprove(
            address(adminTimelock),
            abi.encodeCall(adminTimelock.schedule, (address(oracle), 0, call_, bytes32(0), salt, ADMIN_DELAY))
        );
        vm.prank(owner1);
        multisig.execute(id);
        vm.expectRevert();
        adminTimelock.execute(address(oracle), 0, call_, bytes32(0), salt);
        vm.warp(block.timestamp + ADMIN_DELAY);
        adminTimelock.execute(address(oracle), 0, call_, bytes32(0), salt);
        (string memory lic,, bool active) = oracle.license(newAp);
        assertEq(lic, "TDV-004");
        assertTrue(active);
    }

    function test_adminCannotAlsoBeAppraiser() public {
        bytes32 role = oracle.APPRAISER_ROLE();
        vm.prank(address(adminTimelock));
        vm.expectRevert(
            abi.encodeWithSelector(SeparatedAccessControl.RoleConflict.selector, address(adminTimelock), role)
        );
        oracle.addAppraiser(address(adminTimelock), "X", uint64(block.timestamp + 1 days));
    }

    function test_guardianCannotRevokeAdminOrGrant() public {
        vm.startPrank(address(multisig));
        vm.expectRevert(abi.encodeWithSelector(SeparatedAccessControl.NotRevocableByGuardian.selector, bytes32(0)));
        oracle.emergencyRevoke(bytes32(0), address(adminTimelock));
        vm.expectRevert();
        oracle.addAppraiser(address(0x1234), "X", uint64(block.timestamp + 1 days));
        vm.stopPrank();
    }

    function test_paramsValidation() public {
        vm.startPrank(address(adminTimelock));
        vm.expectRevert(ValuationOracle.InvalidParams.selector);
        oracle.setParams(0, SPREAD, VALIDITY);
        vm.expectRevert(ValuationOracle.InvalidParams.selector);
        oracle.setParams(8, SPREAD, VALIDITY);
        vm.expectRevert(ValuationOracle.InvalidParams.selector);
        oracle.setParams(1, 10_001, VALIDITY);
        vm.expectRevert(ValuationOracle.InvalidParams.selector);
        oracle.setParams(1, SPREAD, 4 * 365 days);
        vm.expectRevert(ValuationOracle.InvalidParams.selector);
        oracle.addAppraiser(address(0x1234), "", uint64(block.timestamp + 1 days));
        vm.stopPrank();
    }

    // ------------------------------------------------------------ consumers

    function test_priceBand() public {
        _submitOne(pkAp1, 1_000_000e6, 1);
        assertEq(oracle.deviationBps(address(token), 1_100_000e6), 1_000);
        assertEq(oracle.deviationBps(address(token), 800_000e6), 2_000);
        oracle.requirePriceWithinBand(address(token), 1_150_000e6, 2_000);
        vm.expectRevert(
            abi.encodeWithSelector(
                ValuationOracle.PriceOutsideBand.selector, address(token), 1_300_000e6, 1_000_000e6, 2_000
            )
        );
        oracle.requirePriceWithinBand(address(token), 1_300_000e6, 2_000);
    }

    function _saleProposal()
        internal
        view
        returns (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d)
    {
        t = new address[](2);
        v = new uint256[](2);
        c = new bytes[](2);
        t[0] = address(oracle);
        c[0] = abi.encodeCall(oracle.requireFreshAppraisal, (address(token)));
        t[1] = address(record);
        c[1] = abi.encodeCall(record.setStatus, (PropertyRecord.Status.ForSale, "Rao ban theo tham dinh"));
        d = "Rao ban toa nha";
    }

    function test_governanceSaleProposal_needsFreshUnflaggedAppraisalAtExecution() public {
        (address[] memory t, uint256[] memory v, bytes[] memory c, string memory d) = _saleProposal();
        vm.prank(A);
        uint256 pid = governor.propose(t, v, c, d);
        _openVoting();
        vm.prank(A);
        governor.castVote(pid, 1);
        _closeVoting();
        governor.queue(t, v, c, keccak256(bytes(d)));
        vm.warp(block.timestamp + TL_DELAY + 1);
        // voters approved, but no appraisal exists: the guard call makes the whole proposal revert
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NoFreshAppraisal.selector, address(token)));
        governor.execute(t, v, c, keccak256(bytes(d)));
        assertEq(uint8(record.status()), uint8(PropertyRecord.Status.Active));

        _submitOne(pkAp1, 2_000_000e6, 1); // outside the AI range -> flagged
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.AppraisalFlagged.selector, address(token)));
        governor.execute(t, v, c, keccak256(bytes(d)));

        vm.warp(block.timestamp + 1);
        _submitOne(pkAp2, 1_100_000e6, 2);
        governor.execute(t, v, c, keccak256(bytes(d)));
        assertEq(uint8(record.status()), uint8(PropertyRecord.Status.ForSale));
    }

    // ------------------------------------------------------------ fuzz

    function testFuzz_medianAndSpread(uint256 v1, uint256 v2, uint256 v3) public {
        v1 = bound(v1, 1e6, 1e15);
        v2 = bound(v2, 1e6, 1e15);
        v3 = bound(v3, 1e6, 1e15);
        uint256 lo = v1 < v2 ? (v1 < v3 ? v1 : v3) : (v2 < v3 ? v2 : v3);
        uint256 hi = v1 > v2 ? (v1 > v3 ? v1 : v3) : (v2 > v3 ? v2 : v3);
        uint256 mid = v1 + v2 + v3 - lo - hi;
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _three(v1, v2, v3);
        if ((hi - lo) * 10_000 > SPREAD * lo) {
            vm.expectPartialRevert(ValuationOracle.AppraisalsDisagree.selector);
            oracle.submitAppraisals(as_, sigs);
        } else {
            oracle.submitAppraisals(as_, sigs);
            ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
            assertEq(v.valueUSDC, mid);
            assertGe(v.valueUSDC, lo);
            assertLe(v.valueUSDC, hi);
            // flag iff someone is outside the AI range and there is no extra opinion (3 > min 1: never)
            assertFalse(v.flagged);
        }
    }

    function testFuzz_unregisteredKeyNeverRecords(uint256 pk) public {
        pk = bound(pk, 1, SECP256K1_N - 1);
        vm.assume(pk != pkAp1 && pk != pkAp2 && pk != pkAp3);
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pk, a));
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NotAppraiser.selector, vm.addr(pk)));
        oracle.submitAppraisals(as_, sigs);
    }

    function testFuzz_anyTamperedFieldBreaksSignature(uint8 field, uint64 delta) public {
        delta = uint64(bound(delta, 1, 1 days));
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        bytes memory sig = _signAp(pkAp1, a);
        field = uint8(bound(field, 0, 9));
        if (field == 0) a.valueUSDC += delta;
        else if (field == 1) a.aiEstimateUSDC -= delta;
        else if (field == 2) a.aiLowUSDC -= delta;
        else if (field == 3) a.aiHighUSDC += delta;
        else if (field == 4) a.modelHash = keccak256(abi.encode(delta));
        else if (field == 5) a.reportHash = keccak256(abi.encode(delta));
        else if (field == 6) a.reportCid = "bafkreiattacker";
        else if (field == 7) a.issuedAt -= delta;
        else if (field == 8) a.validUntil -= delta;
        else a.nonce += delta;
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, sig);
        vm.expectPartialRevert(ValuationOracle.NotAppraiser.selector);
        oracle.submitAppraisals(as_, sigs);
    }

    function testFuzz_flagRule(uint256 value) public {
        value = bound(value, 1e6, 1e13);
        _submitOne(pkAp1, value, 1);
        bool outside = value < 600_000e6 || value > 1_650_000e6;
        assertEq(oracle.latestValuation(address(token)).flagged, outside);
    }

    function testFuzz_expiryBoundary(uint64 dt) public {
        dt = uint64(bound(dt, 0, 400 days));
        ValuationOracle.Appraisal memory a = _ap(1_000_000e6, 1);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        vm.warp(block.timestamp + dt);
        if (block.timestamp > a.validUntil) {
            vm.expectRevert(abi.encodeWithSelector(ValuationOracle.Expired.selector, 0, a.validUntil));
            oracle.submitAppraisals(as_, sigs);
        } else {
            oracle.submitAppraisals(as_, sigs);
            assertTrue(oracle.isFresh(address(token)));
        }
    }

    // ------------------------------------------------------------ second opinion in a separate tx (audit M-1 fix)

    function test_attack_splitBatchFrontRun_secondHalfStillClearsFlag() public {
        // ap1 and ap2 both appraise 2.0M (outside the AI range) at the same second, meant as one batch.
        uint256[] memory pks = new uint256[](2);
        uint256[] memory vals = new uint256[](2);
        (pks[0], pks[1]) = (pkAp1, pkAp2);
        (vals[0], vals[1]) = (2_000_000e6, 2_050_000e6);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _batch(pks, vals, 11);
        // A griefer copies the first half from the mempool and relays it alone: flagged.
        (ValuationOracle.Appraisal[] memory first, bytes[] memory firstSig) = _one(as_[0], sigs[0]);
        vm.prank(stranger);
        oracle.submitAppraisals(first, firstSig);
        assertTrue(oracle.latestValuation(address(token)).flagged);
        // The full batch now fails on the used nonce, but the second half alone is still accepted
        // (same issuedAt is not "older") and counts as the second opinion.
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.NonceAlreadyUsed.selector, vm.addr(_sorted0(pks)), 11));
        oracle.submitAppraisals(as_, sigs);
        (ValuationOracle.Appraisal[] memory second, bytes[] memory secondSig) = _one(as_[1], sigs[1]);
        vm.prank(relayer);
        oracle.submitAppraisals(second, secondSig);
        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertFalse(v.flagged, "splitting the batch must not block the second opinion");
        assertEq(v.appraisers, 2);
        assertEq(oracle.requireFreshAppraisal(address(token)), as_[1].valueUSDC);
    }

    function _sorted0(uint256[] memory pks) internal pure returns (uint256) {
        return pks[0]; // _batch sorts pks in place by signer address
    }

    function test_secondOpinion_sameAppraiserCannotClearOwnFlag() public {
        _submitOne(pkAp1, 2_000_000e6, 1);
        vm.warp(block.timestamp + 1 hours);
        _submitOne(pkAp1, 2_000_000e6, 2);
        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertTrue(v.flagged);
        assertEq(v.appraisers, 1);
    }

    function test_secondOpinion_mustAgreeWithFlaggedValue() public {
        _submitOne(pkAp1, 2_000_000e6, 1);
        vm.warp(block.timestamp + 1 hours);
        _submitOne(pkAp2, 3_000_000e6, 1); // 50 % away from the flagged value: not a confirmation
        ValuationOracle.Valuation memory v = oracle.latestValuation(address(token));
        assertTrue(v.flagged);
        assertEq(v.appraisers, 1);
        assertEq(v.valueUSDC, 3_000_000e6);
    }

    function test_secondOpinion_afterExpiry_doesNotCount() public {
        ValuationOracle.Appraisal memory a = _ap(2_000_000e6, 1);
        a.validUntil = uint64(block.timestamp + 1 days);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _one(a, _signAp(pkAp1, a));
        oracle.submitAppraisals(as_, sigs);
        vm.warp(block.timestamp + 2 days);
        _submitOne(pkAp2, 2_000_000e6, 1);
        assertTrue(oracle.latestValuation(address(token)).flagged, "an expired flagged record is not a first opinion any more");
    }

    function test_batchWithDifferentModels_reverts() public {
        uint256[] memory pks = new uint256[](2);
        uint256[] memory vals = new uint256[](2);
        (pks[0], pks[1]) = (pkAp1, pkAp2);
        (vals[0], vals[1]) = (1_000_000e6, 1_020_000e6);
        (ValuationOracle.Appraisal[] memory as_, bytes[] memory sigs) = _batch(pks, vals, 5);
        as_[1].modelHash = keccak256("valuation-ridge-v2");
        sigs[1] = _signAp(pks[1], as_[1]);
        vm.expectRevert(abi.encodeWithSelector(ValuationOracle.ModelMismatch.selector, 1));
        oracle.submitAppraisals(as_, sigs);
    }
}
