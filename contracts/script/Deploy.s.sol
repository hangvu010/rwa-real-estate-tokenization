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
import {OfferingEscrow} from "../src/OfferingEscrow.sol";
import {OrderSettlement} from "../src/OrderSettlement.sol";
import {ClaimIssuer} from "../src/onchainid/ClaimIssuer.sol";
import {ClaimTopicsRegistry} from "../src/onchainid/ClaimTopicsRegistry.sol";
import {TrustedIssuersRegistry} from "../src/onchainid/TrustedIssuersRegistry.sol";
import {ClaimIdentityRegistry} from "../src/onchainid/ClaimIdentityRegistry.sol";
import {ClaimTopics} from "../src/onchainid/ClaimTopics.sol";
import {Identity} from "../src/onchainid/Identity.sol";
import {IdentityFactory} from "../src/onchainid/IdentityFactory.sol";
import {MessageHashUtils} from "@openzeppelin/contracts/utils/cryptography/MessageHashUtils.sol";

/// @notice Deploys the lab stack and writes the addresses to a deployments JSON.
/// Anvil (default) -> ../deployments/local.json; Besu QBFT -> DEPLOY_OUT=../deployments/besu.json.
/// The lab accounts are the same on both chains (prefunded in besu/genesis.json).
contract Deploy is Script {
    ClaimIdentityRegistry internal claimRegistry;
    IdentityFactory internal identityFactory;
    address internal claimIssuer;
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

        // P0: ONCHAINID (ERC-734/735) + OfferingEscrow, triển khai song song với registry cũ.
        string memory p0Json = string.concat(_deployOnchainId(address(usdc)), _deployOrderSettlement(address(usdc)));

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
            p0Json,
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

    /// ONCHAINID suite (ClaimTopicsRegistry, TrustedIssuersRegistry, ClaimIssuer, ClaimIdentityRegistry),
    /// an AssetFactory bound to the claim registry whose only minter is OfferingEscrow, and the escrow.
    /// The ClaimIssuer's management key is COMPLIANCE, so the compliance wallet signs claims.
    /// OFFERING_NOTICE_SECONDS: NQ05 notice period (contract default 15 days); the lab uses 0 so
    /// demos can open an offering right away.
    function _deployOnchainId(address usdc) internal returns (string memory json) {
        ClaimTopicsRegistry topics = new ClaimTopicsRegistry(ADMIN);
        TrustedIssuersRegistry trusted = new TrustedIssuersRegistry(ADMIN);
        ClaimIssuer issuer = new ClaimIssuer(COMPLIANCE);
        uint256[] memory all = new uint256[](3);
        all[0] = ClaimTopics.KYC;
        all[1] = ClaimTopics.TIER;
        all[2] = ClaimTopics.RESIDENCY;
        topics.addClaimTopic(ClaimTopics.KYC);
        trusted.addTrustedIssuer(address(issuer), all);
        claimRegistry = new ClaimIdentityRegistry(ADMIN, COMPLIANCE, address(topics), address(trusted));
        identityFactory = new IdentityFactory();
        claimIssuer = address(issuer);
        AssetFactory offeringFactory = new AssetFactory(ADMIN, ISSUER, address(claimRegistry));
        address feeRecipient = vm.envOr("OFFERING_FEE_RECIPIENT", ADMIN);
        OfferingEscrow escrow = new OfferingEscrow(ADMIN, ISSUER, usdc, address(claimRegistry), feeRecipient);
        offeringFactory.setOfferingMinter(address(escrow));
        escrow.setNoticePeriod(uint64(vm.envOr("OFFERING_NOTICE_SECONDS", uint256(0))));

        json = string.concat(
            _kv("ClaimTopicsRegistry", address(topics)),
            _kv("TrustedIssuersRegistry", address(trusted)),
            _kv("ClaimIssuer", address(issuer)),
            _kv("ClaimIdentityRegistry", address(claimRegistry)),
            _kv("IdentityFactory", address(identityFactory)),
            _kv("OfferingAssetFactory", address(offeringFactory)),
            _kv("OfferingEscrow", address(escrow))
        );
        console2.log("ClaimIdentityRegistry", address(claimRegistry));
        console2.log("OfferingEscrow", address(escrow));
    }

    function _deployOrderSettlement(address usdc) internal returns (string memory) {
        address operator = vm.envOr("ORDER_SETTLEMENT_OPERATOR", ISSUER);
        address feeRecipient = vm.envOr("ORDER_SETTLEMENT_FEE_RECIPIENT", ADMIN);
        address taxWallet = vm.envOr("ORDER_SETTLEMENT_TAX_WALLET", ADMIN);
        address valuationOracle = vm.envOr("VALUATION_ORACLE", address(0));
        OrderSettlement settlement =
            new OrderSettlement(usdc, address(claimRegistry), ADMIN, operator, feeRecipient, taxWallet, valuationOracle);
        console2.log("OrderSettlement", address(settlement));
        return _kv("OrderSettlement", address(settlement));
    }

    function _kv(string memory k, address v) internal pure returns (string memory) {
        return string.concat('  "', k, '": "', vm.toString(v), '",\n');
    }

    /// Secondary market with escrow; fee (bps, capped at 5 %) goes to the admin wallet by default.
    /// TNCN tax: constructor leaves taxBps=0 (legacy test compat); production must call setTax here.
    /// Caller must be ADMIN (DEFAULT_ADMIN_ROLE) — this runs inside the deployerKey=ADMIN broadcast.
    function _deployMarket(address usdc, address registry) internal returns (Marketplace) {
        uint256 feeBps = vm.envOr("MARKET_FEE_BPS", uint256(50));
        address feeRecipient = vm.envOr("MARKET_FEE_RECIPIENT", ADMIN);
        Marketplace market = new Marketplace(usdc, registry, ADMIN, feeRecipient, uint16(feeBps));
        uint16 taxBps = uint16(vm.envOr("MARKET_TAX_BPS", uint256(market.DEFAULT_TAX_BPS())));
        address taxWallet = vm.envOr("MARKET_TAX_WALLET", ADMIN);
        market.setTax(taxBps, taxWallet);
        return market;
    }

    /// The marketplace holds listed tokens in escrow, so AssetToken's KYC check must accept it:
    /// Compliance whitelists it (domestic, never frozen).
    function _whitelistMarket(IdentityRegistry registry, address market) internal {
        uint256 complianceKey = vm.envOr(
            "COMPLIANCE_PRIVATE_KEY", uint256(0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a)
        );
        vm.startBroadcast(complianceKey);
        registry.registerInvestor(market, false);
        // Offering assets check the ONCHAINID registry: the escrow market gets an identity too.
        Identity id = Identity(identityFactory.createIdentity(market, COMPLIANCE));
        uint64 until = uint64(block.timestamp + 10 * 365 days);
        _claim(id, complianceKey, ClaimTopics.KYC, 1, until);
        _claim(id, complianceKey, ClaimTopics.TIER, 2, until);
        _claim(id, complianceKey, ClaimTopics.RESIDENCY, ClaimTopics.VIETNAM, until);
        claimRegistry.registerIdentity(market, address(id), uint16(ClaimTopics.VIETNAM));
        vm.stopBroadcast();
    }

    function _claim(Identity id, uint256 pk, uint256 topic, uint256 value, uint64 until) internal {
        bytes memory data = abi.encode(value, until);
        bytes32 h = MessageHashUtils.toEthSignedMessageHash(keccak256(abi.encode(address(id), topic, data)));
        (uint8 v, bytes32 r, bytes32 s_) = vm.sign(pk, h);
        id.addClaim(topic, 1, claimIssuer, abi.encodePacked(r, s_, v), data, "");
    }
}
