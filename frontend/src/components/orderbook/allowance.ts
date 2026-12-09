import { Interface, JsonRpcProvider } from "ethers";
import { injectedProvider, sendWalletTx } from "@/lib/wallet";

const ERC20_IFACE = new Interface([
  "function allowance(address owner, address spender) view returns (uint256)",
  "function approve(address spender, uint256 amount) returns (bool)",
]);

/** Read ERC-20 allowance(owner, spender) using injected provider first, falling back to JSON-RPC. */
export async function readAllowance(params: {
  tokenAddress: string;
  owner: string;
  spender: string;
  rpcUrl?: string;
}): Promise<bigint> {
  const { tokenAddress, owner, spender, rpcUrl } = params;
  const data = ERC20_IFACE.encodeFunctionData("allowance", [owner, spender]);
  const p = injectedProvider();
  let rawHex: string | null = null;
  if (p) {
    try {
      const res = await p.request({ method: "eth_call", params: [{ to: tokenAddress, data }, "latest"] });
      if (typeof res === "string" && res.startsWith("0x")) rawHex = res;
    } catch {
      rawHex = null;
    }
  }
  if (!rawHex && rpcUrl) {
    const provider = new JsonRpcProvider(rpcUrl, undefined, { staticNetwork: true, cacheTimeout: -1 });
    rawHex = await provider.call({ to: tokenAddress, data });
  }
  if (!rawHex || rawHex === "0x") return BigInt(0);
  const decoded = ERC20_IFACE.decodeFunctionResult("allowance", rawHex);
  return BigInt(decoded[0].toString());
}

/** Submit an ERC-20 approve(spender, amount) transaction from the investor's wallet. */
export async function approveForSettlement(params: {
  tokenAddress: string;
  owner: string;
  spender: string;
  amount: bigint;
  chainId: number;
  rpcUrl?: string;
}): Promise<string> {
  const { tokenAddress, owner, spender, amount, chainId, rpcUrl } = params;
  const data = ERC20_IFACE.encodeFunctionData("approve", [spender, amount]);
  return sendWalletTx(
    {
      from: owner,
      to: tokenAddress,
      data,
      value: "0x0",
      chainId: `0x${chainId.toString(16)}`,
    },
    rpcUrl,
  );
}

/** Read current chain timestamp (seconds), falling back to wall-clock time if RPC is unavailable. */
export async function readChainNowSeconds(rpcUrl?: string): Promise<number> {
  const wall = Math.floor(Date.now() / 1000);
  const p = injectedProvider();
  if (p) {
    try {
      const blk = (await p.request({ method: "eth_getBlockByNumber", params: ["latest", false] })) as {
        timestamp?: string | number;
      } | null;
      if (blk?.timestamp != null) {
        const ts =
          typeof blk.timestamp === "string"
            ? Number.parseInt(blk.timestamp, blk.timestamp.startsWith("0x") ? 16 : 10)
            : Number(blk.timestamp);
        if (Number.isFinite(ts) && ts > 0) return Math.max(wall, ts);
      }
    } catch {
      /* fallback to JsonRpcProvider */
    }
  }
  if (rpcUrl) {
    try {
      const provider = new JsonRpcProvider(rpcUrl, undefined, { staticNetwork: true, cacheTimeout: -1 });
      const blk = await provider.getBlock("latest");
      if (blk?.timestamp) return Math.max(wall, Number(blk.timestamp));
    } catch {
      /* fallback to wall clock */
    }
  }
  return wall;
}
