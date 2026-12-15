"use client";

import { useCallback, useEffect, useState } from "react";
import { Wallet } from "lucide-react";
import { shortAddr } from "@/lib/format";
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
 * Header chip for investors: which browser-wallet account is connected, whether it is the account's
 * wallet, and "waiting for signature" while a transaction is pending in the wallet.
 */
export function WalletChip({ address, chainId, rpcUrl }: { address: string; chainId: number | null; rpcUrl?: string }) {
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
        title="Nhà đầu tư tự ký giao dịch: hãy cài MetaMask và nhập ví của tài khoản này"
      >
        <Wallet className="h-3.5 w-3.5" strokeWidth={1.75} />
        Chưa có ví
      </span>
    );
  }

  const matches = sameAddress(account, address);
  const label =
    phase === "sign" ? "Chờ ký trong ví…" : phase === "mining" ? "Đang vào khối…" : matches ? shortAddr(address) : account ? "Ví khác tài khoản" : "Kết nối ví";

  // Connected and idle: the account card beside it already shows the address, so stay icon-sized.
  const quiet = matches && phase === "idle" && !error;
  if (quiet) {
    return (
      <button
        type="button"
        onClick={connect}
        title={`Ví ${address} đã kết nối`}
        aria-label={`Ví ${shortAddr(address)} đã kết nối`}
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
      title={error || (matches ? `Ví ${address} đã kết nối` : `Chọn tài khoản ${address} trong ví`)}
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
