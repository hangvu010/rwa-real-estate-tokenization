const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export type LabUser = {
  id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
};

/** RFC 6266: prefer filename*=UTF-8''<percent-encoded>, then the ASCII filename=. */
export function filenameFromContentDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i.exec(header);
  if (star?.[1]) {
    const raw = star[1].trim().replace(/^"(.*)"$/, "$1");
    try {
      const name = decodeURIComponent(raw);
      if (name) return name;
    } catch {
      /* header was not percent-encoded; try the ASCII filename */
    }
  }
  const plain = /filename\s*=\s*"([^"]*)"|filename\s*=\s*([^;]+)/i.exec(header);
  const ascii = (plain?.[1] || plain?.[2] || "").trim();
  return ascii || fallback;
}

function authHeaders(): HeadersInit {
  if (typeof window === "undefined") return {};
  const token = localStorage.getItem("lab_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function errorText(res: Response): Promise<string> {
  const text = await res.text();
  try {
    const body = JSON.parse(text) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail) return body.detail;
    // FastAPI 422: a list of field errors. Never show the raw JSON.
    if (Array.isArray(body.detail)) return "Dữ liệu gửi lên không hợp lệ";
  } catch {
    /* response was not JSON */
  }
  return text || res.statusText;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  if (!isForm && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const auth = authHeaders();
  if ("Authorization" in auth && auth.Authorization && !headers.has("Authorization")) {
    headers.set("Authorization", String(auth.Authorization));
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!res.ok) throw new Error(await errorText(res));
  return res.json() as Promise<T>;
}

export const api = {
  accounts: () => request<LabUser[]>("/auth/accounts"),
  login: (username: string, password = "lab") =>
    request<{ access_token: string; user: LabUser }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<LabUser>("/auth/me"),
  /** Revoke the session on the server and clear the cookie. */
  logout: () => request<{ ok: boolean; revoked: boolean }>("/auth/logout", { method: "POST" }),
  submitKyc: (body: { full_name: string; id_number: string; note?: string }) =>
    request<{ id: number; status: string }>("/kyc/submit", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  myKyc: () =>
    request<{ id: number; full_name: string; status: string; tx_hash?: string }[]>("/kyc/mine"),
  pendingKyc: () =>
    request<
      {
        id: number;
        full_name: string;
        id_number: string;
        note: string;
        user: { id: number; username: string; address: string } | null;
        /** Wallet already whitelisted: re-approval prefills this stored nationality. */
        verified: boolean;
        foreign: boolean | null;
      }[]
    >("/kyc/pending"),
  labWallets: () =>
    request<
      {
        id: number;
        username: string;
        display_name: string;
        role_label: string;
        address: string;
        verified: boolean;
        foreign: boolean;
        kyc_status: string | null;
        pending_kyc_id: number | null;
      }[]
    >("/kyc/lab-wallets"),
  whitelistLabWallet: (userId: number, foreign?: boolean) =>
    request<{
      user_id: number;
      username: string;
      address: string;
      verified: boolean;
      tx_hash: string | null;
      already_whitelisted: boolean;
    }>(`/kyc/whitelist/${userId}${foreign == null ? "" : `?foreign=${foreign}`}`, { method: "POST" }),
  approveKyc: (id: number, foreign?: boolean) =>
    request<{ id: number; status: string; tx_hash: string | null; address: string }>(
      `/kyc/${id}/approve${foreign == null ? "" : `?foreign=${foreign}`}`,
      { method: "POST" }
    ),
  setNationality: (userId: number, foreign: boolean) =>
    request<{ user_id: number; foreign: boolean }>("/kyc/nationality", {
      method: "POST",
      body: JSON.stringify({ user_id: userId, foreign }),
    }),
  listRules: () => request<AssetRules[]>("/rules"),
  rules: (assetId: number) => request<AssetRules>(`/rules/${assetId}`),
  setRules: (assetId: number, body: { foreign_cap_bps: number; max_holders: number; lockup_seconds: number }) =>
    request<AssetRules>(`/rules/${assetId}`, { method: "PUT", body: JSON.stringify(body) }),
  listAssets: () =>
    request<
      {
        id: number;
        title: string;
        subtype: string;
        location: string;
        description: string;
        metadata_uri: string;
        token_address: string | null;
        symbol: string;
        create_tx_hash?: string;
      }[]
    >("/assets"),
  createAsset: (body: {
    title: string;
    subtype: string;
    location: string;
    description?: string;
    symbol: string;
    area_m2?: number | null;
    legal_status?: string;
  }) =>
    request<{ id: number; token_address: string; metadata_uri: string; tx_hash: string }>(
      "/assets",
      { method: "POST", body: JSON.stringify(body) }
    ),
  balance: (assetId: number, address: string) =>
    request<{ token_address: string; address: string; balance: string; transferable: string }>(
      `/assets/${assetId}/balance/${address}`
    ),
  mint: (assetId: number, body: { to: string; amount: string }) =>
    request<{ token_address: string; to: string; amount: string; tx_hash: string }>(
      `/assets/${assetId}/mint`,
      { method: "POST", body: JSON.stringify(body) }
    ),
  transfer: (assetId: number, body: { to: string; amount: string }) =>
    request<{
      token_address: string;
      from: string;
      to: string;
      amount: string;
      tx_hash: string;
    }>(`/assets/${assetId}/transfer`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  chainStatus: () =>
    request<{ connected: boolean; block?: number; deployments: Record<string, unknown> }>(
      "/assets/chain/status"
    ),
  usdcMe: () => request<{ address: string; balance: string; decimals: number }>("/usdc/me"),
  faucet: (amount: string) =>
    request<{ address: string; amount: string; balance: string; tx_hash: string }>("/usdc/faucet", {
      method: "POST",
      body: JSON.stringify({ amount }),
    }),
  assetDetail: (id: number) => request<AssetDetail>(`/assets/${id}`),
  uploadDocuments: (id: number, form: FormData) =>
    request<{
      metadata_cid: string;
      metadata_sha256: string;
      tx_hash: string;
      documents: { filename: string; cid: string; sha256: string }[];
    }>(`/assets/${id}/documents`, { method: "POST", body: form }),
  downloadDocument: async (id: number, cid: string, fallbackName = "document") => {
    const headers = new Headers();
    const auth = authHeaders();
    if ("Authorization" in auth && auth.Authorization) {
      headers.set("Authorization", String(auth.Authorization));
    }
    let res: Response;
    try {
      res = await fetch(`${API_BASE}/assets/${id}/documents/${encodeURIComponent(cid)}`, {
        headers,
        credentials: "include",
      });
    } catch (err) {
      if (err instanceof TypeError) {
        throw new Error("Không tải được hồ sơ. API không trả về phản hồi (kiểm tra backend đang chạy).");
      }
      throw err;
    }
    if (!res.ok) throw new Error(await errorText(res));
    const filename = filenameFromContentDisposition(res.headers.get("Content-Disposition"), fallbackName);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
    return filename;
  },
  listSales: () => request<PrimarySale[]>("/sales"),
  openSale: (body: { asset_id: number; amount: string; price_per_token: string }) =>
    request<PrimarySale>("/sales", { method: "POST", body: JSON.stringify(body) }),
  buySale: (assetId: number, amount: string) =>
    request<{ tx_hash: string; cost: string; token_balance: string; usdc_balance: string }>(
      `/sales/${assetId}/buy`,
      { method: "POST", body: JSON.stringify({ amount }) }
    ),
  closeSale: (assetId: number) =>
    request<{ tx_hash: string }>(`/sales/${assetId}/close`, { method: "POST" }),
  listListings: () => request<Listing[]>("/market/listings"),
  createListing: (body: { asset_id: number; amount: string; price_per_token: string }) =>
    request<Listing & { tx_hash?: string }>("/market/listings", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  buyListing: (chainId: number, amount: string) =>
    request<{ tx_hash: string; cost: string; remaining: string; active: boolean }>(
      `/market/listings/${chainId}/buy`,
      { method: "POST", body: JSON.stringify({ amount }) }
    ),
  cancelListing: (chainId: number) =>
    request<Listing>(`/market/listings/${chainId}/cancel`, { method: "POST" }),
  kycStatus: () =>
    request<{
      address: string;
      verified: boolean;
      foreign: boolean | null;
      kyc_status: string | null;
      /** Approved before, then removed from the whitelist by compliance. */
      removed: boolean;
    }>("/kyc/status"),
  myFlags: () =>
    request<{ asset_id: number; title: string; symbol: string; paused: boolean; frozen: boolean }[]>(
      "/kyc/my-flags"
    ),
  rejectKyc: (id: number) =>
    request<{ id: number; status: string }>(`/kyc/${id}/reject`, { method: "POST" }),
  unwhitelistLabWallet: (userId: number) =>
    request<{ user_id: number; verified: boolean; tx_hash: string | null }>(`/kyc/unwhitelist/${userId}`, {
      method: "POST",
    }),
  freezes: (assetId: number) => request<FreezeRow[]>(`/kyc/freezes/${assetId}`),
  setFrozen: (body: { asset_id: number; user_id: number; frozen: boolean }) =>
    request<{ frozen: boolean; tx_hash: string }>("/kyc/freeze", { method: "POST", body: JSON.stringify(body) }),
  forcedTransfer: (body: ForcedTransferBody) =>
    request<ForcedTransferResult>("/compliance/forced-transfer", { method: "POST", body: JSON.stringify(body) }),
  forcedTransfers: (assetId: number) =>
    request<ForcedTransferLog[]>(`/compliance/forced-transfers?asset_id=${assetId}`),
  adminOverview: () => request<AdminOverview>("/admin/overview"),
  adminRoles: () => request<RoleRow[]>("/admin/roles"),
  grantRole: (userId: number, role: "issuer" | "compliance") =>
    request<RoleChange>("/admin/roles/grant", { method: "POST", body: JSON.stringify({ user_id: userId, role }) }),
  revokeRole: (userId: number, role: "issuer" | "compliance") =>
    request<RoleChange>("/admin/roles/revoke", { method: "POST", body: JSON.stringify({ user_id: userId, role }) }),
  setPaused: (assetId: number, paused: boolean) =>
    request<{ asset_id: number; paused: boolean; tx_hash: string | null }>(
      `/admin/assets/${assetId}/${paused ? "pause" : "unpause"}`,
      { method: "POST" }
    ),
};

export type ForcedTransferBody = {
  asset_id: number;
  from_user_id: number;
  to_user_id: number;
  amount: string;
  reason: string;
};

export type ForcedTransferResult = {
  asset_id: number;
  from: string;
  to: string;
  amount: string;
  reason: string;
  tx_hash: string;
  from_balance: string;
  to_balance: string;
};

export type ForcedTransferLog = {
  id: number;
  tx_hash: string;
  created_at: string;
  officer: string | null;
  asset_id?: number;
  symbol?: string;
  from?: string;
  to?: string;
  amount?: string;
  reason?: string;
};

export type FreezeRow = {
  user_id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
  frozen: boolean;
  balance: string;
};

export type AdminOverview = {
  chain: { connected: boolean; block?: number; chain_id?: number; error?: string };
  counts: { users: number; assets: number; open_sales: number; active_listings: number; pending_kyc: number };
  assets: {
    id: number;
    title: string;
    symbol: string;
    subtype: string;
    token_address: string | null;
    paused: boolean | null;
    total_supply: string | null;
  }[];
};

export type RoleFlags = { admin: boolean; compliance: boolean; issuer: boolean };

export type RoleRow = {
  id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
  roles: RoleFlags;
};

export type RoleChange = { user_id: number; role: string; granted: boolean; tx_hashes: string[]; roles: RoleFlags };

export type Asset = Awaited<ReturnType<typeof api.listAssets>>[number];
export type LabWallet = Awaited<ReturnType<typeof api.labWallets>>[number];
export type PendingKyc = Awaited<ReturnType<typeof api.pendingKyc>>[number];

export type RuleState = {
  foreign_cap_bps: number;
  max_holders: number;
  lockup_seconds: number;
  holder_count: number;
  total_supply: string;
  foreign_held: string;
  foreign_cap: string;
  foreign_share_bps: number;
  mine?: { locked: string; locked_until: number; transferable: string };
};

export type AssetRules = RuleState & { asset_id: number; title: string; symbol: string; token_address: string };

export type AssetDetail = {
  id: number;
  title: string;
  subtype: string;
  location: string;
  description: string;
  area_m2: number | null;
  legal_status: string;
  metadata_uri: string;
  metadata_cid: string;
  metadata_sha256: string;
  token_address: string | null;
  symbol: string;
  stored_documents: {
    id: number;
    filename: string;
    cid: string;
    sha256: string;
    content_type: string;
    size_bytes: number;
  }[];
  rules: RuleState | null;
  verification: {
    status: string;
    error: string | null;
    onchain_uri: string;
    onchain_sha256: string;
    computed_sha256: string | null;
    metadata_cid: string;
    documents: {
      name?: string;
      cid?: string;
      sha256?: string;
      content_type?: string;
      status: string;
      size_bytes?: number;
      error?: string;
    }[];
  };
};

export type PrimarySale = {
  id: number;
  asset_id: number;
  title: string;
  symbol: string;
  subtype: string;
  token_address: string | null;
  seller: string;
  seller_username: string | null;
  price_per_token: string;
  inventory: string;
  open: boolean;
  tx_hash?: string;
  /** The seller wallet is frozen on this token: buys are refused until compliance unfreezes it. */
  seller_frozen?: boolean;
};

export type Listing = {
  id: number;
  chain_id: number;
  asset_id: number;
  title: string;
  symbol: string;
  seller: string;
  seller_username: string | null;
  seller_display_name?: string | null;
  token_address: string;
  amount: string;
  remaining: string;
  price_per_token: string;
  active: boolean;
  tx_hash?: string;
};
