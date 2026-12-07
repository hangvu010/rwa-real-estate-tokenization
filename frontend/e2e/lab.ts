/** Direct lab API calls for test setup done by staff roles (their keys stay on the backend). */
import { Contract, JsonRpcProvider, Wallet } from "ethers";

export const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8000";
export const TOKEN = BigInt(10) ** BigInt(18);
export const USDC = BigInt(10) ** BigInt(6);

export async function api<T = Record<string, unknown>>(method: string, path: string, token?: string, body?: unknown): Promise<T> {
  const res = await fetch(API_URL + path, {
    method,
    headers: {
      ...(body !== undefined ? { "content-type": "application/json" } : {}),
      ...(token ? { authorization: `Bearer ${token}` } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`${method} ${path} -> ${res.status} ${text}`);
  return (text ? JSON.parse(text) : {}) as T;
}

export async function login(username: string, password = "lab"): Promise<string> {
  return (await api<{ access_token: string }>("POST", "/auth/login", undefined, { username, password })).access_token;
}

/** Public Anvil issuer key (lab only). The free-mint API is gone: P0 assets are issued through
 * OfferingEscrow; legacy assets used by the PrimarySale flow get fixture supply on chain here. */
const LAB_ISSUER_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d";

export async function mintLegacy(tokenAddress: string, to: string, amount: bigint) {
  const health = await api<{ rpc?: string }>("GET", "/health");
  const provider = new JsonRpcProvider(process.env.E2E_RPC_URL ?? health.rpc ?? "http://127.0.0.1:8545");
  const token = new Contract(tokenAddress, ["function mint(address to, uint256 amount)"], new Wallet(LAB_ISSUER_KEY, provider));
  await (await token.mint(to, amount)).wait();
}

/** Issuer creates a legacy asset, gets fixture supply, the deed signed (issuer + compliance) and opens a sale. */
export async function openSaleAsset(title: string, symbol: string, supply = 1000, price = 50) {
  const issuer = await login("issuer");
  const compliance = await login("compliance");
  const accounts = await api<{ username: string; id: number; address: string }[]>("GET", "/auth/accounts");
  const iss = accounts.find((a) => a.username === "issuer")!;
  await api("POST", `/kyc/whitelist/${iss.id}?foreign=false`, compliance);
  const asset = await api<{ id: number; token_address: string }>("POST", "/assets", issuer, {
    title,
    subtype: "apartment",
    location: "E2E Playwright, TP.HCM",
    description: "Tài sản tạo bởi bộ test giao diện",
    symbol,
    area_m2: 60,
    legal_status: "So hong rieng",
  });
  const raw = (BigInt(supply) * TOKEN).toString();
  await mintLegacy(asset.token_address, iss.address, BigInt(raw));
  const deed = await api<{ document: { cid: string } }>("POST", `/assets/${asset.id}/documents/deed`, issuer);
  await api("POST", `/assets/${asset.id}/documents/${deed.document.cid}/sign`, issuer, { purpose: "issuer_attest" });
  await api("POST", `/assets/${asset.id}/documents/${deed.document.cid}/sign`, compliance, { purpose: "compliance_review" });
  await api("POST", "/sales", issuer, { asset_id: asset.id, amount: raw, price_per_token: (BigInt(price) * USDC).toString() });
  return asset.id;
}

export async function merkleDividend(assetId: number, totalUsdc: number, label: string) {
  const issuer = await login("issuer");
  await api("POST", "/usdc/faucet", issuer, { amount: (BigInt(totalUsdc) * USDC).toString() });
  return api<{ id: number }>("POST", "/dividends/merkle", issuer, {
    asset_id: assetId,
    total_amount: (BigInt(totalUsdc) * USDC).toString(),
    period_label: label,
    claim_days: 30,
  });
}

export async function accounts() {
  return api<{ username: string; id: number; address: string }[]>("GET", "/auth/accounts");
}

/** Compliance KYC through the API (tier 1 or 2), for staff-side setup that is not under test. */
export async function whitelist(username: string, foreign = false, tier = 1) {
  const compliance = await login("compliance");
  const a = (await accounts()).find((x) => x.username === username)!;
  await api("POST", `/kyc/whitelist/${a.id}?foreign=${foreign}&tier=${tier}`, compliance);
}

const CHECKLIST = ["original_certificate", "owner_matches", "land_use_plan", "no_dispute", "no_mortgage", "tax_obligations"];

/** Compliance + Admin review of a submitted dossier (the issuer wizard itself is tested through the UI). */
export async function approveDossier(dossierId: number, valuationUsdc: number) {
  const compliance = await login("compliance");
  const admin = await login("admin");
  const path = `/workflow/dossiers/${dossierId}`;
  await api("POST", `${path}/transitions`, compliance, { to: "legal_review" });
  await api("PUT", `${path}/legal-review`, compliance, {
    legal_checklist: Object.fromEntries(CHECKLIST.map((k) => [k, { passed: true }])),
    valuation_raw: (BigInt(valuationUsdc) * USDC).toString(),
    valuation_valid_until: new Date(Date.now() + 90 * 86400_000).toISOString().slice(0, 19),
    spv_status: "registered",
  });
  await api("POST", `${path}/transitions`, compliance, { to: "listing_review" });
  await api("POST", `${path}/transitions`, admin, { to: "approved" });
}

/** Current lab chain time in ms. After advanceChain it runs ahead of the wall clock, so on-chain dates are set from this. */
export async function chainNowMs(): Promise<number> {
  const health = await api<{ rpc?: string }>("GET", "/health");
  const provider = new JsonRpcProvider(process.env.E2E_RPC_URL ?? health.rpc ?? "http://127.0.0.1:8545");
  const block = await provider.getBlock("latest");
  return Math.max(Date.now(), Number(block!.timestamp) * 1000);
}

/** Move the lab chain clock forward (Anvil only) so a scheduled offering opens without waiting. */
export async function advanceChain(seconds: number) {
  const health = await api<{ rpc?: string }>("GET", "/health");
  const provider = new JsonRpcProvider(process.env.E2E_RPC_URL ?? health.rpc ?? "http://127.0.0.1:8545");
  await provider.send("evm_increaseTime", [seconds]);
  await provider.send("evm_mine", []);
}
