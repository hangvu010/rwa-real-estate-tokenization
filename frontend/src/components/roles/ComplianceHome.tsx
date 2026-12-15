"use client";

import Link from "next/link";
import { useState } from "react";
import { FileSignature } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { api } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function ComplianceHome() {
  const { notify, fail } = useShell();
  const pending = useData(api.pendingKyc, fail);
  const wallets = useData(api.labWallets, fail);
  // Documents the issuer signed (EIP-712) that still wait for the compliance countersignature.
  const reviews = useData(api.pendingReview, fail);
  const { busy, run } = useBusy();
  // Nationality picked before approving / whitelisting (key: "k<kycId>" or "w<userId>").
  // No silent default: compliance must choose, except when a wallet that is already
  // whitelisted is re-approved, where the stored on-chain nationality is prefilled.
  const [foreign, setForeign] = useState<Record<string, boolean>>({});
  const [tiers, setTiers] = useState<Record<string, 1 | 2>>({});
  // Full CCCD, decrypted on demand by the backend (audited as revealCccd).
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
        aria-label="Quốc tịch"
        value={value === undefined ? "" : value ? "1" : "0"}
        onChange={(e) => setForeign((m) => ({ ...m, [key]: e.target.value === "1" }))}
      >
        <option value="" disabled>
          Chọn quốc tịch
        </option>
        <option value="0">Việt Nam</option>
        <option value="1">Nước ngoài</option>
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
        title="KYC & whitelist"
        subtitle="Duyệt hồ sơ, whitelist ví on-chain. OCR chỉ gợi ý — bạn quyết định. PII (CCCD) chỉ lưu off-chain, mã hóa AES-256-GCM, không lên IPFS/chain."
        actions={
          <Link href="/dashboard/review" className="ds-btn ds-btn-secondary ds-btn-sm">
            Mở hàng đợi đầy đủ (Selfie, Bảng hỏi, Ví liên kết)
          </Link>
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-2"
          title="Hồ sơ chờ duyệt"
          actions={pending.data && pending.data.length > 0 ? <Badge tone="warn">{pending.data.length}</Badge> : null}
          flush
        >
          {!pending.data ? (
            <Empty>Đang tải…</Empty>
          ) : pending.data.length === 0 ? (
            <Empty>Không có hồ sơ chờ</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {pending.data.map((k) => (
                <li key={k.id} className="flex flex-col gap-2 px-4 py-3">
                  <div className="min-w-0 break-words">
                    <div className="truncate font-medium">{k.full_name}</div>
                    <div className="text-xs text-[var(--muted)]">
                      {k.user?.username} · CCCD{" "}
                      <span className="mono" data-no-i18n="true">
                        {revealed[k.id] ?? k.id_number}
                      </span>
                      {!revealed[k.id] && (
                        <button
                          type="button"
                          className="ml-1.5 font-medium text-[var(--accent)] hover:underline"
                          disabled={busy === `id-${k.id}`}
                          onClick={() => void reveal(k.id)}
                          title="Giải mã CCCD (AES-256-GCM); thao tác được ghi nhật ký kiểm toán"
                        >
                          {busy === `id-${k.id}` ? "…" : "Xem CCCD"}
                        </button>
                      )}
                    </div>
                    {k.ocr && (
                      <div className="mt-1 text-[11px]">
                        <span className="text-[var(--muted)]">
                          OCR {k.ocr.engine} · tin cậy {k.ocr.confidence.toFixed(0)}%
                          {k.ocr.qr_ok ? " · QR đạt" : ""}
                          {k.ocr.mrz_ok ? " · MRZ đạt" : ""}
                        </span>
                        {(k.ocr.warnings || []).length > 0 ? (
                          <ul className="mt-0.5 list-disc pl-4 break-words text-[#AD2417]">
                            {k.ocr.warnings.map((w) => (
                              <li key={w.code}>{w.message}</li>
                            ))}
                          </ul>
                        ) : (
                          <div className="text-[#0D6A5B]">Không có lệch mặt trước / MRZ</div>
                        )}
                        {k.ocr.fields_hash && (
                          <div className="mono mt-0.5 break-all text-[var(--muted)]" data-no-i18n="true">
                            fieldsHash {k.ocr.fields_hash}
                          </div>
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
                      title="Đổi bậc KYC trước khi duyệt"
                    >
                      Bậc {tiers[`k${k.id}`] ?? 1}
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy === `ok-${k.id}` || chosen(`k${k.id}`, k.verified ? k.foreign : undefined) === undefined}
                      title={chosen(`k${k.id}`, k.verified ? k.foreign : undefined) === undefined ? "Chọn quốc tịch trước khi duyệt" : undefined}
                      onClick={() => {
                        const f = chosen(`k${k.id}`, k.verified ? k.foreign : undefined);
                        if (f === undefined) return;
                        const tier = tiers[`k${k.id}`] ?? 1;
                        void act(`ok-${k.id}`, () => api.approveKyc(k.id, f, tier), `Đã duyệt ${k.full_name}`);
                      }}
                    >
                      Duyệt
                    </button>
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy === `no-${k.id}`}
                      onClick={() => void act(`no-${k.id}`, () => api.rejectKyc(k.id), `Đã từ chối ${k.full_name}`)}
                    >
                      Từ chối
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="lg:col-span-3" title="Whitelist on-chain" flush>
          {!wallets.data ? (
            <Empty>Đang tải…</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Ví</th>
                  <th>Vai trò</th>
                  <th>Quốc tịch</th>
                  <th>Trạng thái</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {traders.map((w) => (
                  <tr key={w.id}>
                    <td>
                      <Who name={w.display_name} address={w.address} />
                    </td>
                    <td>{ROLE_LABEL[w.role_label] ?? w.role_label}</td>
                    <td>{w.verified ? (w.foreign ? <Badge tone="warn">Nước ngoài</Badge> : "Việt Nam") : pick(`w${w.id}`)}</td>
                    <td>{w.verified ? <Badge tone="ok">Đã whitelist</Badge> : <Badge>Chưa</Badge>}</td>
                    <td className="text-right">
                      {w.verified ? (
                        <button
                          className="btn btn-danger btn-sm"
                          disabled={busy === `rm-${w.id}`}
                          onClick={() =>
                            void act(`rm-${w.id}`, () => api.unwhitelistLabWallet(w.id), `Đã gỡ ${w.display_name}`)
                          }
                        >
                          Gỡ
                        </button>
                      ) : (
                        <button
                          className="btn btn-sm"
                          disabled={busy === `wl-${w.id}` || chosen(`w${w.id}`) === undefined}
                          title={chosen(`w${w.id}`) === undefined ? "Chọn quốc tịch trước khi whitelist" : undefined}
                          onClick={() => {
                            const f = chosen(`w${w.id}`);
                            if (f === undefined) return;
                            void act(`wl-${w.id}`, () => api.whitelistLabWallet(w.id, f), `Đã whitelist ${w.display_name}`);
                          }}
                        >
                          Whitelist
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
              <FileSignature className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} /> Hồ sơ pháp lý chờ thẩm định (EIP-712)
            </span>
          }
          actions={reviews.data && reviews.data.length > 0 ? <Badge tone="warn">{reviews.data.length}</Badge> : null}
          flush
        >
          {!reviews.data ? (
            <Empty>Đang tải…</Empty>
          ) : reviews.data.length === 0 ? (
            <Empty>Không có hồ sơ nào chờ ký thẩm định</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th>Tệp</th>
                  <th>Issuer đã ký</th>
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
                      {r.issuer_signed_at ? new Date(r.issuer_signed_at).toLocaleString() : "—"}
                    </td>
                    <td className="text-right">
                      <Link className="btn btn-sm" href={`/dashboard/assets/${r.asset_id}`}>
                        Xem & ký thẩm định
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
