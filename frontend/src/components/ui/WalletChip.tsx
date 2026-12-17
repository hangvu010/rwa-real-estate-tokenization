"use client";

import { useCallback, useEffect, useState } from "react";
import { Wallet } from "lucide-react";
import { shortAddr } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";
import {
  WALLET_EVENT,
  connectWallet,
  ensureChain,
  injectedProvider,
  sameAddress,
  walletAccounts,
  type WalletPhase,
} from "@/lib/wallet";

/**
 * Header chip for investors: connected browser wallet status and signing state.
 */
export function WalletChip({ address, chainId, rpcUrl }: { address: string; chainId: number | null; rpcUrl?: string }) {
  const { t } = useLanguage();
  const [hasProvider, setHasProvider] = useState(false);
  const [account, setAccount] = useState<string | null>(null);
  const [phase, setPhase] = useState<WalletPhase>("idle");
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    const p = injectedProvider();
    setHasProvider(p != null);
    if (!p) return;
    const accounts = await walletAccounts().catch(() => []);
    setAccount(accounts[0] ?? null);
  }, []);

  useEffect(() => {
    void refresh();
    const p = injectedProvider();
    const onAccounts = () => void refresh();
    p?.on?.("accountsChanged", onAccounts);
    const onPhase = (e: Event) => {
      const next = (e as CustomEvent<{ phase: WalletPhase }>).detail.phase;
      setPhase(next === "done" || next === "error" ? "idle" : next);
    };
    window.addEventListener(WALLET_EVENT, onPhase);
    return () => {
      p?.removeListener?.("accountsChanged", onAccounts);
      window.removeEventListener(WALLET_EVENT, onPhase);
    };
  }, [refresh]);

  const connect = async () => {
    setError("");
    try {
      if (chainId != null) await ensureChain(chainId, rpcUrl);
      setAccount(await connectWallet(address));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      await refresh();
    }
  };

  if (!hasProvider) {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-[#142030]/20 px-2.5 py-1.5 text-[11px] text-[#142030]/55"
        title={t("wallet.noneTitle")}
      >
        <Wallet className="h-3.5 w-3.5" strokeWidth={1.75} />
        {t("wallet.none")}
      </span>
    );
  }

  const matches = sameAddress(account, address);
  const label =
    phase === "sign"
      ? t("wallet.signing")
      : phase === "mining"
        ? t("wallet.mining")
        : matches
          ? shortAddr(address)
          : account
            ? t("wallet.mismatch")
            : t("wallet.connect");

  const quiet = matches && phase === "idle" && !error;
  if (quiet) {
    return (
      <button
        type="button"
        onClick={connect}
        title={t("wallet.connectedTitle", { addr: address })}
        aria-label={t("wallet.connectedTitle", { addr: shortAddr(address) })}
        className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-md border border-[#142030]/12 bg-white text-[#0D6A5B] transition-colors hover:bg-[#E4E8ED]"
      >
        <Wallet className="h-4 w-4" strokeWidth={1.75} />
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={connect}
      title={error || (matches ? t("wallet.connectedTitle", { addr: address }) : t("wallet.selectTitle", { addr: address }))}
      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px] font-semibold transition-colors cursor-pointer ${
        matches && phase === "idle"
          ? "border-[#142030]/12 bg-white text-[#142030]"
          : "border-[#2C5584]/45 bg-[#F9EED9] text-[#8A5300] hover:bg-[#F9EED9]"
      }`}
    >
      <Wallet className="h-3.5 w-3.5" strokeWidth={1.75} />
      <span className={matches && phase === "idle" ? "font-mono" : ""}>{label}</span>
    </button>
  );
}
