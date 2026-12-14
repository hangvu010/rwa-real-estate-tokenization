"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Who } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import { api, ENFORCEMENT_REASON_CODES, type ForcedTransferLog, type FreezeRow } from "@/lib/api";
import { ROLE_LABEL, TOKEN_DECIMALS, shortAddr, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

async function sha256Hex(file: File): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error("crypto.subtle unavailable");
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/** Compliance recovery (ERC-3643 forcedTransfer): lost key, court order, inheritance. */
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
      setBasisSha(await sha256Hex(file));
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
        const res = await api.forcedTransfer({
          asset_id: target,
          from_user_id: Number(fd.get("from")),
          to_user_id: Number(fd.get("to")),
          amount: toRaw(qty, TOKEN_DECIMALS),
          reason_code: reasonCode,
          reason_text: String(fd.get("reason") || ""),
          basis_doc_sha256: basisSha || undefined,
          basis_doc_uri: basisUri || undefined,
        });
        notify(`${t("enf.forcedNotify", "Đã chuyển cưỡng chế")} ${qty} ${asset?.symbol ?? ""} · tx ${shortAddr(res.tx_hash)}`);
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
        title={t("enf.forcedTitle", "Chuyển giao cưỡng chế")}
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
      <p className="mb-4 max-w-3xl text-sm text-[var(--muted)]">
        {t(
          "enf.forcedHint",
          "Dùng khi nhà đầu tư mất khóa ví, có quyết định của tòa án hoặc thừa kế. Bắt buộc mã lý do và văn bản căn cứ (trừ mã được miễn).",
        )}
      </p>
      {assets.data && assets.data.length === 0 ? (
        <Card>
          <Empty>{t("enf.noToken", "Chưa có token")}</Empty>
        </Card>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-3">
          <Card title={t("enf.forcedOrder", "Lệnh chuyển")} className="lg:col-span-1">
            <form className="grid gap-3" onSubmit={onSubmit} key={assetId ?? "none"}>
              <Field label={t("enf.fromWallet", "Ví nguồn")}>
                <select
                  className="input"
                  name="from"
                  required
                  value={fromId}
                  onChange={(e) => setFromId(e.target.value)}
                  aria-label={t("enf.fromWallet", "Ví nguồn")}
                >
                  <option value="" disabled>
                    {rows
                      ? sources.length
                        ? t("enf.pickHolding", "Chọn ví đang giữ token")
                        : t("enf.noHolding", "Không ví nào giữ token")
                      : t("enf.loading", "Đang tải…")}
                  </option>
                  {sources.map((r) => (
                    <option key={r.user_id} value={r.user_id}>
                      {r.display_name} · {tokens(r.balance, asset?.symbol)}
                      {r.frozen ? ` · ${t("enf.frozenBadge", "đóng băng")}` : ""}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t("enf.toWallet", "Ví nhận")}>
                <select className="input" name="to" required defaultValue="" aria-label={t("enf.toWallet", "Ví nhận")}>
                  <option value="" disabled>
                    {t("enf.pickWallet", "Chọn ví")}
                  </option>
                  {holders
                    .filter((r) => String(r.user_id) !== fromId)
                    .map((r) => (
                      <option key={r.user_id} value={r.user_id}>
                        {r.display_name} · {ROLE_LABEL[r.role_label] ?? r.role_label}
                        {r.frozen ? ` · ${t("enf.frozenBadge", "đóng băng")}` : ""}
                      </option>
                    ))}
                </select>
              </Field>
              <Field
                label={
                  from
                    ? `${t("enf.amount", "Số lượng")} (${t("enf.amountMax", "tối đa")} ${tokens(from.balance, asset?.symbol)})`
                    : t("enf.amount", "Số lượng")
                }
              >
                <input
                  className="input"
                  name="amount"
                  required
                  inputMode="decimal"
                  placeholder="10"
                  aria-label={t("enf.amount", "Số lượng")}
                />
              </Field>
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
                  name="reason"
                  required
                  minLength={reasonCode === "OTHER" ? 20 : 5}
                  maxLength={300}
                  placeholder={t("enf.reasonPlaceholder", "VD: Nhà đầu tư mất khóa ví, đã xác minh danh tính")}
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
              <button
                className="btn btn-danger"
                type="submit"
                disabled={busy === "forced" || !rows || (basisRequired && !basisSha)}
              >
                {busy === "forced" ? t("enf.forcing", "Đang chuyển…") : t("enf.forceSubmit", "Chuyển cưỡng chế")}
              </button>
            </form>
          </Card>
          <div className="grid gap-5 lg:col-span-2">
            <Card title={asset ? `${t("enf.balances", "Số dư")} · ${asset.symbol}` : t("enf.balances", "Số dư")} flush>
              {!rows ? (
                <Empty>{t("enf.loading", "Đang tải…")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("enf.wallet", "Ví")}</th>
                      <th>{t("enf.role", "Vai trò")}</th>
                      <th className="text-right">{t("enf.balance", "Số dư")}</th>
                      <th>{t("enf.status", "Trạng thái")}</th>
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
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card title={t("enf.forcedLog", "Nhật ký chuyển cưỡng chế")} flush>
              {!log ? (
                <Empty>{t("enf.loading", "Đang tải…")}</Empty>
              ) : log.length === 0 ? (
                <Empty>{t("enf.noForced", "Chưa có lệnh nào cho tài sản này")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("enf.time", "Thời gian")}</th>
                      <th>{t("enf.fromTo", "Từ → Đến")}</th>
                      <th className="text-right">{t("enf.amount", "Số lượng")}</th>
                      <th>{t("enf.reasonText", "Lý do")}</th>
                      <th>Tx</th>
                    </tr>
                  </thead>
                  <tbody>
                    {log.map((l) => (
                      <tr key={l.id}>
                        <td className="whitespace-nowrap">{new Date(l.created_at).toLocaleString("vi-VN")}</td>
                        <td>
                          {nameOf(l.from)} → {nameOf(l.to)}
                        </td>
                        <td className="text-right tabular-nums">{tokens(l.amount ?? "0", l.symbol)}</td>
                        <td className="max-w-64">{l.reason}</td>
                        <td className="mono">{shortAddr(l.tx_hash)}</td>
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
