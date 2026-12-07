/** Direct lab API calls for test setup done by staff roles (their keys stay on the backend). */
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

/** Issuer creates an asset, mints, gets the deed signed (issuer + compliance) and opens a sale. */
export async function openSaleAsset(title: string, symbol: string, supply = 1000, price = 50) {
  const issuer = await login("issuer");
  const compliance = await login("compliance");
  const accounts = await api<{ username: string; id: number; address: string }[]>("GET", "/auth/accounts");
  const iss = accounts.find((a) => a.username === "issuer")!;
  await api("POST", `/kyc/whitelist/${iss.id}?foreign=false`, compliance);
  const asset = await api<{ id: number }>("POST", "/assets", issuer, {
    title,
    subtype: "apartment",
    location: "E2E Playwright, TP.HCM",
    description: "Tài sản tạo bởi bộ test giao diện",
    symbol,
    area_m2: 60,
    legal_status: "So hong rieng",
  });
  const raw = (BigInt(supply) * TOKEN).toString();
  await api("POST", `/assets/${asset.id}/mint`, issuer, { to: iss.address, amount: raw });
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
