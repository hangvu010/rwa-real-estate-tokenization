"use client";

import { FormEvent, useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type DisclosureItem, type DisclosureVerifyResult } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const PERIODIC_KINDS = [
  "monthly_operations",
  "quarterly_finance",
  "annual_audited",
  "annual_valuation",
] as const;

const EXTRAORDINARY_KINDS = [
  "vacancy",
  "damage",
  "litigation",
  "valuation_change",
  "manager_change",
  "other",
] as const;

async function sha256Hex(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function kindLabel(t: (k: string, fb: string) => string, kind: string) {
  return t(`disc.kind.${kind}`, kind);
}

function statusLabel(t: (k: string, fb: string) => string, status: string) {
  if (status === "draft") return t("disc.status.draft", "Nháp");
  if (status === "published") return t("disc.status.published", "Đã công bố");
  return status;
}

function verifyLabel(t: (k: string, fb: string) => string, res: DisclosureVerifyResult): string {
  if (res.offline) return t("disc.verifyOffline", "Chưa thể đối chiếu với sổ cái (offline)");
  return res.matched
    ? t("disc.verifyOk", "Hash khớp sổ cái")
    : t("disc.verifyFail", "Hash không khớp hoặc chưa neo");
}

const HEX64 = /^[0-9a-f]{64}$/;

export function DisclosuresWorkspace() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const [assetId, setAssetId] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [category, setCategory] = useState<"periodic" | "extraordinary">("periodic");
  const [verifyMsg, setVerifyMsg] = useState<Record<number, string>>({});

  const assetsQ = useData(
    () =>
      api.listAssets().then((rows) =>
        rows.filter((a) => {
          if (!a.token_address) return false;
          if (user?.role_label === "issuer" && user.id != null) {
            return a.issuer_id === user.id;
          }
          return true;
        }),
      ),
    fail,
    user?.id ?? 0,
  );
  const assets = useMemo(
    () => (assetsQ.data ?? []).map((a) => ({ id: a.id, title: a.title || a.symbol || `#${a.id}` })),
    [assetsQ.data],
  );

  const listQ = useData(
    () => (assetId == null ? Promise.resolve([] as DisclosureItem[]) : api.listDisclosures(assetId)),
    (e) => setErr(friendlyError(e)),
    assetId ?? 0,
  );
  const dueQ = useData(
    () => (assetId == null ? Promise.resolve(null) : api.disclosureDue(assetId).catch(() => null)),
    () => undefined,
    assetId ?? 0,
  );

  const kinds = category === "periodic" ? PERIODIC_KINDS : EXTRAORDINARY_KINDS;

  async function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const file = fd.get("file");
    setErr("");
    await run("create-disc", async () => {
      try {
        let fileSha = String(fd.get("file_sha256") || "").trim().toLowerCase().replace(/^0x/, "");
        let fileUri = String(fd.get("file_uri") || "").trim();
        if (file instanceof File && file.size > 0) {
          fileSha = await sha256Hex(file);
          if (!fileUri) fileUri = `local://${file.name}`;
        }
        if (!HEX64.test(fileSha)) {
          setErr(t("disc.needHash", "Cần tệp hoặc SHA-256 (64 hex)"));
          return;
        }
        await api.createDisclosure(assetId, {
          category,
          kind: String(fd.get("kind") || ""),
          title: String(fd.get("title") || "").trim(),
          body: String(fd.get("body") || ""),
          period: String(fd.get("period") || "").trim() || null,
          file_sha256: fileSha,
          file_uri: fileUri,
          halt_trading: category === "extraordinary" && fd.get("halt_trading") === "on",
        });
        notify(t("disc.draftCreated", "Đã tạo bản nháp công bố"));
        form.reset();
        setCategory("periodic");
        await Promise.all([listQ.reload(), dueQ.reload()]);
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onPublish(id: number) {
    setErr("");
    await run(`pub-${id}`, async () => {
      try {
        const row = await api.publishDisclosure(id);
        notify(
          row.halt_trading
            ? t("disc.publishedHalt", "Đã công bố và tạm dừng giao dịch")
            : t("disc.published", "Đã công bố trên sổ cái"),
        );
        await listQ.reload();
        await dueQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onVerify(id: number) {
    await run(`ver-${id}`, async () => {
      try {
        const res = await api.verifyDisclosure(id);
        const msg = verifyLabel(t, res);
        setVerifyMsg((m) => ({ ...m, [id]: msg }));
        notify(msg);
      } catch (ex) {
        setVerifyMsg((m) => ({ ...m, [id]: friendlyError(ex) }));
      }
    });
  }

  return (
    <div className="ds-stack" style={{ gap: 20 }}>
      <header className="ds-page-head">
        <div>
          <h1>{t("disc.title", "Công bố thông tin")}</h1>
          <p className="ds-muted">{t("disc.subtitle", "Báo cáo định kỳ và công bố bất thường trên sổ cái.")}</p>
        </div>
      </header>

      <section className="ds-panel">
        <div className="ds-panel-body" style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
          <label className="ds-field" style={{ minWidth: 220 }}>
            <span>{t("disc.pickAsset", "Tài sản")}</span>
            <select
              className="ds-input"
              value={assetId ?? ""}
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">{t("disc.pickAssetOpt", "— chọn tài sản —")}</option>
              {assets.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </label>
        </div>
      </section>

      {err ? <p className="ds-error">{err}</p> : null}

      {assetId != null && (dueQ.data?.due?.length ?? 0) > 0 ? (
        <section className="ds-panel">
          <div className="ds-panel-head">
            <h2>{t("disc.dueTitle", "Báo cáo định kỳ còn thiếu")}</h2>
          </div>
          <div className="ds-panel-body">
            <ul className="ds-check">
              {dueQ.data!.due.map((d) => (
                <li key={`${d.kind}-${d.period}`}>
                  <Tag tone="action">{kindLabel(t, d.kind)}</Tag>
                  <span className="num">{d.period}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {assetId != null ? (
        <section className="ds-panel">
          <div className="ds-panel-head">
            <h2>{t("disc.createTitle", "Tạo công bố")}</h2>
          </div>
          <form className="ds-panel-body ds-stack" onSubmit={onCreate}>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              <label className="ds-field">
                <span>{t("disc.category", "Loại")}</span>
                <select
                  className="ds-input"
                  value={category}
                  onChange={(e) => setCategory(e.target.value as "periodic" | "extraordinary")}
                >
                  <option value="periodic">{t("disc.cat.periodic", "Định kỳ")}</option>
                  <option value="extraordinary">{t("disc.cat.extraordinary", "Bất thường")}</option>
                </select>
              </label>
              <label className="ds-field">
                <span>{t("disc.kind", "Phân loại")}</span>
                <select className="ds-input" name="kind" key={category} required>
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {kindLabel(t, k)}
                    </option>
                  ))}
                </select>
              </label>
              {category === "periodic" ? (
                <label className="ds-field">
                  <span>{t("disc.period", "Kỳ (YYYY-MM / YYYY-Qn / YYYY)")}</span>
                  <input className="ds-input" name="period" placeholder="2026-12" required />
                </label>
              ) : null}
            </div>
            <label className="ds-field">
              <span>{t("disc.titleField", "Tiêu đề")}</span>
              <input className="ds-input" name="title" required maxLength={256} />
            </label>
            <label className="ds-field">
              <span>{t("disc.body", "Nội dung")}</span>
              <textarea className="ds-input" name="body" rows={4} />
            </label>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              <label className="ds-field">
                <span>{t("disc.file", "Tệp đính kèm")}</span>
                <input className="ds-input" name="file" type="file" />
              </label>
              <label className="ds-field" style={{ flex: 1, minWidth: 200 }}>
                <span>{t("disc.sha", "SHA-256 (nếu không tải tệp)")}</span>
                <input className="ds-input num" name="file_sha256" placeholder="64 hex" />
              </label>
              <label className="ds-field" style={{ flex: 1, minWidth: 160 }}>
                <span>{t("disc.uri", "URI / CID")}</span>
                <input className="ds-input" name="file_uri" placeholder="ipfs://…" />
              </label>
            </div>
            {category === "extraordinary" ? (
              <label className="ds-check-inline" style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input type="checkbox" name="halt_trading" />
                <span>{t("disc.halt", "Tạm dừng giao dịch thứ cấp")}</span>
              </label>
            ) : null}
            <button className="ds-btn ds-btn-primary" type="submit" disabled={busy === "create-disc"}>
              {busy === "create-disc" ? t("common.loading", "Đang tải…") : t("disc.createBtn", "Lưu nháp")}
            </button>
          </form>
        </section>
      ) : null}

      {assetId != null ? (
        <section className="ds-panel">
          <div className="ds-panel-head">
            <h2>{t("disc.listTitle", "Danh sách công bố")}</h2>
          </div>
          <div className="ds-panel-body">
            {(listQ.data ?? []).length === 0 ? (
              <p className="ds-faint">{t("disc.empty", "Chưa có công bố.")}</p>
            ) : (
              <div className="ds-table-wrap">
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("disc.col.kind", "Loại")}</th>
                      <th>{t("disc.col.title", "Tiêu đề")}</th>
                      <th>{t("disc.col.period", "Kỳ")}</th>
                      <th>{t("disc.col.status", "Trạng thái")}</th>
                      <th>{t("disc.col.hash", "Hash / tx")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {(listQ.data ?? []).map((row) => (
                      <tr key={row.id}>
                        <td>
                          <Tag tone={row.category === "extraordinary" ? "action" : "review"}>
                            {row.category === "extraordinary"
                              ? t("disc.badge.extraordinary", "Bất thường")
                              : t("disc.badge.periodic", "Định kỳ")}
                          </Tag>{" "}
                          <span className="ds-muted">{kindLabel(t, row.kind)}</span>
                        </td>
                        <td>
                          <strong>{row.title}</strong>
                          {row.halt_trading ? (
                            <span className="block ds-faint">{t("disc.haltedTag", "Có tạm dừng GD")}</span>
                          ) : null}
                        </td>
                        <td className="num">{row.period || "—"}</td>
                        <td>
                          <Tag tone={row.status === "published" ? "good" : "neutral"}>
                            {statusLabel(t, row.status)}
                          </Tag>
                        </td>
                        <td>
                          <span className="ds-hash num">{shortAddr(`0x${row.file_sha256}`)}</span>
                          {row.registry_tx ? (
                            <span className="block ds-hash num">tx {shortAddr(row.registry_tx)}</span>
                          ) : (
                            <span className="block ds-faint">{t("disc.noTx", "Chưa neo")}</span>
                          )}
                          {verifyMsg[row.id] ? <span className="block ds-muted">{verifyMsg[row.id]}</span> : null}
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {row.status === "draft" ? (
                            <button
                              className="ds-btn ds-btn-secondary"
                              type="button"
                              disabled={busy === `pub-${row.id}`}
                              onClick={() => void onPublish(row.id)}
                            >
                              {t("disc.publishBtn", "Công bố")}
                            </button>
                          ) : (
                            <button
                              className="ds-btn ds-btn-secondary"
                              type="button"
                              disabled={busy === `ver-${row.id}`}
                              onClick={() => void onVerify(row.id)}
                            >
                              {t("disc.verifyBtn", "Đối chiếu hash")}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      ) : null}
    </div>
  );
}
