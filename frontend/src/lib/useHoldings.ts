"use client";

import { api, type Asset } from "./api";
import { useAuth } from "./auth";
import { useData } from "./useData";

/** balance: everything held; transferable: balance minus tokens still in the primary-sale lock-up. */
export type Holding = Asset & { balance: string; transferable: string };

/** Every tokenized property plus the logged-in wallet's balance of it. */
export function useHoldings(onError?: (e: unknown) => void) {
  const { user } = useAuth();
  return useData(async (): Promise<Holding[]> => {
    const [assets, linked] = await Promise.all([
      api.listAssets().then((rows) => rows.filter((a) => a.token_address)),
      user?.role_label === "investor" ? api.myLinkedWallets().catch(() => null) : Promise.resolve(null),
    ]);
    const wallets = user
      ? Array.from(
          new Set(
            [
              user.address,
              ...(linked?.wallets ?? []).filter((w) => w.status === "approved").map((w) => w.address),
            ].map((a) => a.toLowerCase()),
          ),
        )
      : [];
    return Promise.all(
      assets.map(async (a) => {
        if (wallets.length === 0) return { ...a, balance: "0", transferable: "0" };
        const bals = await Promise.all(wallets.map((addr) => api.balance(a.id, addr).catch(() => null)));
        let total = BigInt(0);
        let xfer = BigInt(0);
        for (const b of bals) {
          if (!b) continue;
          total += BigInt(b.balance || "0");
          xfer += BigInt(b.transferable ?? b.balance ?? "0");
        }
        return { ...a, balance: total.toString(), transferable: xfer.toString() };
      }),
    );
  }, onError);
}
