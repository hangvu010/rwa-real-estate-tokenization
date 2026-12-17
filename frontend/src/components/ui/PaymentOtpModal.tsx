"use client";

import { useEffect, useRef, useState } from "react";
import { KeyRound, Mail, ShieldCheck, X } from "lucide-react";
import { api, ApiError, type OtpAnswer, type OtpTicket } from "@/lib/api";
import { friendlyError, usdc } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";

export type OtpRequest = { tx_type: "PRIMARY_BUY" | "MARKET_BUY" | "OFFERING_SUBSCRIBE"; target_id: number; amount: string };

/**
 * Email OTP step before a payment.
 */
export function PaymentOtpModal({
  request,
  onConfirm,
  onClose,
}: {
  request: OtpRequest;
  onConfirm: (otp: OtpAnswer) => Promise<void>;
  onClose: () => void;
}) {
  const { lang, t } = useLanguage();
  const [ticket, setTicket] = useState<OtpTicket | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(0);

  const send = async () => {
    setError(null);
    setBusy(true);
    try {
      const nextTicket = await api.requestOtp(request);
      setTicket(nextTicket);
      setCode("");
      setLeft(nextTicket.ttl_seconds);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const requested = useRef(false);
  useEffect(() => {
    if (requested.current) return;
    requested.current = true;
    void send();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!ticket) return;
    const timer = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(timer);
  }, [ticket]);

  const confirm = async () => {
    if (!ticket) return;
    setError(null);
    setBusy(true);
    try {
      await onConfirm({ otp_id: ticket.otp_id, otp_code: code.trim() });
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const mm = String(Math.floor(left / 60)).padStart(2, "0");
  const ss = String(left % 60).padStart(2, "0");
  const timeStr = `${mm}:${ss}`;

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#142030]/65 p-4 backdrop-blur-[2px]"
      onClick={(e) => e.target === e.currentTarget && !busy && onClose()}
      onKeyDown={(e) => e.key === "Escape" && !busy && onClose()}
    >
      <div role="dialog" aria-modal="true" className="w-full max-w-md overflow-hidden rounded-lg border border-[#142030]/15 bg-white shadow-[0_24px_60px_-16px_rgba(20,32,48,0.45)]">
        <div className="flex items-center justify-between border-b border-[#142030]/10 bg-[#F7F9FA] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-[#142030]/10 text-[#142030]">
              <ShieldCheck className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-[#142030]">{t("otp.title")}</h3>
              <p className="text-[11px] text-[#142030]/55">{t("otp.subtitle")}</p>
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

        <div className="space-y-4 px-5 py-4 text-[13px]">
          {ticket && (
            <div className="rounded-md border border-[#142030]/12 bg-[#EEF1F4]/70 px-3.5 py-2.5">
              <div className="font-semibold text-[#142030]">{ticket.summary}</div>
              <div className="mt-0.5 text-xs text-[#142030]/65">
                {t("otp.paying")} <b className="text-[#142030] tabular-nums">{usdc(ticket.cost, true, lang)}</b>
              </div>
            </div>
          )}

          {ticket && ticket.delivery === "smtp" && (
            <div className="flex items-start gap-2 text-xs text-[#142030]/75">
              <Mail className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#2C5584]" strokeWidth={1.75} />
              <span>
                {t("otp.sentSmtp", {
                  email: ticket.email_masked ?? "",
                  time: timeStr,
                  max: ticket.max_attempts,
                })}
              </span>
            </div>
          )}

          {ticket && ticket.delivery === "lab" && (
            <div className="rounded-md border border-[#2C5584]/35 bg-[#F9EED9] px-3.5 py-2.5 text-xs text-[#8A5300]">
              <div className="font-semibold">{t("otp.demoBannerTitle")}</div>
              <div className="mt-0.5">
                {t("otp.demoBannerBody", {
                  email: ticket.email_masked ?? "",
                  shown: ticket.lab_code ? t("otp.demoShownSuffix") : "",
                  time: timeStr,
                })}
              </div>
              {ticket.lab_code && (
                <div className="mt-1.5 font-mono text-base font-bold tracking-[0.3em] text-[#142030]">
                  {ticket.lab_code}
                </div>
              )}
            </div>
          )}

          <label className="block">
            <span className="label">{t("otp.codeLabel")}</span>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-[#142030]/40" strokeWidth={1.75} />
              <input
                className="input pl-8 font-mono tracking-[0.3em]"
                inputMode="numeric"
                autoFocus
                maxLength={6}
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                onKeyDown={(e) => e.key === "Enter" && code.length === 6 && void confirm()}
                placeholder="••••••"
              />
            </div>
          </label>

          {error && <div className="rounded-md bg-[#FBE7E4] px-3 py-2 text-xs text-[#AD2417]">{error}</div>}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-[#142030]/10 bg-[#F7F9FA] px-5 py-3">
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => void send()}>
            {t("otp.resend")}
          </button>
          <div className="flex gap-2">
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onClose}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy || !ticket || code.length !== 6 || left === 0}
              onClick={() => void confirm()}
            >
              {busy ? t("otp.processing") : t("otp.confirmPay")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Wraps a buy call: when the account needs OTP (backend /payments/config, or a 428 reply)
 * it opens the modal first and retries with the code. Returns the modal element to render.
 */
export function usePaymentOtp() {
  const [pending, setPending] = useState<{
    request: OtpRequest;
    pay: (otp: OtpAnswer) => Promise<void>;
  } | null>(null);

  const guard = async (request: OtpRequest, pay: (otp?: OtpAnswer) => Promise<void>) => {
    let required = false;
    try {
      required = (await api.paymentConfig()).otp_required;
    } catch {
      required = false;
    }
    if (!required) {
      try {
        await pay(undefined);
        return;
      } catch (err) {
        if (!(err instanceof ApiError) || err.status !== 428) throw err;
      }
    }
    setPending({
      request,
      pay: async (otp) => {
        await pay(otp);
        setPending(null);
      },
    });
  };

  const modal = pending ? (
    <PaymentOtpModal request={pending.request} onConfirm={pending.pay} onClose={() => setPending(null)} />
  ) : null;

  return { guard, modal };
}
