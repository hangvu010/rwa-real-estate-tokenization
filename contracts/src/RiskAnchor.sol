// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title RiskAnchor — neo hash quyết định AML lên chain
/// @notice Compliance ghi `reportHash` (keccak256 của điểm rủi ro, rule, đặc trưng, phiên bản mô hình)
/// cùng quyết định: 0 = bỏ qua, 1 = nâng cấp, 2 = đóng băng. Hợp đồng không chạy mô hình và
/// không tự đóng băng ví: AI chỉ gợi ý, người giữ COMPLIANCE_ROLE quyết định. Event
/// `DecisionAnchored` là bằng chứng chống chối bỏ, gắn với đúng ví, tài sản và cảnh báo.
/// @dev P0: also anchors the head of the backend's hash-chained state-transition log
/// (`anchorAudit`). The log is append-only, so each anchor must cover more entries than the last;
/// anyone can then check that the off-chain log still contains the anchored prefix unchanged.
contract RiskAnchor {
    IdentityRegistry public immutable identityRegistry;

    uint8 public constant DECISION_DISMISSED = 0;
    uint8 public constant DECISION_ESCALATED = 1;
    uint8 public constant DECISION_FROZEN = 2;

    event DecisionAnchored(
        bytes32 indexed reportHash,
        address indexed officer,
        address indexed account,
        address assetToken,
        uint8 decision,
        uint256 alertId
    );

    struct AuditHead {
        bytes32 head; // entry_hash of the last log row covered
        uint64 entries; // number of log rows covered (rows 1..entries)
        uint64 anchoredAt;
    }

    /// @notice Latest anchored audit-log head.
    AuditHead public latestAudit;
    uint256 public auditAnchorCount;

    event AuditHeadAnchored(bytes32 indexed head, uint256 entries, address indexed officer, uint256 indexed index);

    error NotCompliance(address account);
    error ZeroHash();
    error InvalidDecision(uint8 decision);
    error StaleAudit(uint256 entries, uint256 latestEntries);

    constructor(address identityRegistry_) {
        require(identityRegistry_ != address(0), "registry=0");
        identityRegistry = IdentityRegistry(identityRegistry_);
    }

    function anchor(bytes32 reportHash, address account, address assetToken, uint8 decision, uint256 alertId)
        external
    {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        if (reportHash == bytes32(0)) revert ZeroHash();
        if (decision > DECISION_FROZEN) revert InvalidDecision(decision);
        emit DecisionAnchored(reportHash, msg.sender, account, assetToken, decision, alertId);
    }

    /// @notice Compliance anchors the head of the off-chain state-transition audit log.
    function anchorAudit(bytes32 head, uint256 entries) external {
        if (!identityRegistry.isCompliance(msg.sender)) revert NotCompliance(msg.sender);
        if (head == bytes32(0)) revert ZeroHash();
        uint256 latest = latestAudit.entries;
        if (entries <= latest || entries > type(uint64).max) revert StaleAudit(entries, latest);
        latestAudit = AuditHead(head, uint64(entries), uint64(block.timestamp));
        emit AuditHeadAnchored(head, entries, msg.sender, auditAnchorCount);
        auditAnchorCount += 1;
    }
}
