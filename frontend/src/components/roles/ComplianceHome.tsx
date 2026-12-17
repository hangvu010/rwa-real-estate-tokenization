"use client";

import Link from "next/link";
import { useState } from "react";
import { FileSignature } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { isoTime, roleLabel } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function ComplianceHome() {
  const { notify, fail } = useShell();
  const { lang, t } = useLanguage();
  const pending = useData(api.pendingKyc, fail);
  const wallets = useData(api.labWallets, fail);
  const reviews = useData(api.pendingReview, fail);
  const { busy, run } = useBusy();
  const [foreign, setForeign] = useState<Record<string, boolean>>({});
  const [tiers, setTiers] = useState<Record<string, 1 | 2>>({});
  const [revealed, setRevealed] = useState<Record<number, string>>({});

  const reveal = (id: number) =>
    run(`id-${id}`, async () => {
      try {
        const res = await api.revealIdentity(id);
        setRevealed((prev) => ({ ...prev, [id]: res.id_number }));
      } catch (err) {
        fail(err);
      }
    });

  const chosen = (key: string, stored?: boolean | null): boolean | undefined =>
    key in foreign ? foreign[key] : (stored ?? undefined);

  const pick = (key: string, stored?: boolean | null) => {
    const value = chosen(key, stored);
    return (
      <select
        className={`input h-8 w-[8.5rem] py-0 text-xs ${value === undefined ? "text-[var(--muted)]" : ""}`}
        aria-label={t("compHome.nationalityAria")}
        value={value === undefined ? "" : value ? "1" : "0"}
        onChange={(e) => setForeign((m) => ({ ...m, [key]: e.target.value === "1" }))}
      >
        <option value="" disabled>
          {t("compHome.pickNationality")}
        </option>
        <option value="0">{t("compHome.natVn")}</option>
        <option value="1">{t("compHome.natForeign")}</option>
      </select>
    );
  };

  const reloadAll = async () => {
    await Promise.all([pending.reload(), wallets.reload()]);
  };

  const act = (key: string, fn: () => Promise<unknown>, ok: string) =>
    run(key, async () => {
      try {
        await fn();
        notify(ok);
        await reloadAll();
      } catch (e) {
        fail(e);
      }
    });

  const traders = (wallets.data ?? []).filter((w) => w.role_label === "issuer" || w.role_label === "investor");

  return (
    <>
      <PageHeader
        title={t("compHome.title")}
        subtitle={t("compHome.sub")}
        actions={
          <Link href="/dashboard/review" className="ds-btn ds-btn-secondary ds-btn-sm">
            {t("compHome.openFullQueue")}
          </Link>
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-2"
          title={t("compHome.pendingTitle")}
          actions={pending.data && pending.data.length > 0 ? <Badge tone="warn">{pending.data.length}</Badge> : null}
          flush
        >
          {!pending.data ? (
            <Empty>{t("common.loading")}</Empty>
          ) : pending.data.length === 0 ? (
            <Empty>{t("compHome.pendingEmpty")}</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {pending.data.map((k) => (
                <li key={k.id} className="flex flex-col gap-2 px-4 py-3">
                  <div className="min-w-0 break-words">
                    <div className="truncate font-medium">{k.full_name}</div>
                    <div className="text-xs text-[var(--muted)]">
                      {k.user?.username} · CCCD <span className="mono">{revealed[k.id] ?? k.id_number}</span>
                      {!revealed[k.id] && (
                        <button
                          type="button"
                          className="ml-1.5 font-medium text-[var(--accent)] hover:underline"
                          disabled={busy === `id-${k.id}`}
                          onClick={() => void reveal(k.id)}
                          title={t("compHome.revealTitle")}
                        >
                          {busy === `id-${k.id}` ? "…" : t("compHome.revealBtn")}
                        </button>
                      )}
                    </div>
                    {k.ocr && (
                      <div className="mt-1 text-[11px]">
                        <span className="text-[var(--muted)]">
                          {t("compHome.ocrSummary", { pct: k.ocr.confidence.toFixed(0) })}
                          {k.ocr.qr_ok ? t("compHome.ocrQrOk") : ""}
                          {k.ocr.mrz_ok ? t("compHome.ocrMrzOk") : ""}
                        </span>
                        {(k.ocr.warnings || []).length > 0 ? (
                          <ul className="mt-0.5 list-disc pl-4 break-words text-[#AD2417]">
                            {k.ocr.warnings.map((w) => (
                              <li key={w.code}>{w.message}</li>
                            ))}
                          </ul>
                        ) : (
                          <div className="text-[#0D6A5B]">{t("compHome.ocrClean")}</div>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {pick(`k${k.id}`, k.verified ? k.foreign : undefined)}
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        setTiers((prev) => ({
                          ...prev,
                          [`k${k.id}`]: (prev[`k${k.id}`] ?? 1) === 1 ? 2 : 1,
                        }))
                      }
                      title={t("compHome.tierTitle")}
                    >
                      {t("compHome.tierBtn", { tier: tiers[`k${k.id}`] ?? 1 })}
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy === `ok-${k.id}` || chosen(`k${k.id}`, k.verified ? k.foreign : undefined) === undefined}
                      title={
                        chosen(`k${k.id}`, k.verified ? k.foreign : undefined) === undefined
                          ? t("compHome.needNatTitle")
                          : undefined
                      }
                      onClick={() => {
                        const f = chosen(`k${k.id}`, k.verified ? k.foreign : undefined);
                        if (f === undefined) return;
                        const tier = tiers[`k${k.id}`] ?? 1;
                        void act(`ok-${k.id}`, () => api.approveKyc(k.id, f, tier), t("compHome.approvedToast", { name: k.full_name }));
                      }}
                    >
                      {t("compHome.approve")}
                    </button>
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy === `no-${k.id}`}
                      onClick={() =>
                        void act(`no-${k.id}`, () => api.rejectKyc(k.id), t("compHome.rejectedToast", { name: k.full_name }))
                      }
                    >
                      {t("compHome.reject")}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="lg:col-span-3" title={t("compHome.verifiedListTitle")} flush>
          {!wallets.data ? (
            <Empty>{t("common.loading")}</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("compHome.col.wallet")}</th>
                  <th>{t("compHome.col.role")}</th>
                  <th>{t("compHome.col.nationality")}</th>
                  <th>{t("compHome.col.status")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {traders.map((w) => (
                  <tr key={w.id}>
                    <td>
                      <Who name={w.display_name} address={w.address} />
                    </td>
                    <td>{roleLabel(w.role_label, lang)}</td>
                    <td>
                      {w.verified ? (
                        w.foreign ? (
                          <Badge tone="warn">{t("compHome.natForeign")}</Badge>
                        ) : (
                          t("compHome.natVn")
                        )
                      ) : (
                        pick(`w${w.id}`)
                      )}
                    </td>
                    <td>
                      {w.verified ? (
                        <Badge tone="ok">{t("compHome.status.verified")}</Badge>
                      ) : (
                        <Badge>{t("compHome.status.unverified")}</Badge>
                      )}
                    </td>
                    <td className="text-right">
                      {w.verified ? (
                        <button
                          className="btn btn-danger btn-sm"
                          disabled={busy === `rm-${w.id}`}
                          onClick={() =>
                            void act(
                              `rm-${w.id}`,
                              () => api.unwhitelistLabWallet(w.id),
                              t("compHome.revokedToast", { name: w.display_name })
                            )
                          }
                        >
                          {t("compHome.revokeBtn")}
                        </button>
                      ) : (
                        <button
                          className="btn btn-sm"
                          disabled={busy === `wl-${w.id}` || chosen(`w${w.id}`) === undefined}
                          title={chosen(`w${w.id}`) === undefined ? t("compHome.needNatVerify") : undefined}
                          onClick={() => {
                            const f = chosen(`w${w.id}`);
                            if (f === undefined) return;
                            void act(
                              `wl-${w.id}`,
                              () => api.whitelistLabWallet(w.id, f),
                              t("compHome.verifiedToast", { name: w.display_name })
                            );
                          }}
                        >
                          {t("compHome.verifyBtn")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card
          className="lg:col-span-5"
          title={
            <span className="inline-flex items-center gap-2">
              <FileSignature className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} /> {t("compHome.legalReviewTitle")}
            </span>
          }
          actions={reviews.data && reviews.data.length > 0 ? <Badge tone="warn">{reviews.data.length}</Badge> : null}
          flush
        >
          {!reviews.data ? (
            <Empty>{t("common.loading")}</Empty>
          ) : reviews.data.length === 0 ? (
            <Empty>{t("compHome.legalReviewEmpty")}</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("compHome.col.asset")}</th>
                  <th>{t("compHome.col.file")}</th>
                  <th>{t("compHome.col.issuerSigned")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {reviews.data.map((r) => (
                  <tr key={r.document_id}>
                    <td className="font-medium">
                      {r.title} <span className="mono text-xs text-[var(--muted)]">{r.symbol}</span>
                    </td>
                    <td>{r.filename}</td>
                    <td className="text-xs text-[var(--muted)]">
                      {r.issuer_signed_at ? isoTime(r.issuer_signed_at, lang) : "—"}
                    </td>
                    <td className="text-right">
                      <Link className="btn btn-sm" href={`/dashboard/assets/${r.asset_id}`}>
                        {t("compHome.reviewSignBtn")}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
