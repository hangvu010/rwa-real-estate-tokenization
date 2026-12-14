/** Direct lab API calls for test setup done by staff roles (their keys stay on the backend). */
import { Contract, JsonRpcProvider, Wallet, keccak256, toUtf8Bytes } from "ethers";

export const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8000";
export const TOKEN = BigInt(10) ** BigInt(18);
export const USDC = BigInt(10) ** BigInt(6);

function safeJsonParse(text: string): unknown {
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { raw: text };
  }
}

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
  return safeJsonParse(text) as T;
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
  await api("POST", "/usdc/faucet", issuer, { amount: (BigInt(totalUsdc + 2_000) * USDC).toString() });
  try {
    return await api<{ id: number }>("POST", "/dividends/merkle", issuer, {
      asset_id: assetId,
      total_amount: (BigInt(totalUsdc) * USDC).toString(),
      period_label: label,
      claim_days: 30,
    });
  } catch (err) {
    if (!/period_report_required/.test(String(err))) throw err;
  }

  // P2-06: dossier-based assets require an approved period report before Merkle distribution.
  const existingReports = await api<{ period: string }[]>(
    "GET",
    `/operations/assets/${assetId}/period-reports`,
    issuer,
  ).catch(() => []);
  const usedPeriods = new Set(existingReports.map((r) => r.period));
  let period = "2026-12";
  outer: for (let yr = 2026; yr <= 2030; yr++) {
    for (let mo = 12; mo >= 1; mo--) {
      const candidate = `${yr}-${String(mo).padStart(2, "0")}`;
      if (!usedPeriods.has(candidate)) {
        period = candidate;
        break outer;
      }
    }
  }
  const desiredRaw = BigInt(totalUsdc) * USDC;
  const reserves = await api<{ vacancy_bps: number; maintenance_bps: number }>(
    "GET",
    `/operations/assets/${assetId}/reserves`,
    issuer,
  ).catch(() => ({ vacancy_bps: 300, maintenance_bps: 100 }));
  const totalReserveBps = reserves.vacancy_bps + reserves.maintenance_bps;
  const netBps = BigInt(Math.max(1, 10_000 - totalReserveBps));
  const grossRaw = (desiredRaw * BigInt(10_000) + netBps - BigInt(1)) / netBps;
  const pm = await login("property_manager");
  const auditor = await login("auditor");
  await api("POST", `/operations/assets/${assetId}/ledger`, pm, {
    period,
    kind: "income",
    category: "rent",
    amount_raw: grossRaw.toString(),
    doc_sha256: hex64(`merkle-${assetId}-${label}-${period}`),
    note: label,
  });
  const report = await api<{ id: number; distributable_raw: string }>(
    "POST",
    `/operations/assets/${assetId}/period-reports`,
    issuer,
    { period },
  );
  const prep = await api<{
    typed_data: {
      domain: Record<string, unknown>;
      types: Record<string, { name: string; type: string }[]>;
      message: Record<string, unknown>;
    };
  }>("GET", `/operations/period-reports/${report.id}/typed-data`, issuer);
  const types = { ...prep.typed_data.types };
  delete types.EIP712Domain;
  const issuerSig = await new Wallet(LAB_KEYS.issuer).signTypedData(
    prep.typed_data.domain,
    types,
    prep.typed_data.message,
  );
  await api("POST", `/operations/period-reports/${report.id}/sign`, issuer, { signature: issuerSig });
  const auditorSig = await new Wallet(LAB_KEYS.auditor).signTypedData(
    prep.typed_data.domain,
    types,
    prep.typed_data.message,
  );
  await api("POST", `/operations/period-reports/${report.id}/sign`, auditor, { signature: auditorSig });
  return apiWithWallet<{ id: number }>("POST", "/dividends/merkle", issuer, LAB_KEYS.issuer, {
    asset_id: assetId,
    total_amount: desiredRaw.toString(),
    period_label: label,
    period_report_id: report.id,
    claim_days: 30,
    tax_bps: 0,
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

async function rpcProvider(): Promise<JsonRpcProvider> {
  const health = await api<{ rpc?: string }>("GET", "/health");
  return new JsonRpcProvider(process.env.E2E_RPC_URL ?? health.rpc ?? "http://127.0.0.1:8545");
}

/** Pure Anvil block timestamp in seconds (not wall clock). */
export async function chainTimestamp(): Promise<number> {
  const provider = await rpcProvider();
  const block = await provider.getBlock("latest");
  return Number(block!.timestamp);
}

/** Current lab chain time in ms. After advanceChain it runs ahead of the wall clock, so on-chain dates are set from this. */
export async function chainNowMs(): Promise<number> {
  return Math.max(Date.now(), (await chainTimestamp()) * 1000);
}

/** Move the lab chain clock forward (Anvil only) so a scheduled offering opens without waiting. */
export async function advanceChain(seconds: number) {
  const provider = await rpcProvider();
  await provider.send("evm_increaseTime", [seconds]);
  await provider.send("evm_mine", []);
}

/** Advance Anvil until `unixSeconds` is in the past (plus a small buffer). */
export async function advanceChainTo(unixSeconds: number, bufferSec = 30) {
  const now = await chainTimestamp();
  const delta = unixSeconds + bufferSec - now;
  if (delta > 0) await advanceChain(delta);
}

/** Anvil / lab private keys used by seed helpers and wallet_action signing (never custodial on the server). */
export const LAB_KEYS = {
  issuer: "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d",
  investorA: "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6",
  investorB: "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a",
  /** Matches backend/seed.py `_app_role_lab_accounts` (`Web3.keccak(text=...)`). */
  auditor: keccak256(toUtf8Bytes("dia-so-lab-auditor")),
  propertyManager: keccak256(toUtf8Bytes("dia-so-lab-property-manager")),
} as const;

export type WalletActionDetail = {
  code: "wallet_action_required";
  kind: "tx" | "typed_data";
  tx?: { from: string; to: string; data: string; value?: string; gas?: string; gasPrice?: string; maxFeePerGas?: string; maxPriorityFeePerGas?: string };
  action_id?: string | null;
  signer?: string;
  typed_data?: {
    domain: Record<string, unknown>;
    types: Record<string, { name: string; type: string }[]>;
    message: Record<string, unknown>;
  };
  deadline?: number;
};

/**
 * Like `api`, but completes HTTP 409 wallet_action_required by signing with `privateKey`
 * (browser-wallet path used when LAB_CUSTODIAL_SIGNING=false).
 */
export async function apiWithWallet<T = Record<string, unknown>>(
  method: string,
  path: string,
  token: string,
  privateKey: string,
  body?: unknown,
): Promise<T> {
  const provider = new JsonRpcProvider(
    process.env.E2E_RPC_URL ?? (await api<{ rpc?: string }>("GET", "/health")).rpc ?? "http://127.0.0.1:8545",
  );
  const wallet = new Wallet(privateKey, provider);
  const txHashes: string[] = [];
  let signatureHdr: string | undefined;
  let deadlineHdr: string | undefined;

  try {
    for (let step = 0; step < 6; step++) {
      const res = await fetch(API_URL + path, {
        method,
        headers: {
          ...(body !== undefined ? { "content-type": "application/json" } : {}),
          authorization: `Bearer ${token}`,
          ...(txHashes.length ? { "X-Wallet-Tx": txHashes.join(",") } : {}),
          ...(signatureHdr ? { "X-Wallet-Signature": signatureHdr } : {}),
          ...(deadlineHdr ? { "X-Wallet-Deadline": deadlineHdr } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      const text = await res.text();
      const parsed = safeJsonParse(text);
      if (res.ok) return parsed as T;
      if (res.status !== 409) throw new Error(`${method} ${path} -> ${res.status} ${text}`);
      const detail = (parsed as { detail?: WalletActionDetail })?.detail;
      if (!detail || detail.code !== "wallet_action_required") {
        throw new Error(`${method} ${path} -> 409 ${text}`);
      }
      if (detail.kind === "typed_data" && detail.typed_data) {
        const types = { ...detail.typed_data.types };
        delete types.EIP712Domain;
        signatureHdr = await wallet.signTypedData(detail.typed_data.domain, types, detail.typed_data.message);
        deadlineHdr = String(detail.deadline ?? "");
        continue;
      }
      if (detail.kind === "tx" && detail.tx) {
        const tx = detail.tx;
        if (tx.from && tx.from.toLowerCase() !== wallet.address.toLowerCase()) {
          throw new Error(`wallet ${wallet.address} cannot sign for ${tx.from}`);
        }
        let nonce = await provider.getTransactionCount(wallet.address, "pending");
        let sent: Awaited<ReturnType<typeof wallet.sendTransaction>> | undefined;
        for (let attempt = 0; attempt < 3; attempt++) {
          try {
            sent = await wallet.sendTransaction({
              to: tx.to,
              data: tx.data,
              value: tx.value ?? "0x0",
              nonce,
              gasLimit: tx.gas,
              gasPrice: tx.gasPrice,
              maxFeePerGas: tx.maxFeePerGas,
              maxPriorityFeePerGas: tx.maxPriorityFeePerGas,
            });
            break;
          } catch (err) {
            const msg = String(err);
            if ((msg.includes("NONCE_EXPIRED") || msg.includes("nonce too low")) && attempt < 2) {
              const latest = await provider.getTransactionCount(wallet.address, "pending");
              nonce = Math.max(latest, nonce + 1);
              continue;
            }
            throw err;
          }
        }
        if (!sent) throw new Error("failed to send transaction");
        await sent.wait();
        if (detail.action_id) {
          return apiWithWallet("POST", `/wallet/actions/${detail.action_id}/confirm`, token, privateKey, {
            tx_hash: sent.hash,
          });
        }
        txHashes.push(sent.hash);
        continue;
      }
      throw new Error(`unsupported wallet_action: ${text}`);
    }
    throw new Error(`${method} ${path}: too many wallet steps`);
  } finally {
    provider.destroy();
  }
}

function hex64(seed: string): string {
  return keccak256(toUtf8Bytes(seed)).slice(2);
}

export type SettledAsset = {
  dossierId: number;
  assetId: number;
  offeringId: number;
  tokenAddress: string;
  title: string;
  symbol: string;
  supply: number;
  valuationUsdc: number;
  foreignOnly: boolean;
};

/**
 * Staff-side OfferingEscrow happy path for secondary-flow e2e fixtures.
 * Investors subscribe via apiWithWallet (non-custodial lab).
 */
/**
 * Lab seed helper: record a fresh, unflagged appraisal on ValuationOracle for a tokenized asset
 * (AI estimate -> lab appraiser signs the AI value -> relay). Without it the governance sale guard
 * (requireFreshAppraisal) makes every sell_asset motion fail at execute with NoFreshAppraisal.
 */
export async function seedFreshAppraisal(assetId: number): Promise<void> {
  const issuer = await login("issuer");
  const detail = await api<{ oracle: unknown; onchain: { fresh: boolean; flagged: boolean } | null }>(
    "GET",
    `/valuation/assets/${assetId}`,
    issuer,
  );
  if (!detail.oracle) return; // no oracle deployed: no sale guard
  if (detail.onchain?.fresh && !detail.onchain.flagged) return;
  const ai = await api<{ id: number; estimate_usdc: string }>("POST", "/valuation/estimate", issuer, {
    asset_id: assetId,
    inputs: {
      property_type: "apartment",
      province: "Hồ Chí Minh",
      district: "Quận 7",
      area_m2: 75,
      bedrooms: 2,
      legal_status: "so_do_hong",
    },
  });
  await api("POST", "/valuation/appraisals/sign", issuer, {
    asset_id: assetId,
    ai_valuation_id: ai.id,
    appraiser_index: 0,
    value_usdc: ai.estimate_usdc,
    valid_days: 90,
    note: "E2E lab seed appraisal",
  });
  const relayed = await api<{ onchain: { fresh: boolean; flagged: boolean } | null }>(
    "POST",
    `/valuation/assets/${assetId}/relay`,
    issuer,
    {},
  );
  if (!relayed.onchain?.fresh || relayed.onchain.flagged) {
    throw new Error(`seedFreshAppraisal: asset ${assetId} has no fresh unflagged appraisal after relay`);
  }
}

export async function seedSettledOffering(opts: {
  stamp: string;
  supply?: number;
  softCap?: number;
  hardCap?: number;
  foreignOnly?: boolean;
  buyA?: number;
  buyB?: number;
  priceUsdc?: number;
  /** When false, stop after schedule+open (no subscribe/finalize). Default true. */
  settle?: boolean;
  /** Record a fresh oracle appraisal after tokenization (default true). */
  appraisal?: boolean;
}): Promise<SettledAsset> {
  const supply = opts.supply ?? 40;
  const soft = opts.softCap ?? supply;
  const hard = opts.hardCap ?? supply;
  const priceUsdc = opts.priceUsdc ?? 50;
  const foreignOnly = opts.foreignOnly ?? false;
  const doSettle = opts.settle !== false;
  const buyA = opts.buyA ?? (doSettle ? Math.min(soft, Math.floor(hard / 2) || hard) : 0);
  const buyB = opts.buyB ?? (doSettle ? hard - buyA : 0);
  const title = `E2E Full ${opts.stamp}`;
  const symbol = `F${opts.stamp.slice(-4).toUpperCase()}`.slice(0, 11);
  const valuationUsdc = supply * priceUsdc;

  await whitelist("issuer", false, 2);
  if (!foreignOnly) {
    await whitelist("investorA", false, 2);
    await whitelist("investorB", false, 2);
  }

  const issuer = await login("issuer");
  const compliance = await login("compliance");
  const admin = await login("admin");
  const invA = await login("investorA");
  const invB = await login("investorB");
  const accountsList = await accounts();
  const issuerAddr = accountsList.find((a) => a.username === "issuer")!.address;

  const dossier = await api<{ id: number }>("POST", "/workflow/dossiers", issuer, {
    title,
    subtype: "apartment",
    address: `E2E ${opts.stamp}, TP.HCM`,
    area_m2: 72,
    certificate_no: `CS-${opts.stamp}`,
    certificate_sha256: hex64(`cert-${opts.stamp}`),
    max_supply_tokens: supply,
  });
  const dossierId = dossier.id;
  await api("PUT", `/workflow/dossiers/${dossierId}/spv`, issuer, {
    name: `SPV ${symbol}`,
    enterprise_code: "0312345678",
    registered_address: "Q1",
    charter_sha256: hex64(`charter-${opts.stamp}`),
    wallet_address: issuerAddr,
    charter_capital_raw: "1000000000",
    representative_name: "Nguyen Van A",
    transfer_contract_sha256: hex64(`xfer-${opts.stamp}`),
    spv_certificate_sha256: hex64(`spvgcn-${opts.stamp}`),
  });
  await api("POST", `/workflow/dossiers/${dossierId}/transitions`, issuer, { to: "submitted" });
  await api("POST", `/workflow/dossiers/${dossierId}/transitions`, compliance, { to: "legal_review" });
  await api("PUT", `/workflow/dossiers/${dossierId}/legal-review`, compliance, {
    legal_checklist: Object.fromEntries(
      ["original_certificate", "owner_matches", "land_use_plan", "no_dispute", "no_mortgage", "tax_obligations"].map(
        (k) => [k, { passed: true }],
      ),
    ),
    valuation_raw: (BigInt(valuationUsdc) * USDC).toString(),
    valuation_valid_until: new Date(Date.now() + 90 * 86400_000).toISOString().slice(0, 19),
    spv_status: "registered",
  });
  await api("POST", `/workflow/dossiers/${dossierId}/transitions`, compliance, { to: "listing_review" });
  await api("POST", `/workflow/dossiers/${dossierId}/transitions`, admin, { to: "approved" });

  const tok = await api<{ real_estate_id: number; token_address: string }>(
    "POST",
    `/workflow/dossiers/${dossierId}/tokenize`,
    issuer,
    { symbol },
  );
  const assetId = tok.real_estate_id;
  const tokenAddress = tok.token_address;
  if (opts.appraisal !== false) await seedFreshAppraisal(assetId);

  // opens_at must be >= both wall-clock now and Anvil's block.timestamp for the notice_period guard,
  // then Anvil is advanced to that unix time so OfferingEscrow actually opens.
  const chainSec = Math.floor((await chainNowMs()) / 1000);
  const opensSec = Math.max(Math.floor(Date.now() / 1000), chainSec) + 90;
  const closesSec = opensSec + 14 * 86_400;
  const opens = new Date(opensSec * 1000).toISOString().slice(0, 19);
  const closes = new Date(closesSec * 1000).toISOString().slice(0, 19);
  const offering = await api<{ id: number }>("POST", `/workflow/dossiers/${dossierId}/offerings`, issuer, {
    price_raw: (BigInt(priceUsdc) * USDC).toString(),
    soft_cap_tokens: soft,
    hard_cap_tokens: hard,
    min_purchase_tokens: 1,
    tier1_max_tokens: hard,
    tier2_max_tokens: hard,
    opens_at: opens,
    closes_at: closes,
    foreign_only: foreignOnly,
    fee_bps: 0,
    retained_tokens: 0,
    retained_lockup_days: 0,
  });
  await api("POST", `/workflow/offerings/${offering.id}/transitions`, issuer, { to: "scheduled" });
  await advanceChainTo(opensSec, 120);
  // Poll until OfferingEscrow + DB report "open" (sync is time-based on chain clock).
  let opened = false;
  for (let i = 0; i < 12; i++) {
    await api("POST", "/offerings/sync", issuer);
    const view = await api<{ state: string }>("GET", `/offerings/${offering.id}`, issuer);
    if (view.state === "open") {
      opened = true;
      break;
    }
    await advanceChain(30);
  }
  if (!opened) {
    throw new Error(`offering ${offering.id} never opened after schedule (last sync still not open)`);
  }

  if (doSettle) {
    await api("POST", "/usdc/faucet", invA, { amount: (BigInt(100_000) * USDC).toString() });
    await api("POST", "/usdc/faucet", invB, { amount: (BigInt(100_000) * USDC).toString() });

    if (buyA > 0) {
      await apiWithWallet("POST", `/offerings/${offering.id}/subscribe`, invA, LAB_KEYS.investorA, {
        amount: String(buyA),
      });
    }
    if (buyB > 0) {
      await apiWithWallet("POST", `/offerings/${offering.id}/subscribe`, invB, LAB_KEYS.investorB, {
        amount: String(buyB),
      });
    }

    await api("POST", `/offerings/${offering.id}/finalize`, issuer);
    // Large offerings may need more than one settle pass.
    for (let i = 0; i < 5; i++) {
      const settled = await api<{ offering?: { state?: string }; state?: string }>(
        "POST",
        `/offerings/${offering.id}/settle`,
        issuer,
        { max_count: 50 },
      );
      const state = settled.offering?.state ?? settled.state;
      if (state === "settled") break;
      const view = await api<{ state: string }>("GET", `/offerings/${offering.id}`, issuer);
      if (view.state === "settled") break;
    }
  }

  return {
    dossierId,
    assetId,
    offeringId: offering.id,
    tokenAddress,
    title,
    symbol,
    supply,
    valuationUsdc,
    foreignOnly,
  };
}

export async function haltAsset(assetId: number, reason = "E2E halt") {
  const compliance = await login("compliance");
  return api("POST", `/orderbook/assets/${assetId}/halt`, compliance, { reason });
}

export async function resumeAsset(assetId: number, reason = "E2E resume") {
  const compliance = await login("compliance");
  return api("POST", `/orderbook/assets/${assetId}/resume`, compliance, { reason });
}

export async function labAdvance(seconds: number, blocks = 1) {
  const issuer = await login("issuer");
  return api<{ current_block: number; now: number }>("POST", "/governance/lab/advance", issuer, {
    seconds,
    blocks,
  });
}

export async function assetTokenBalance(assetId: number, address: string): Promise<bigint> {
  return BigInt((await api<{ balance: string }>("GET", `/assets/${assetId}/balance/${address}`)).balance);
}

export async function usdcBalance(address: string, token?: string): Promise<bigint> {
  const t = token ?? (await login("investorA"));
  return BigInt((await api<{ balance: string }>("GET", `/usdc/balance/${address}`, t)).balance);
}
