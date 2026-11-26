// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IdentityRegistry} from "./IdentityRegistry.sol";

/// @title RiskAnchor — neo hash quyết định AML lên chain
/// @notice Compliance ghi `reportHash` (keccak256 của điểm rủi ro, rule, đặc trưng, phiên bản mô hình)
/// cùng quyết định: 0 = bỏ qua, 1 = nâng cấp, 2 = đóng băng. Hợp đồng không chạy mô hình và
/// không tự đóng băng ví: AI chỉ gợi ý, người giữ COMPLIANCE_ROLE quyết định. Event
/// `DecisionAnchored` là bằng chứng chống chối bỏ, gắn với đúng ví, tài sản và cảnh báo.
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

    error NotCompliance(address account);
    error ZeroHash();
    error InvalidDecision(uint8 decision);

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
}
