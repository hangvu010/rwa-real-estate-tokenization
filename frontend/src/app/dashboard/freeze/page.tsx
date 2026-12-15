"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Who } from "@/components/ui";
import { KycRevokeCheckbox, KycRevokeResult } from "@/components/KycRevokeOption";
import { useLanguage } from "@/context/LanguageContext";
import { api, ENFORCEMENT_REASON_CODES, type FreezeRow, type KycRevocationResult } from "@/lib/api";
import { ROLE_LABEL, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

async function sha256Hex(file: File): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error("crypto.subtle unavailable");
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function FreezePage() {
  const { t, lang } = useLanguage();
  const { notify, fail } = useShell();
  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const [assetId, setAssetId] = useState<number | null>(null);
  const [rows, setRows] = useState<FreezeRow[] | null>(null);
  const [pending, setPending] = useState<FreezeRow | null>(null);
  const [reasonCode, setReasonCode] = useState("COURT_ORDER");
  const [reasonText, setReasonText] = useState("");
  const [basisSha, setBasisSha] = useState("");
  const [basisUri, setBasisUri] = useState("");
  const [basisUriTouched, setBasisUriTouched] = useState(false);
  const [revokeKyc, setRevokeKyc] = useState(false);
  const [revokeConfirm, setRevokeConfirm] = useState(false);
  const [revokeResult, setRevokeResult] = useState<{ name: string; result: KycRevocationResult } | null>(null);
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
    api
      .freezes(assetId)
      .then((r) => live && setRows(r))
      .catch((e) => live && fail(e));
    return () => {
      live = false;
    };
  }, [assetId, fail]);

  const asset = assets.data?.find((a) => a.id === assetId);
  const holders = (rows ?? []).filter((r) => r.role_label === "issuer" || r.role_label === "investor");

  async function onBasisFile(file: File | null) {
    if (!file) {
      setBasisSha("");
      return;
    }
    try {
      setBasisSha(await sha256Hex(file));
      if (!basisUriTouched) setBasisUri(`file://${file.name}`);
    } catch (e) {
      fail(e);
    }
  }

  function openDialog(r: FreezeRow) {
    setPending(r);
    setReasonCode(r.frozen ? "ERROR_CORRECTION" : "COURT_ORDER");
    setReasonText("");
    setBasisSha("");
    setBasisUri("");
    setBasisUriTouched(false);
    setRevokeKyc(false);
    setRevokeConfirm(false);
  }

  function onConfirm(e: FormEvent) {
    e.preventDefault();
    if (pending == null || assetId == null) return;
    const target = assetId;
    const row = pending;
    if (!row.frozen && revokeKyc && !revokeConfirm) {
      setRevokeConfirm(true);
      return;
    }
    const withRevoke = !row.frozen && revokeKyc;
    void run(`f-${row.user_id}`, async () => {
      const symbol = assets.data?.find((a) => a.id === target)?.symbol ?? "";
      try {
        const res = await api.setFrozen({
          asset_id: target,
          user_id: row.user_id,
          frozen: !row.frozen,
          reason_code: reasonCode,
          reason_text: reasonText,
          basis_doc_sha256: basisSha || undefined,
          basis_doc_uri: basisUri || undefined,
          revoke_kyc: withRevoke || undefined,
        });
        setRevokeResult(res.kyc_revocation ? { name: row.display_name, result: res.kyc_revocation } : null);
        notify(
          `${row.frozen ? t("enf.unfrozen", "Đã mở băng") : t("enf.frozen", "Đã đóng băng")} ${row.display_name} · ${symbol}`,
        );
        setPending(null);
        const fresh = await api.freezes(target);
        if (current.current === target) setRows(fresh);
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader
        title={t("enf.freezeTitle", "Đóng băng tài khoản")}
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            disabled={busy != null}
            aria-label={t("enf.asset", "Tài sản")}
          >
            {(assets.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.title} ({a.symbol})
              </option>
            ))}
          </select>
        }
      />
      {revokeResult && (
        <div className="mb-4 grid gap-1">
          <p className="text-sm">{revokeResult.name}</p>
          <KycRevokeResult result={revokeResult.result} />
        </div>
      )}
      <Card title={asset ? `${asset.title} · ${asset.symbol}` : t("enf.asset", "Tài sản")} flush>
        {assets.data && assets.data.length === 0 ? (
          <Empty>{t("enf.noToken", "Chưa có token")}</Empty>
        ) : !rows ? (
          <Empty>{t("enf.loading", "Đang tải…")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("enf.wallet", "Ví")}</th>
                <th>{t("enf.role", "Vai trò")}</th>
                <th className="text-right">{t("enf.balance", "Số dư")}</th>
                <th>{t("enf.status", "Trạng thái")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {holders.map((r) => (
                <tr key={r.user_id}>
                  <td>
                    <Who name={r.display_name} address={r.address} />
                  </td>
                  <td>{ROLE_LABEL[r.role_label] ?? r.role_label}</td>
                  <td className="text-right tabular-nums">{tokens(r.balance, asset?.symbol)}</td>
                  <td>
                    {r.frozen ? (
                      <Badge tone="bad">{t("enf.frozenBadge", "Đóng băng")}</Badge>
                    ) : (
                      <Badge tone="ok">{t("enf.normalBadge", "Bình thường")}</Badge>
                    )}
                  </td>
                  <td className="text-right">
                    <button
                      className={r.frozen ? "btn btn-sm" : "btn btn-danger btn-sm"}
                      disabled={busy === `f-${r.user_id}`}
                      onClick={() => openDialog(r)}
                    >
                      {busy === `f-${r.user_id}`
                        ? "…"
                        : r.frozen
                          ? t("enf.unfreeze", "Mở băng")
                          : t("enf.freeze", "Đóng băng")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {pending && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-[color-mix(in_srgb,var(--ds-ink)_35%,transparent)] p-4"
          role="dialog"
          aria-modal="true"
          onKeyDown={(e) => {
            if (e.key === "Escape") setPending(null);
          }}
        >
          <form className="ds-panel w-full max-w-lg" onSubmit={onConfirm}>
            <div className="ds-panel-head">
              <h2>
                {pending.frozen ? t("enf.confirmUnfreeze", "Xác nhận mở băng") : t("enf.confirmFreeze", "Xác nhận đóng băng")}
              </h2>
            </div>
            <div className="ds-panel-body grid gap-3">
              <p className="text-sm text-[var(--muted)]">
                {pending.display_name} · {pending.address}
              </p>
              <Field label={t("enf.reasonCode", "Mã lý do")}>
                <select
                  className="input"
                  value={reasonCode}
                  onChange={(e) => setReasonCode(e.target.value)}
                  required
                  aria-label={t("enf.reasonCode", "Mã lý do")}
                >
                  {ENFORCEMENT_REASON_CODES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {lang === "en" ? c.label_en : c.label_vi} ({c.code})
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t("enf.reasonText", "Mô tả")}>
                <textarea
                  className="input min-h-20"
                  value={reasonText}
                  onChange={(e) => setReasonText(e.target.value)}
                  required
                  minLength={reasonCode === "OTHER" ? 20 : 5}
                  maxLength={300}
                  aria-label={t("enf.reasonText", "Mô tả")}
                />
              </Field>
              <Field label={t("enf.basisFile", "Văn bản căn cứ")}>
                <input
                  type="file"
                  className="input"
                  onChange={(e) => void onBasisFile(e.target.files?.[0] ?? null)}
                  required={basisRequired && !basisSha}
                  aria-label={t("enf.basisFile", "Văn bản căn cứ")}
                />
              </Field>
              {basisSha && (
                <p className="ds-faint ds-hash mono text-xs" title={basisSha}>
                  SHA-256 {basisSha}
                </p>
              )}
              {!pending.frozen && (
                <KycRevokeCheckbox
                  id="freeze-revoke-kyc"
                  checked={revokeKyc}
                  disabled={busy != null}
                  onChange={(v) => {
                    setRevokeKyc(v);
                    setRevokeConfirm(false);
                  }}
                />
              )}
              {revokeConfirm && (
                <p
                  role="alert"
                  className="rounded-md border border-[var(--danger)] px-3 py-2 text-sm text-[var(--danger)]"
                >
                  {t(
                    "revoke.confirm",
                    "Xác nhận thu hồi KYC: ví này sẽ bị chặn trên mọi tài sản cho đến khi làm lại KYC. Mở băng sau này không khôi phục KYC. Bấm «Xác nhận thu hồi» để tiếp tục.",
                  )}
                </p>
              )}
              <Field label={t("enf.basisUri", "URI căn cứ (tuỳ chọn)")}>
                <input
                  className="input"
                  value={basisUri}
                  onChange={(e) => {
                    setBasisUriTouched(true);
                    setBasisUri(e.target.value);
                  }}
                  placeholder="ipfs://…"
                />
              </Field>
              <div className="flex justify-end gap-2">
                <button type="button" className="btn btn-ghost" onClick={() => setPending(null)}>
                  {t("enf.cancel", "Huỷ")}
                </button>
                <button
                  type="submit"
                  className={pending.frozen ? "btn" : "btn btn-danger"}
                  disabled={busy === `f-${pending.user_id}` || (basisRequired && !basisSha)}
                >
                  {revokeConfirm ? t("revoke.confirmBtn", "Xác nhận thu hồi") : t("enf.confirm", "Xác nhận")}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <FreezePage />
    </AppShell>
  );
}
