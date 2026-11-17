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
    const assets = (await api.listAssets()).filter((a) => a.token_address);
    return Promise.all(
      assets.map(async (a) => {
        const bal = user ? await api.balance(a.id, user.address).catch(() => null) : null;
        return { ...a, balance: bal?.balance ?? "0", transferable: bal?.transferable ?? bal?.balance ?? "0" };
      })
    );
  }, onError);
}
