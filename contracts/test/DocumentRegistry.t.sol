// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {Nonces} from "@openzeppelin/contracts/utils/Nonces.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {AssetToken} from "../src/AssetToken.sol";
import {DocumentRegistry} from "../src/DocumentRegistry.sol";

contract DocumentRegistryTest is Test {
    IdentityRegistry registry;
    AssetFactory factory;
    AssetToken token;
    DocumentRegistry docs;

    uint256 issuerPk = 0x155155;
    uint256 compliancePk = 0xC0C0C0;
    uint256 investorPk = 0xA0A0A0;
    uint256 strangerPk = 0xD00D00;
    address issuer;
    address compliance;
    address investor;
    address stranger;
    address admin = address(0xA11);

    bytes32 constant DOC_HASH = sha256("Ho so phap ly .docx bytes");
    string constant CID = "bafkreiexamplecid";
    bytes32 constant LEGAL_DEED = keccak256("LEGAL_DEED");

    // secp256k1 group order n
    uint256 constant N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141;

    function setUp() public {
        issuer = vm.addr(issuerPk);
        compliance = vm.addr(compliancePk);
        investor = vm.addr(investorPk);
        stranger = vm.addr(strangerPk);
        registry = new IdentityRegistry(admin, compliance);
        factory = new AssetFactory(admin, issuer, address(registry));
        vm.prank(issuer);
        token = AssetToken(factory.createAsset("Can ho", "CH", "ipfs://meta"));
        docs = new DocumentRegistry(address(registry));
        vm.prank(compliance);
        registry.addToWhitelist(investor);
        vm.warp(1_800_000_000);
    }

    function _att(bytes32 purpose, uint256 nonce) internal view returns (DocumentRegistry.DocumentAttestation memory) {
        return DocumentRegistry.DocumentAttestation({
            assetToken: address(token),
            documentHash: DOC_HASH,
            cid: CID,
            docType: LEGAL_DEED,
            purpose: purpose,
            nonce: nonce,
            deadline: block.timestamp + 1 hours
        });
    }

    function _signAtt(uint256 pk, DocumentRegistry.DocumentAttestation memory a) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, docs.hashAttestation(a));
        return abi.encodePacked(r, s, v);
    }

    function _ack(uint256 nonce) internal view returns (DocumentRegistry.PurchaseAck memory) {
        return DocumentRegistry.PurchaseAck({
            assetToken: address(token),
            documentHash: DOC_HASH,
            cid: CID,
            amount: 10 ether,
            pricePerToken: 25e6,
            nonce: nonce,
            deadline: block.timestamp + 1 hours
        });
    }

    function test_domainSeparatorMatchesSpec() public view {
        bytes32 expected = keccak256(
            abi.encode(
                keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
                keccak256("TTCS-RWA-DocumentRegistry"),
                keccak256("1"),
                block.chainid,
                address(docs)
            )
        );
        assertEq(docs.domainSeparator(), expected);
    }

    function test_digestMatchesManualEncoding() public view {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes32 structHash = keccak256(
            abi.encode(
                docs.DOCUMENT_ATTESTATION_TYPEHASH(),
                a.assetToken,
                a.documentHash,
                keccak256(bytes(a.cid)),
                a.docType,
                a.purpose,
                a.nonce,
                a.deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", docs.domainSeparator(), structHash));
        assertEq(docs.hashAttestation(a), digest);
    }

    function test_issuerThenComplianceFullyAttested() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        // Anyone may relay the signed message: msg.sender is not the signer.
        vm.prank(stranger);
        assertEq(docs.attest(a, sig), issuer);
        assertFalse(docs.isFullyAttested(address(token), DOC_HASH));

        DocumentRegistry.DocumentAttestation memory c = _att(docs.COMPLIANCE_REVIEW(), 0);
        docs.attest(c, _signAtt(compliancePk, c));
        assertTrue(docs.isFullyAttested(address(token), DOC_HASH));

        (address signer, uint64 at, bytes32 docType) = docs.attestationOf(address(token), DOC_HASH, docs.ISSUER_ATTEST());
        assertEq(signer, issuer);
        assertEq(at, uint64(block.timestamp));
        assertEq(docType, LEGAL_DEED);
        assertEq(docs.nonces(issuer), 1);
        assertEq(docs.nonces(compliance), 1);
    }

    function test_emitsDocumentAttested() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.expectEmit(true, true, true, true);
        emit DocumentRegistry.DocumentAttested(
            address(token), DOC_HASH, docs.ISSUER_ATTEST(), issuer, LEGAL_DEED, CID, docs.hashAttestation(a)
        );
        docs.attest(a, sig);
    }

    function test_strangerCannotSignAsIssuer() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(strangerPk, a);
        vm.expectRevert(abi.encodeWithSelector(DocumentRegistry.NotIssuer.selector, stranger, address(token)));
        docs.attest(a, sig);
    }

    function test_issuerCannotSignComplianceReview() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.COMPLIANCE_REVIEW(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.expectRevert(abi.encodeWithSelector(DocumentRegistry.NotCompliance.selector, issuer));
        docs.attest(a, sig);
    }

    function test_tamperedHashRecoversAnotherAddress() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        a.documentHash = sha256("tep da bi sua");
        // The signature now recovers to an unrelated address, which holds no role.
        vm.expectPartialRevert(DocumentRegistry.NotIssuer.selector);
        docs.attest(a, sig);
    }

    function test_replayRejectedByNonce() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        docs.attest(a, sig);
        vm.expectRevert(abi.encodeWithSelector(Nonces.InvalidAccountNonce.selector, issuer, 1));
        docs.attest(a, sig);
    }

    function test_expiredRejected() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.warp(a.deadline + 1);
        vm.expectRevert(abi.encodeWithSelector(DocumentRegistry.SignatureExpired.selector, a.deadline));
        docs.attest(a, sig);
    }

    function test_otherDeploymentRejects() public {
        // Same chain, another DocumentRegistry: the domain separator differs, so the signature is useless there.
        DocumentRegistry other = new DocumentRegistry(address(registry));
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.expectPartialRevert(DocumentRegistry.NotIssuer.selector);
        other.attest(a, sig);
    }

    function test_malleableSignatureRejected() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(issuerPk, docs.hashAttestation(a));
        bytes32 s2 = bytes32(N - uint256(s));
        uint8 v2 = v == 27 ? 28 : 27;
        // ecrecover itself accepts (r, n-s, v') and returns the same signer ...
        assertEq(ecrecover(docs.hashAttestation(a), v2, r, s2), issuer);
        // ... but OZ ECDSA refuses s in the upper half of the curve order.
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureS.selector, s2));
        docs.attest(a, abi.encodePacked(r, s2, v2));
    }

    function test_badLengthRejected() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        vm.expectRevert(abi.encodeWithSelector(ECDSA.ECDSAInvalidSignatureLength.selector, 64));
        docs.attest(a, new bytes(64));
    }

    function test_invalidPurposeRejected() public {
        DocumentRegistry.DocumentAttestation memory a = _att(keccak256("OTHER"), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.expectRevert(abi.encodeWithSelector(DocumentRegistry.InvalidPurpose.selector, keccak256("OTHER")));
        docs.attest(a, sig);
    }

    function test_emptyHashRejected() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        a.documentHash = bytes32(0);
        bytes memory sig = _signAtt(issuerPk, a);
        vm.expectRevert(DocumentRegistry.EmptyDocumentHash.selector);
        docs.attest(a, sig);
    }

    function test_purchaseAckByVerifiedInvestor() public {
        DocumentRegistry.PurchaseAck memory p = _ack(0);
        bytes32 digest = docs.hashPurchaseAck(p);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(investorPk, digest);
        assertEq(docs.acknowledge(p, abi.encodePacked(r, s, v)), investor);
        DocumentRegistry.AckRecord memory rec = docs.ackOf(digest);
        assertEq(rec.buyer, investor);
        assertEq(rec.amount, 10 ether);
        assertEq(rec.documentHash, DOC_HASH);
        assertEq(docs.nonces(investor), 1);
    }

    function test_purchaseAckNeedsKyc() public {
        DocumentRegistry.PurchaseAck memory p = _ack(0);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(strangerPk, docs.hashPurchaseAck(p));
        vm.expectRevert(abi.encodeWithSelector(DocumentRegistry.NotVerified.selector, stranger));
        docs.acknowledge(p, abi.encodePacked(r, s, v));
    }

    function test_purchaseAckZeroAmount() public {
        DocumentRegistry.PurchaseAck memory p = _ack(0);
        p.amount = 0;
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(investorPk, docs.hashPurchaseAck(p));
        vm.expectRevert(DocumentRegistry.ZeroAmount.selector);
        docs.acknowledge(p, abi.encodePacked(r, s, v));
    }

    /// Gas numbers quoted in docs/eip712-chu-ky-so.md (run with -vv to see them).
    function test_gasReport() public {
        DocumentRegistry.DocumentAttestation memory a = _att(docs.ISSUER_ATTEST(), 0);
        bytes memory sig = _signAtt(issuerPk, a);
        uint256 g0 = gasleft();
        docs.attest(a, sig);
        uint256 attestGas = g0 - gasleft();

        DocumentRegistry.PurchaseAck memory p = _ack(0);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(investorPk, docs.hashPurchaseAck(p));
        bytes memory ackSig = abi.encodePacked(r, s, v);
        g0 = gasleft();
        docs.acknowledge(p, ackSig);
        uint256 ackGas = g0 - gasleft();

        bytes32 d = docs.hashAttestation(a);
        g0 = gasleft();
        ECDSA.recover(d, sig);
        uint256 recoverGas = g0 - gasleft();

        emit log_named_uint("attest (issuer) gas", attestGas);
        emit log_named_uint("acknowledge gas", ackGas);
        emit log_named_uint("ECDSA.recover gas", recoverGas);
        assertLt(attestGas, 200_000);
        assertLt(ackGas, 250_000);
    }
}
