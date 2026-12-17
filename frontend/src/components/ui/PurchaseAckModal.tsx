"use client";

import { useEffect, useState } from "react";
import { FileSignature, X } from "lucide-react";
import { api, type AckTypedData } from "@/lib/api";
import { friendlyError, shortAddr, tokens, usdc } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";

type AckRequest = { assetId: number; amount: string; symbol: string };

/**
 * Digital signature confirmation before a primary buy: the investor confirms having read the legal
 * deed signed by Issuer + Compliance, for this amount and price.
 */
export function PurchaseAckModal({
  request,
  onSigned,
  onClose,
}: {
  request: AckRequest;
  onSigned: () => Promise<void>;
  onClose: () => void;
}) {
  const { lang, t } = useLanguage();
  const [typed, setTyped] = useState<AckTypedData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [agree, setAgree] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .ackTypedData(request.assetId, request.amount)
      .then((res) => alive && setTyped(res))
      .catch((err) => alive && setError(friendlyError(err)));
    return () => {
      alive = false;
    };
  }, [request.assetId, request.amount]);

  const sign = async () => {
    setError(null);
    setBusy(true);
    try {
      await api.acknowledgePurchase(request.assetId, request.amount);
      await onSigned();
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const m = typed?.typed_data.message;

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#142030]/65 p-4 backdrop-blur-[2px]"
      onClick={(e) => e.target === e.currentTarget && !busy && onClose()}
      onKeyDown={(e) => e.key === "Escape" && !busy && onClose()}
    >
      <div role="dialog" aria-modal="true" className="w-full max-w-lg overflow-hidden rounded-lg border border-[#142030]/15 bg-white shadow-[0_24px_60px_-16px_rgba(20,32,48,0.45)]">
        <div className="flex items-center justify-between border-b border-[#142030]/10 bg-[#F7F9FA] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-[#142030]/10 text-[#142030]">
              <FileSignature className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-[#142030]">{t("ack.title")}</h3>
              <p className="text-[11px] text-[#142030]/55">{t("ack.subtitle")}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label={t("common.close")}
            className="rounded-lg p-1.5 text-[#142030]/45 hover:bg-[#E4E8ED]/70 hover:text-[#142030]"
          >
            <X className="h-4 w-4" strokeWidth={1.75} />
          </button>
        </div>

        <div className="space-y-3 px-5 py-4 text-[13px]">
          {!typed && !error && <div className="text-[#142030]/60">{t("ack.loading")}</div>}
          {typed && m && (
            <>
              <div className="rounded-md border border-[#142030]/12 bg-[#EEF1F4]/70 px-3.5 py-2.5">
                <div className="font-semibold text-[#142030]">
                  {t("ack.summary", {
                    amount: tokens(String(m.amount), "", lang),
                    symbol: request.symbol,
                    price: usdc(String(m.pricePerToken), true, lang),
                  })}
                </div>
                <div className="mt-0.5 text-xs text-[#142030]/65">
                  {t("ack.deedInfo", { file: typed.deed.filename })}
                </div>
              </div>
              <label className="flex items-start gap-2 text-xs text-[#142030]/80">
                <input type="checkbox" className="mt-0.5" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
                <span>{t("ack.checkbox")}</span>
              </label>
              <p className="text-[11px] text-[#142030]/55">{t("ack.demoNote")}</p>
              <details className="rounded-md border border-[#142030]/10 px-3.5 py-2 text-[11px] text-[#142030]/75">
                <summary className="cursor-pointer font-medium text-[#2C5584] hover:text-[#142030]">
                  {t("common.technicalDetails")}
                </summary>
                <dl className="mono mt-2 grid grid-cols-[120px_1fr] gap-x-2 gap-y-1 break-all">
                  <dt className="text-[#142030]/50">domain</dt>
                  <dd>
                    {typed.typed_data.domain.name} v{typed.typed_data.domain.version} · ID {typed.typed_data.domain.chainId}
                  </dd>
                  <dt className="text-[#142030]/50">contract</dt>
                  <dd>{typed.typed_data.domain.verifyingContract}</dd>
                  <dt className="text-[#142030]/50">documentHash</dt>
                  <dd>{String(m.documentHash)}</dd>
                  <dt className="text-[#142030]/50">nonce · deadline</dt>
                  <dd>
                    {String(m.nonce)} · {new Date(Number(m.deadline) * 1000).toLocaleTimeString(lang === "en" ? "en-US" : "vi-VN")}
                  </dd>
                  <dt className="text-[#142030]/50">digest</dt>
                  <dd>{typed.digest}</dd>
                  <dt className="text-[#142030]/50">{t("sig.signerLabel")}</dt>
                  <dd>{shortAddr(typed.signer)}</dd>
                </dl>
              </details>
            </>
          )}
          {error && <div className="rounded-md bg-[#FBE7E4] px-3 py-2 text-xs text-[#AD2417]">{error}</div>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#142030]/10 bg-[#F7F9FA] px-5 py-3">
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="button" className="btn btn-sm" disabled={busy || !typed || !agree} onClick={() => void sign()}>
            {busy ? t("ack.signing") : t("ack.submit")}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Opens the confirmation modal; `next` (usually the OTP + pay step) runs after a valid signature. */
export function usePurchaseAck() {
  const [pending, setPending] = useState<{ request: AckRequest; next: () => Promise<void> } | null>(null);

  const guard = (request: AckRequest, next: () => Promise<void>) => setPending({ request, next });

  const modal = pending ? (
    <PurchaseAckModal
      request={pending.request}
      onSigned={async () => {
        const next = pending.next;
        setPending(null);
        await next();
      }}
      onClose={() => setPending(null)}
    />
  ) : null;

  return { guard, modal };
}
