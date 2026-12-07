// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {Identity} from "../src/onchainid/Identity.sol";
import {ClaimIdentityRegistry} from "../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";

/// @notice Chuyển ví từ IdentityRegistry cũ (whitelist + cờ nước ngoài) sang ONCHAINID.
/// Mỗi ví đã KYC được tạo một Identity (ví = management key, Compliance = claim agent) với
/// 3 claim do ClaimIssuer của nền tảng ký: KYC, TIER = 1 (bậc cơ bản; registry cũ không có bậc),
/// RESIDENCY = 704 (VN) hoặc 0 (nước ngoài, chưa rõ quốc gia - Compliance cập nhật khi tái KYC).
/// Chạy lại an toàn: ví đã có trong registry mới hoặc chưa KYC ở registry cũ được bỏ qua.
///
/// Env: LEGACY_REGISTRY, CLAIM_REGISTRY, CLAIM_ISSUER, MIGRATE_WALLETS (danh sách, phân tách dấu phẩy),
/// COMPLIANCE_PRIVATE_KEY (khóa ký claim, phải là key purpose 3 của ClaimIssuer), CLAIM_VALID_DAYS (mặc định 365).
contract MigrateIdentity is Script {
    uint16 internal constant FOREIGN_UNKNOWN = 0;

    function run() external {
        IdentityRegistry legacy = IdentityRegistry(vm.envAddress("LEGACY_REGISTRY"));
        ClaimIdentityRegistry reg = ClaimIdentityRegistry(vm.envAddress("CLAIM_REGISTRY"));
        address issuer = vm.envAddress("CLAIM_ISSUER");
        address[] memory wallets = vm.envAddress("MIGRATE_WALLETS", ",");
        uint256 pk = vm.envUint("COMPLIANCE_PRIVATE_KEY");
        uint256 days_ = vm.envOr("CLAIM_VALID_DAYS", uint256(365));
        uint256 n = migrate(legacy, reg, issuer, wallets, pk, uint64(block.timestamp + days_ * 1 days));
        console2.log("Migrated wallets", n);
    }

    function migrate(
        IdentityRegistry legacy,
        ClaimIdentityRegistry reg,
        address issuer,
        address[] memory wallets,
        uint256 compliancePk,
        uint64 validUntil
    ) public returns (uint256 migrated) {
        address compliance = vm.addr(compliancePk);
        for (uint256 i; i < wallets.length; ++i) {
            address w = wallets[i];
            if (!legacy.isVerified(w) || reg.contains(w)) continue;
            uint16 country = legacy.isForeign(w) ? FOREIGN_UNKNOWN : uint16(ClaimTopics.VIETNAM);
            vm.startBroadcast(compliancePk);
            Identity id = new Identity(w, compliance);
            _claim(id, issuer, compliancePk, ClaimTopics.KYC, 1, validUntil);
            _claim(id, issuer, compliancePk, ClaimTopics.TIER, 1, validUntil);
            _claim(id, issuer, compliancePk, ClaimTopics.RESIDENCY, country, validUntil);
            reg.registerIdentity(w, address(id), country);
            vm.stopBroadcast();
            ++migrated;
        }
    }

    function _claim(Identity id, address issuer, uint256 pk, uint256 topic, uint256 value, uint64 validUntil) internal {
        bytes memory data = abi.encode(value, validUntil);
        bytes32 h = MessageHashUtils.toEthSignedMessageHash(keccak256(abi.encode(address(id), topic, data)));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, h);
        id.addClaim(topic, 1, issuer, abi.encodePacked(r, s, v), data, "");
    }
}
