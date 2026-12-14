// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";
import {RedemptionVault} from "../src/RedemptionVault.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {ClaimIdentityRegistry} from "../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";
import {Identity} from "../src/onchainid/Identity.sol";
import {IdentityFactory} from "../src/onchainid/IdentityFactory.sol";

/// @notice Deploys RedemptionVault next to an existing MockUSDC, and optionally registers it
/// in IdentityRegistry / ClaimIdentityRegistry so buyback tenders can escrow tokens into the vault.
/// Per-asset admins must still grant AssetToken.BURNER_ROLE to the vault and registerPropertyRecord.
contract DeployRedemptionVault is Script {
    address constant LOCAL_ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant LOCAL_COMPLIANCE = 0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC;
    uint256 constant LOCAL_COMPLIANCE_KEY = 0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a;

    function run() external {
        bool local = block.chainid == 31337 || block.chainid == 2026;
        uint256 deployerKey = local
            ? vm.envOr(
                "DEPLOYER_PRIVATE_KEY",
                uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
            )
            : vm.envUint("DEPLOYER_PRIVATE_KEY");
        address usdc = vm.envAddress("MOCK_USDC");
        address admin = local ? vm.envOr("REDEMPTION_VAULT_ADMIN", LOCAL_ADMIN) : vm.envAddress("REDEMPTION_VAULT_ADMIN");

        vm.startBroadcast(deployerKey);
        RedemptionVault vault = new RedemptionVault(usdc, admin);
        vm.stopBroadcast();

        _whitelistVault(address(vault), local);

        string memory out = vm.envOr("REDEMPTION_VAULT_OUT", string(""));
        if (bytes(out).length > 0) {
            vm.writeFile(out, vm.toString(address(vault)));
        }
        console2.log("RedemptionVault", address(vault));
    }

    function _whitelistVault(address vault, bool local) internal {
        address legacyReg = vm.envOr("IDENTITY_REGISTRY", address(0));
        address claimReg = vm.envOr("CLAIM_IDENTITY_REGISTRY", address(0));
        address idFactory = vm.envOr("IDENTITY_FACTORY", address(0));
        address claimIssuer = vm.envOr("CLAIM_ISSUER", address(0));
        if (legacyReg == address(0) && claimReg == address(0)) return;

        uint256 complianceKey = local
            ? vm.envOr("COMPLIANCE_PRIVATE_KEY", LOCAL_COMPLIANCE_KEY)
            : vm.envUint("COMPLIANCE_PRIVATE_KEY");
        address compliance = vm.addr(complianceKey);

        vm.startBroadcast(complianceKey);
        if (legacyReg != address(0)) {
            IdentityRegistry reg = IdentityRegistry(legacyReg);
            if (!reg.isVerified(vault)) {
                reg.registerInvestor(vault, false);
            }
        }
        if (claimReg != address(0) && idFactory != address(0) && claimIssuer != address(0)) {
            ClaimIdentityRegistry creg = ClaimIdentityRegistry(claimReg);
            if (!creg.isVerified(vault)) {
                Identity id = Identity(IdentityFactory(idFactory).createIdentity(vault, compliance));
                uint64 until = uint64(block.timestamp + 10 * 365 days);
                _claim(id, complianceKey, claimIssuer, ClaimTopics.KYC, 1, until);
                _claim(id, complianceKey, claimIssuer, ClaimTopics.TIER, 2, until);
                _claim(id, complianceKey, claimIssuer, ClaimTopics.RESIDENCY, ClaimTopics.VIETNAM, until);
                creg.registerIdentity(vault, address(id), uint16(ClaimTopics.VIETNAM));
            }
        }
        vm.stopBroadcast();
    }

    function _claim(
        Identity id,
        uint256 pk,
        address claimIssuer,
        uint256 topic,
        uint256 value,
        uint64 until
    ) internal {
        bytes memory data = abi.encode(value, until);
        bytes32 h = MessageHashUtils.toEthSignedMessageHash(keccak256(abi.encode(address(id), topic, data)));
        (uint8 v, bytes32 r, bytes32 s_) = vm.sign(pk, h);
        id.addClaim(topic, 1, claimIssuer, abi.encodePacked(r, s_, v), data, "");
    }
}
