const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export type LabUser = {
  id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
};

function authHeaders(): HeadersInit {
  if (typeof window === "undefined") return {};
  const token = localStorage.getItem("lab_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers || {}),
    },
    credentials: "include",
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || res.statusText);
  }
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
        kyc_status: string | null;
        pending_kyc_id: number | null;
      }[]
    >("/kyc/lab-wallets"),
  whitelistLabWallet: (userId: number) =>
    request<{
      user_id: number;
      username: string;
      address: string;
      verified: boolean;
      tx_hash: string | null;
      already_whitelisted: boolean;
    }>(`/kyc/whitelist/${userId}`, { method: "POST" }),
  approveKyc: (id: number) =>
    request<{ id: number; status: string; tx_hash: string | null; address: string }>(
      `/kyc/${id}/approve`,
      { method: "POST" }
    ),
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
  }) =>
    request<{ id: number; token_address: string; metadata_uri: string; tx_hash: string }>(
      "/assets",
      { method: "POST", body: JSON.stringify(body) }
    ),
  balance: (assetId: number, address: string) =>
    request<{ token_address: string; address: string; balance: string }>(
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
};
