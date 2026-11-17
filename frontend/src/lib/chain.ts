import { Contract, JsonRpcProvider, formatUnits } from "ethers";

/**
 * Read provider for the lab chain (Anvil :8545 or Besu QBFT :8546, set by
 * scripts/demo-up.sh from CHAIN) — never window.ethereum / MetaMask.
 */
export const ANVIL_RPC = process.env.NEXT_PUBLIC_ANVIL_RPC || "http://127.0.0.1:8545";

const ERC20_ABI = [
  "function balanceOf(address) view returns (uint256)",
  "function symbol() view returns (string)",
  "function decimals() view returns (uint8)",
  "function name() view returns (string)",
];

export function getProvider(): JsonRpcProvider {
  return new JsonRpcProvider(ANVIL_RPC);
}

export async function readTokenBalance(
  tokenAddress: string,
  holder: string
): Promise<{ balance: string; symbol: string; raw: bigint }> {
  const provider = getProvider();
  const token = new Contract(tokenAddress, ERC20_ABI, provider);
  const [raw, symbol, decimals] = await Promise.all([
    token.balanceOf(holder) as Promise<bigint>,
    token.symbol() as Promise<string>,
    token.decimals() as Promise<number>,
  ]);
  return { raw, symbol, balance: formatUnits(raw, decimals) };
}
