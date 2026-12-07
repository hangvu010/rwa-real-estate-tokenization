// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {IdentityRegistry} from "../src/IdentityRegistry.sol";
import {AssetFactory} from "../src/AssetFactory.sol";
import {MockUSDC} from "../src/MockUSDC.sol";
import {Marketplace} from "../src/Marketplace.sol";
import {PrimarySale} from "../src/PrimarySale.sol";
import {DocumentRegistry} from "../src/DocumentRegistry.sol";
import {RiskAnchor} from "../src/RiskAnchor.sol";
import {DividendDistributor} from "../src/DividendDistributor.sol";

/// @notice Deploys the lab stack and writes the addresses to a deployments JSON.
/// Anvil (default) -> ../deployments/local.json; Besu QBFT -> DEPLOY_OUT=../deployments/besu.json.
/// The lab accounts are the same on both chains (prefunded in besu/genesis.json).
contract Deploy is Script {
    // Anvil default mnemonic accounts 0–2
    address constant ADMIN = 0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266;
    address constant ISSUER = 0x70997970C51812dc3A010C7d01b50e0d17dc79C8;
    address constant COMPLIANCE = 0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC;

    function run() external {
        uint256 deployerKey = vm.envOr(
            "DEPLOYER_PRIVATE_KEY",
            uint256(0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80)
        );

        vm.startBroadcast(deployerKey);

        IdentityRegistry registry = new IdentityRegistry(ADMIN, COMPLIANCE);
        AssetFactory factory = new AssetFactory(ADMIN, ISSUER, address(registry));
        MockUSDC usdc = new MockUSDC();
        Marketplace market = _deployMarket(address(usdc), address(registry));
        // One PrimarySale for every property. Issuer opens a sale per asset later.
        PrimarySale sale = new PrimarySale(ADMIN, ISSUER, address(usdc));
        // EIP-712 signatures on legal documents (issuer attest, compliance review, purchase ack).
        DocumentRegistry documents = new DocumentRegistry(address(registry));
        // AML: Compliance neo hash quyết định (bỏ qua / nâng cấp / đóng băng) lên chain.
        RiskAnchor risk = new RiskAnchor(address(registry));
        // Cổ tức kiểu pull: issuer nạp mUSDC + Merkle root, nhà đầu tư tự claim bằng proof.
        DividendDistributor dividends = new DividendDistributor(address(usdc), address(registry));

        vm.stopBroadcast();

        _whitelistMarket(registry, address(market));

        string memory out = vm.envOr("DEPLOY_OUT", string("../deployments/local.json"));
        string memory rpcUrl = vm.envOr("DEPLOY_RPC_URL", string("http://127.0.0.1:8545"));
        string memory json = string.concat(
            "{\n",
            '  "chainId": ',
            vm.toString(block.chainid),
            ',\n',
            '  "rpcUrl": "',
            rpcUrl,
            '",\n',
            '  "IdentityRegistry": "',
            vm.toString(address(registry)),
            '",\n',
            '  "AssetFactory": "',
            vm.toString(address(factory)),
            '",\n',
            '  "MockUSDC": "',
            vm.toString(address(usdc)),
            '",\n',
            '  "Marketplace": "',
            vm.toString(address(market)),
            '",\n',
            '  "PrimarySale": "',
            vm.toString(address(sale)),
            '",\n',
            '  "DocumentRegistry": "',
            vm.toString(address(documents)),
            '",\n',
            '  "RiskAnchor": "',
            vm.toString(address(risk)),
            '",\n'
        );
        // Second concat: one string.concat with every entry runs out of stack slots.
        json = string.concat(
            json,
            '  "DividendDistributor": "',
            vm.toString(address(dividends)),
            '",\n',
            '  "accounts": {\n',
            '    "admin": "',
            vm.toString(ADMIN),
            '",\n',
            '    "issuer": "',
            vm.toString(ISSUER),
            '",\n',
            '    "compliance": "',
            vm.toString(COMPLIANCE),
            '"\n',
            "  }\n",
            "}\n"
        );

        vm.writeFile(out, json);
        console2.log("Wrote", out);
        console2.log("IdentityRegistry", address(registry));
        console2.log("AssetFactory", address(factory));
        console2.log("MockUSDC", address(usdc));
        console2.log("Marketplace", address(market));
        console2.log("PrimarySale", address(sale));
        console2.log("DocumentRegistry", address(documents));
        console2.log("RiskAnchor", address(risk));
        console2.log("DividendDistributor", address(dividends));
    }

    /// Secondary market with escrow; fee (bps, capped at 5 %) goes to the admin wallet by default.
    function _deployMarket(address usdc, address registry) internal returns (Marketplace) {
        uint256 feeBps = vm.envOr("MARKET_FEE_BPS", uint256(50));
        address feeRecipient = vm.envOr("MARKET_FEE_RECIPIENT", ADMIN);
        return new Marketplace(usdc, registry, ADMIN, feeRecipient, uint16(feeBps));
    }

    /// The marketplace holds listed tokens in escrow, so AssetToken's KYC check must accept it:
    /// Compliance whitelists it (domestic, never frozen).
    function _whitelistMarket(IdentityRegistry registry, address market) internal {
        uint256 complianceKey = vm.envOr(
            "COMPLIANCE_PRIVATE_KEY", uint256(0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a)
        );
        vm.startBroadcast(complianceKey);
        registry.registerInvestor(market, false);
        vm.stopBroadcast();
    }
}
