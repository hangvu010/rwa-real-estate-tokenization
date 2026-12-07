import type { Page } from "@playwright/test";
import { JsonRpcProvider, Wallet, getBytes, isHexString } from "ethers";

/**
 * Injected test wallet: an EIP-1193 `window.ethereum` whose requests are answered in Node by an
 * ethers Wallet holding a lab key. Accounts, chain id, signing (eth_sendTransaction,
 * eth_signTypedData_v4, personal_sign) are handled here; every other call goes to the RPC node.
 * It plays the role MetaMask plays for a real investor, without a browser extension.
 */
export const RPC_URL = process.env.E2E_RPC_URL ?? "http://127.0.0.1:8545";

export type TestWallet = { address: string; calls: string[] };

export async function injectWallet(page: Page, privateKey: string): Promise<TestWallet> {
  const provider = new JsonRpcProvider(RPC_URL, undefined, { staticNetwork: true, cacheTimeout: -1 });
  const wallet = new Wallet(privateKey, provider);
  const calls: string[] = [];

  await page.exposeFunction("__rwaTestWallet", async (method: string, paramsJson: string) => {
    const params = (paramsJson ? JSON.parse(paramsJson) : []) as unknown[];
    calls.push(method);
    switch (method) {
      case "eth_accounts":
      case "eth_requestAccounts":
        return JSON.stringify([wallet.address]);
      case "wallet_switchEthereumChain":
      case "wallet_addEthereumChain":
        return JSON.stringify(null);
      case "eth_sendTransaction": {
        const tx = params[0] as Record<string, string>;
        if (tx.from && tx.from.toLowerCase() !== wallet.address.toLowerCase()) {
          throw new Error(`test wallet holds ${wallet.address}, asked to send from ${tx.from}`);
        }
        const sent = await wallet.sendTransaction({
          to: tx.to,
          data: tx.data,
          value: tx.value ?? "0x0",
          gasLimit: tx.gas,
          gasPrice: tx.gasPrice,
          maxFeePerGas: tx.maxFeePerGas,
          maxPriorityFeePerGas: tx.maxPriorityFeePerGas,
        });
        return JSON.stringify(sent.hash);
      }
      case "eth_signTypedData_v4": {
        const typed = JSON.parse(params[1] as string) as {
          domain: Record<string, unknown>;
          types: Record<string, { name: string; type: string }[]>;
          message: Record<string, unknown>;
        };
        const types = { ...typed.types };
        delete types.EIP712Domain;
        return JSON.stringify(await wallet.signTypedData(typed.domain, types, typed.message));
      }
      case "personal_sign": {
        const message = params[0] as string;
        return JSON.stringify(await wallet.signMessage(isHexString(message) ? getBytes(message) : message));
      }
      default:
        return JSON.stringify(await provider.send(method, params));
    }
  });

  await page.addInitScript(() => {
    const listeners: Record<string, ((...a: unknown[]) => void)[]> = {};
    const bridge = (window as unknown as { __rwaTestWallet: (m: string, p: string) => Promise<string> }).__rwaTestWallet;
    (window as unknown as { ethereum: unknown }).ethereum = {
      isMetaMask: true,
      isRwaTestWallet: true,
      request: async ({ method, params }: { method: string; params?: unknown }) =>
        JSON.parse(await bridge(method, JSON.stringify(params ?? []))),
      on: (event: string, fn: (...a: unknown[]) => void) => {
        (listeners[event] ??= []).push(fn);
      },
      removeListener: (event: string, fn: (...a: unknown[]) => void) => {
        listeners[event] = (listeners[event] ?? []).filter((f) => f !== fn);
      },
    };
  });
  return { address: wallet.address, calls };
}
