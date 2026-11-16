# Contracts (Foundry)

```bash
forge test -vv
forge script script/Deploy.s.sol:Deploy --rpc-url http://127.0.0.1:8545 --broadcast
```

Writes `../deployments/local.json`. Lab keys: Anvil default mnemonic accounts 0–2 for admin/issuer/compliance.

`Marketplace` and `PrimarySale` settle by allowance (`transferFrom` seller → buyer, MockUSDC the other way) in one transaction. Escrow would require the contract address itself to pass `AssetToken` KYC. `pricePerToken` is mUSDC raw units (6 decimals) per 1 whole asset token (1e18). `AssetToken.metadataHash` is the sha256 of the metadata bytes at `metadataURI`.
