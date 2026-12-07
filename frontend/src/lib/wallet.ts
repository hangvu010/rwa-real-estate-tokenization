/**
 * Browser wallet (MetaMask-style EIP-1193 injected provider).
 *
 * Investors sign their own transactions and EIP-712 messages here; the backend only prepares the
 * unsigned transaction / typed data (HTTP 409 wallet_action_required) and verifies the result.
 * Lab networks: Anvil (chainId 31337) and the Besu QBFT network (chainId 2026).
 */
import { getAddress } from "ethers";

type RequestArgs = { method: string; params?: unknown[] | Record<string, unknown> };
export type Eip1193Provider = {
  request: (args: RequestArgs) => Promise<unknown>;
  on?: (event: string, handler: (...args: unknown[]) => void) => void;
  removeListener?: (event: string, handler: (...args: unknown[]) => void) => void;
};

export type WalletTx = {
  from: string;
  to: string;
  data: string;
  value: string;
  chainId: string;
  gas?: string;
  gasPrice?: string;
  maxFeePerGas?: string;
  maxPriorityFeePerGas?: string;
};

/** Lab networks the wallet may need to add. The backend /config rpc_url wins when it is known. */
export const LAB_CHAINS: Record<number, { name: string; rpcUrl: string }> = {
  2026: { name: "RWA Besu QBFT (lab)", rpcUrl: "http://127.0.0.1:8546" },
  31337: { name: "Anvil (lab)", rpcUrl: "http://127.0.0.1:8545" },
};

export type WalletPhase = "idle" | "sign" | "mining" | "done" | "error";
export const WALLET_EVENT = "rwa-wallet";

function emit(phase: WalletPhase, detail: Record<string, unknown> = {}) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(WALLET_EVENT, { detail: { phase, ...detail } }));
}

export function injectedProvider(): Eip1193Provider | null {
  if (typeof window === "undefined") return null;
  return ((window as unknown as { ethereum?: Eip1193Provider }).ethereum ?? null) as Eip1193Provider | null;
}

function needProvider(): Eip1193Provider {
  const p = injectedProvider();
  if (!p) throw new Error("Cần ví trình duyệt (MetaMask) để ký giao dịch của nhà đầu tư");
  return p;
}

export function sameAddress(a?: string | null, b?: string | null): boolean {
  return Boolean(a && b && a.toLowerCase() === b.toLowerCase());
}

export async function walletAccounts(): Promise<string[]> {
  const p = injectedProvider();
  if (!p) return [];
  return ((await p.request({ method: "eth_accounts" })) as string[]) ?? [];
}

/** Ask for access; if `expected` is given, that account must be the selected one. */
export async function connectWallet(expected?: string): Promise<string> {
  const p = needProvider();
  const accounts = ((await p.request({ method: "eth_requestAccounts" })) as string[]) ?? [];
  if (!accounts.length) throw new Error("Ví chưa cấp quyền truy cập tài khoản");
  if (expected) {
    const hit = accounts.find((a) => sameAddress(a, expected));
    if (!hit) {
      throw new Error(`Hãy chọn tài khoản ${getAddress(expected)} trong ví (đang chọn ${getAddress(accounts[0])})`);
    }
    return getAddress(hit);
  }
  return getAddress(accounts[0]);
}

export async function ensureChain(chainId: number | string, rpcUrl?: string): Promise<void> {
  const p = needProvider();
  const id = typeof chainId === "string" ? Number.parseInt(chainId, chainId.startsWith("0x") ? 16 : 10) : chainId;
  const hex = `0x${id.toString(16)}`;
  const current = (await p.request({ method: "eth_chainId" })) as string;
  if (current && Number.parseInt(current, 16) === id) return;
  try {
    await p.request({ method: "wallet_switchEthereumChain", params: [{ chainId: hex }] });
  } catch (err) {
    const code = (err as { code?: number })?.code;
    if (code !== 4902 && code !== -32603) throw err;
    const known = LAB_CHAINS[id];
    await p.request({
      method: "wallet_addEthereumChain",
      params: [
        {
          chainId: hex,
          chainName: known?.name ?? `Lab chain ${id}`,
          rpcUrls: [rpcUrl || known?.rpcUrl || "http://127.0.0.1:8545"],
          nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
        },
      ],
    });
  }
}

export async function waitForReceipt(hash: string, timeoutMs = 120_000): Promise<{ status: string }> {
  const p = needProvider();
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const r = (await p.request({ method: "eth_getTransactionReceipt", params: [hash] })) as { status: string } | null;
    if (r) {
      if (r.status !== "0x1") throw new Error(`Giao dịch ${hash} bị revert trên chain`);
      return r;
    }
    await new Promise((res) => setTimeout(res, 700));
  }
  throw new Error(`Hết thời gian chờ giao dịch ${hash} được đưa vào khối`);
}

/** Send a backend-prepared transaction from the investor's wallet and wait until it is mined. */
export async function sendWalletTx(tx: WalletTx, rpcUrl?: string): Promise<string> {
  const p = needProvider();
  await ensureChain(tx.chainId, rpcUrl);
  await connectWallet(tx.from);
  emit("sign", { kind: "tx" });
  try {
    const params: Record<string, string> = { from: tx.from, to: tx.to, data: tx.data, value: tx.value || "0x0" };
    if (tx.gas) params.gas = tx.gas;
    if (tx.gasPrice) params.gasPrice = tx.gasPrice;
    if (tx.maxFeePerGas) params.maxFeePerGas = tx.maxFeePerGas;
    if (tx.maxPriorityFeePerGas) params.maxPriorityFeePerGas = tx.maxPriorityFeePerGas;
    const hash = (await p.request({ method: "eth_sendTransaction", params: [params] })) as string;
    emit("mining", { hash });
    await waitForReceipt(hash);
    emit("done", { hash });
    return hash;
  } catch (err) {
    emit("error");
    throw err;
  }
}

/** eth_signTypedData_v4 by `signer` (EIP-712). Switches to the domain's chain first. */
export async function signTypedData(signer: string, typed: { domain?: { chainId?: number | string } }): Promise<string> {
  const p = needProvider();
  if (typed.domain?.chainId != null) await ensureChain(typed.domain.chainId);
  await connectWallet(signer);
  emit("sign", { kind: "typed_data" });
  try {
    const sig = (await p.request({ method: "eth_signTypedData_v4", params: [signer, JSON.stringify(typed)] })) as string;
    emit("done");
    return sig;
  } catch (err) {
    emit("error");
    throw err;
  }
}

/** personal_sign of a text message (wallet ownership proof at registration). */
export async function personalSign(address: string, message: string): Promise<string> {
  const p = needProvider();
  return (await p.request({ method: "personal_sign", params: [message, address] })) as string;
}

/** Same text as backend app.api.auth.wallet_link_message. */
export function walletLinkMessage(username: string, address: string): string {
  return `TTCS RWA: liên kết ví ${getAddress(address)} với tài khoản ${username}`;
}
