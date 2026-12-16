"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Who } from "@/components/ui";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, ENFORCEMENT_REASON_CODES, type ForcedTransferLog, type FreezeRow } from "@/lib/api";
import { TOKEN_DECIMALS, shortAddr, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

function roleText(role: string, t: TFn): string {
  const known = ["admin", "compliance", "issuer", "investor", "appraiser", "property_manager", "auditor"];
  return known.includes(role) ? t(`admin.role.${role}`) : role;
}

async function sha256Hex(file: File, unavailableMsg: string): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error(unavailableMsg);
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/** Compliance recovery transfer: lost wallet access, court order, or inheritance. */
function ForcedPage() {
  const { t, lang } = useLanguage();
  const { notify, fail } = useShell();
  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const [assetId, setAssetId] = useState<number | null>(null);
  const [rows, setRows] = useState<FreezeRow[] | null>(null);
  const [log, setLog] = useState<ForcedTransferLog[] | null>(null);
  const [fromId, setFromId] = useState<string>("");
  const [reasonCode, setReasonCode] = useState("LOST_WALLET_RECOVERY");
  const [basisSha, setBasisSha] = useState("");
  const [basisUri, setBasisUri] = useState("");
  const [basisUriTouched, setBasisUriTouched] = useState(false);
  const { busy, run } = useBusy();
  const current = useRef<number | null>(null);
  current.current = assetId;

  const selectedCode = useMemo(
    () => ENFORCEMENT_REASON_CODES.find((c) => c.code === reasonCode),
    [reasonCode],
  );
  const basisRequired = selectedCode?.basis_required ?? true;

  useEffect(() => {
    const first = assets.data?.[0]?.id;
    if (first != null) setAssetId((cur) => cur ?? first);
  }, [assets.data]);

  useEffect(() => {
    if (assetId == null) return;
    let live = true;
    setRows(null);
    setLog(null);
    setFromId("");
    setBasisSha("");
    setBasisUri("");
    setBasisUriTouched(false);
    Promise.all([api.freezes(assetId), api.forcedTransfers(assetId)])
      .then(([r, l]) => {
        if (!live) return;
        setRows(r);
        setLog(l);
      })
      .catch((e) => live && fail(e));
    return () => {
      live = false;
    };
  }, [assetId, fail]);

  const asset = assets.data?.find((a) => a.id === assetId);
  const holders = (rows ?? []).filter((r) => r.role_label === "issuer" || r.role_label === "investor");
  const sources = holders.filter((r) => BigInt(r.balance) > BigInt(0));
  const from = holders.find((r) => String(r.user_id) === fromId);
  const nameOf = (addr?: string) =>
    holders.find((r) => r.address.toLowerCase() === addr?.toLowerCase())?.display_name ?? shortAddr(addr);

  async function onBasisFile(file: File | null) {
    if (!file) {
      setBasisSha("");
      return;
    }
    try {
      setBasisSha(await sha256Hex(file, t("comp.freeze.cryptoUnavailable")));
      if (!basisUriTouched) setBasisUri(`file://${file.name}`);
    } catch (e) {
      fail(e);
    }
  }

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const target = assetId;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const qty = String(fd.get("amount") || "");
    void run("forced", async () => {
      try {
        await api.forcedTransfer({
          asset_id: target,
          from_user_id: Number(fd.get("from")),
          to_user_id: Number(fd.get("to")),
          amount: toRaw(qty, TOKEN_DECIMALS),
          reason_code: reasonCode,
          reason_text: String(fd.get("reason") || ""),
          basis_doc_sha256: basisSha || undefined,
          basis_doc_uri: basisUri || undefined,
        });
        notify(t("comp.forced.notify", { amount: qty, symbol: asset?.symbol ?? "" }));
        form.reset();
        setFromId("");
        setBasisSha("");
        setBasisUri("");
        setBasisUriTouched(false);
        setReasonCode("LOST_WALLET_RECOVERY");
        const [r, l] = await Promise.all([api.freezes(target), api.forcedTransfers(target)]);
        if (current.current === target) {
          setRows(r);
          setLog(l);
        }
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader
        title={t("comp.forced.title")}
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            disabled={busy != null}
            aria-label={t("comp.enf.asset")}
          >
            {(assets.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.title} ({a.symbol})
              </option>
            ))}
          </select>
        }
      />
      <p className="mb-4 max-w-3xl text-sm text-[var(--muted)]">{t("comp.forced.hint")}</p>
      {assets.data && assets.data.length === 0 ? (
        <Card>
          <Empty>{t("comp.enf.noToken")}</Empty>
        </Card>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-3">
          <Card title={t("comp.forced.orderCard")} className="lg:col-span-1">
            <form className="grid gap-3" onSubmit={onSubmit} key={assetId ?? "none"}>
              <Field label={t("comp.forced.fromWallet")}>
                <select
                  className="input"
                  name="from"
                  required
                  value={fromId}
                  onChange={(e) => setFromId(e.target.value)}
                  aria-label={t("comp.forced.fromWallet")}
                >
                  <option value="" disabled>
                    {rows
                      ? sources.length
                        ? t("comp.forced.pickHolding")
                        : t("comp.forced.noHolding")
                      : t("admin.loading")}
                  </option>
                  {sources.map((r) => (
                    <option key={r.user_id} value={r.user_id}>
                      {r.display_name} · {tokens(r.balance, asset?.symbol)}
                      {r.frozen ? ` · ${t("comp.enf.frozenBadge")}` : ""}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t("comp.forced.toWallet")}>
                <select
                  className="input"
                  name="to"
                  required
                  defaultValue=""
                  aria-label={t("comp.forced.toWallet")}
                >
                  <option value="" disabled>
                    {t("comp.forced.pickWallet")}
                  </option>
                  {holders
                    .filter((r) => String(r.user_id) !== fromId)
                    .map((r) => (
                      <option key={r.user_id} value={r.user_id}>
                        {r.display_name} · {roleText(r.role_label, t)}
                        {r.frozen ? ` · ${t("comp.enf.frozenBadge")}` : ""}
                      </option>
                    ))}
                </select>
              </Field>
              <Field
                label={
                  from
                    ? t("comp.forced.amountMax", { max: tokens(from.balance, asset?.symbol) })
                    : t("comp.forced.amount")
                }
              >
                <input
                  className="input"
                  name="amount"
                  required
                  inputMode="decimal"
                  placeholder="10"
                  aria-label={t("comp.forced.amount")}
                />
              </Field>
              <Field label={t("comp.enf.reasonCode")}>
                <select
                  className="input"
                  value={reasonCode}
                  onChange={(e) => setReasonCode(e.target.value)}
                  required
                  aria-label={t("comp.enf.reasonCode")}
                >
                  {ENFORCEMENT_REASON_CODES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {lang === "en" ? c.label_en : c.label_vi}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t("comp.enf.reasonText")}>
                <textarea
                  className="input min-h-20"
                  name="reason"
                  required
                  minLength={reasonCode === "OTHER" ? 20 : 5}
                  maxLength={300}
                  placeholder={t("comp.forced.reasonPlaceholder")}
                  aria-label={t("comp.enf.reasonText")}
                />
              </Field>
              <Field label={t("comp.enf.basisFile")}>
                <input
                  type="file"
                  className="input"
                  onChange={(e) => void onBasisFile(e.target.files?.[0] ?? null)}
                  required={basisRequired && !basisSha}
                  aria-label={t("comp.enf.basisFile")}
                />
              </Field>
              {basisSha && (
                <details className="text-xs text-[var(--muted)]">
                  <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
                  <p className="ds-faint ds-hash mono mt-1" title={basisSha}>
                    {t("admin.docHash")}: {basisSha}
                  </p>
                </details>
              )}
              <Field label={t("comp.enf.basisUri")}>
                <input
                  className="input"
                  value={basisUri}
                  onChange={(e) => {
                    setBasisUriTouched(true);
                    setBasisUri(e.target.value);
                  }}
                  placeholder={t("comp.enf.basisUriPlaceholder")}
                />
              </Field>
              <button
                className="btn btn-danger"
                type="submit"
                disabled={busy === "forced" || !rows || (basisRequired && !basisSha)}
              >
                {busy === "forced" ? t("comp.forced.submitting") : t("comp.forced.submit")}
              </button>
            </form>
          </Card>
          <div className="grid gap-5 lg:col-span-2">
            <Card
              title={
                asset
                  ? t("comp.forced.balancesAsset", { symbol: asset.symbol })
                  : t("comp.forced.balances")
              }
              flush
            >
              {!rows ? (
                <Empty>{t("admin.loading")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("comp.enf.wallet")}</th>
                      <th>{t("comp.enf.role")}</th>
                      <th className="text-right">{t("comp.enf.balance")}</th>
                      <th>{t("comp.enf.status")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {holders.map((r) => (
                      <tr key={r.user_id}>
                        <td>
                          <Who name={r.display_name} address={r.address} />
                        </td>
                        <td>{roleText(r.role_label, t)}</td>
                        <td className="text-right tabular-nums">{tokens(r.balance, asset?.symbol)}</td>
                        <td>
                          {r.frozen ? (
                            <Badge tone="bad">{t("comp.enf.frozenBadge")}</Badge>
                          ) : (
                            <Badge tone="ok">{t("comp.enf.activeBadge")}</Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card title={t("comp.forced.logTitle")} flush>
              {!log ? (
                <Empty>{t("admin.loading")}</Empty>
              ) : log.length === 0 ? (
                <Empty>{t("comp.forced.noLog")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("comp.forced.col.time")}</th>
                      <th>{t("comp.forced.col.fromTo")}</th>
                      <th className="text-right">{t("comp.forced.amount")}</th>
                      <th>{t("comp.forced.col.reason")}</th>
                      <th>{t("admin.txId")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {log.map((l) => (
                      <tr key={l.id}>
                        <td className="whitespace-nowrap">
                          {new Date(l.created_at).toLocaleString(lang === "en" ? "en-US" : "vi-VN")}
                        </td>
                        <td>
                          {nameOf(l.from)} → {nameOf(l.to)}
                        </td>
                        <td className="text-right tabular-nums">{tokens(l.amount ?? "0", l.symbol)}</td>
                        <td className="max-w-64">{l.reason}</td>
                        <td className="mono" title={l.tx_hash}>
                          {shortAddr(l.tx_hash)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <ForcedPage />
    </AppShell>
  );
}
