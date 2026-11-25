// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {Nonces} from "@openzeppelin/contracts/utils/Nonces.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title DocumentRegistry — chữ ký EIP-712 trên hồ sơ pháp lý của tài sản
/// @notice Lưu bằng chứng "ai đã ký tài liệu nào" cho từng AssetToken:
/// - DocumentAttestation: Issuer (giữ ISSUER_ROLE trên chính AssetToken đó) xác nhận hồ sơ gốc,
///   Compliance (COMPLIANCE_ROLE trong IdentityRegistry) ký duyệt lại cùng tệp.
/// - PurchaseAck: nhà đầu tư đã KYC xác nhận đã đọc hồ sơ trước khi mua sơ cấp.
/// Hợp đồng không dùng msg.sender: chữ ký là quyền hạn, nên bất kỳ ai (relayer) cũng có thể
/// nộp giao dịch. Chống phát lại bằng nonce theo người ký (OZ Nonces) + deadline + domain
/// EIP-712 (chainId, địa chỉ hợp đồng). ECDSA.recover của OZ từ chối chữ ký có s ở nửa trên
/// (malleability) và chữ ký sai độ dài.
/// `documentHash` là SHA-256 của đúng các byte tệp trên IPFS (cùng giá trị trong metadata JSON).
contract DocumentRegistry is EIP712, Nonces {
    bytes32 public constant ISSUER_ROLE = keccak256("ISSUER_ROLE");

    bytes32 public constant ISSUER_ATTEST = keccak256("ISSUER_ATTEST");
    bytes32 public constant COMPLIANCE_REVIEW = keccak256("COMPLIANCE_REVIEW");

    bytes32 public constant DOCUMENT_ATTESTATION_TYPEHASH = keccak256(
        "DocumentAttestation(address assetToken,bytes32 documentHash,string cid,bytes32 docType,bytes32 purpose,uint256 nonce,uint256 deadline)"
    );
    bytes32 public constant PURCHASE_ACK_TYPEHASH = keccak256(
        "PurchaseAck(address assetToken,bytes32 documentHash,string cid,uint256 amount,uint256 pricePerToken,uint256 nonce,uint256 deadline)"
    );

    struct DocumentAttestation {
        address assetToken;
        bytes32 documentHash;
        string cid;
        bytes32 docType;
        bytes32 purpose;
        uint256 nonce;
        uint256 deadline;
    }

    struct PurchaseAck {
        address assetToken;
        bytes32 documentHash;
        string cid;
        uint256 amount;
        uint256 pricePerToken;
        uint256 nonce;
        uint256 deadline;
    }

    struct Attestation {
        address signer;
        uint64 signedAt;
        bytes32 docType;
    }

    struct AckRecord {
        address buyer;
        address assetToken;
        bytes32 documentHash;
        uint256 amount;
        uint256 pricePerToken;
        uint64 signedAt;
    }

    IdentityRegistry public immutable identityRegistry;

    /// assetToken => documentHash => purpose => attestation
    mapping(address => mapping(bytes32 => mapping(bytes32 => Attestation))) private _attestations;
    /// EIP-712 digest of a PurchaseAck => record
    mapping(bytes32 => AckRecord) private _acks;

    event DocumentAttested(
        address indexed assetToken,
        bytes32 indexed documentHash,
        bytes32 indexed purpose,
        address signer,
        bytes32 docType,
        string cid,
        bytes32 digest
    );
    event PurchaseAcknowledged(
        address indexed assetToken,
        address indexed buyer,
        bytes32 indexed documentHash,
        uint256 amount,
        uint256 pricePerToken,
        bytes32 digest
    );

    error SignatureExpired(uint256 deadline);
    error InvalidPurpose(bytes32 purpose);
    error EmptyDocumentHash();
    error NotIssuer(address signer, address assetToken);
    error NotCompliance(address signer);
    error NotVerified(address signer);
    error ZeroAmount();

    constructor(address identityRegistry_) EIP712("TTCS-RWA-DocumentRegistry", "1") {
        require(identityRegistry_ != address(0), "registry=0");
        identityRegistry = IdentityRegistry(identityRegistry_);
    }

    // ---------------------------------------------------------------- hashing

    function hashAttestation(DocumentAttestation calldata a) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(
                abi.encode(
                    DOCUMENT_ATTESTATION_TYPEHASH,
                    a.assetToken,
                    a.documentHash,
                    keccak256(bytes(a.cid)),
                    a.docType,
                    a.purpose,
                    a.nonce,
                    a.deadline
                )
            )
        );
    }

    function hashPurchaseAck(PurchaseAck calldata p) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(
                abi.encode(
                    PURCHASE_ACK_TYPEHASH,
                    p.assetToken,
                    p.documentHash,
                    keccak256(bytes(p.cid)),
                    p.amount,
                    p.pricePerToken,
                    p.nonce,
                    p.deadline
                )
            )
        );
    }

    /// @notice keccak256(0x19 0x01 ‖ domainSeparator ‖ hashStruct) — exposed for the report/demo.
    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }

    // ---------------------------------------------------------------- writes

    function attest(DocumentAttestation calldata a, bytes calldata signature) external returns (address signer) {
        if (block.timestamp > a.deadline) revert SignatureExpired(a.deadline);
        if (a.documentHash == bytes32(0)) revert EmptyDocumentHash();
        bytes32 digest = hashAttestation(a);
        signer = ECDSA.recoverCalldata(digest, signature);

        if (a.purpose == ISSUER_ATTEST) {
            if (!IAccessControl(a.assetToken).hasRole(ISSUER_ROLE, signer)) revert NotIssuer(signer, a.assetToken);
        } else if (a.purpose == COMPLIANCE_REVIEW) {
            if (!identityRegistry.isCompliance(signer)) revert NotCompliance(signer);
        } else {
            revert InvalidPurpose(a.purpose);
        }
        _useCheckedNonce(signer, a.nonce);

        _attestations[a.assetToken][a.documentHash][a.purpose] =
            Attestation({signer: signer, signedAt: uint64(block.timestamp), docType: a.docType});
        emit DocumentAttested(a.assetToken, a.documentHash, a.purpose, signer, a.docType, a.cid, digest);
    }

    function acknowledge(PurchaseAck calldata p, bytes calldata signature) external returns (address buyer) {
        if (block.timestamp > p.deadline) revert SignatureExpired(p.deadline);
        if (p.documentHash == bytes32(0)) revert EmptyDocumentHash();
        if (p.amount == 0) revert ZeroAmount();
        bytes32 digest = hashPurchaseAck(p);
        buyer = ECDSA.recoverCalldata(digest, signature);
        if (!identityRegistry.isVerified(buyer)) revert NotVerified(buyer);
        _useCheckedNonce(buyer, p.nonce);

        _acks[digest] = AckRecord({
            buyer: buyer,
            assetToken: p.assetToken,
            documentHash: p.documentHash,
            amount: p.amount,
            pricePerToken: p.pricePerToken,
            signedAt: uint64(block.timestamp)
        });
        emit PurchaseAcknowledged(p.assetToken, buyer, p.documentHash, p.amount, p.pricePerToken, digest);
    }

    // ---------------------------------------------------------------- views

    function attestationOf(address assetToken, bytes32 documentHash, bytes32 purpose)
        external
        view
        returns (address signer, uint64 signedAt, bytes32 docType)
    {
        Attestation memory a = _attestations[assetToken][documentHash][purpose];
        return (a.signer, a.signedAt, a.docType);
    }

    /// @notice Issuer and Compliance have both signed this exact document of this asset.
    function isFullyAttested(address assetToken, bytes32 documentHash) external view returns (bool) {
        return _attestations[assetToken][documentHash][ISSUER_ATTEST].signer != address(0)
            && _attestations[assetToken][documentHash][COMPLIANCE_REVIEW].signer != address(0);
    }

    function ackOf(bytes32 digest) external view returns (AckRecord memory) {
        return _acks[digest];
    }
}
