"use client";

import { FormEvent, useMemo, useState } from "react";
import { RefreshCcw } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { useLanguage } from "@/context/LanguageContext";
import { api, type CorporateActionItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, friendlyError, shortAddr, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function ratioPct(x18: string | undefined) {
  try {
    const n = Number(BigInt(x18 || "0")) / 1e18;
    if (!Number.isFinite(n) || n <= 0) return "—";
    return `${(n * 100).toFixed(2)}%`;
  } catch {
    return "—";
  }
}

const STATUS_KEYS: Record<string, string> = {
  pending: "ca.status.pending",
  funding: "ca.status.funding",
  open: "ca.status.open",
  finalized: "ca.status.finalized",
  swept: "ca.status.swept",
  failed: "ca.status.failed",
  closed: "ca.status.closed",
};

export function CorporateActionsWorkspace() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const [assetId, setAssetId] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [closeReason, setCloseReason] = useState("");

  const assetsQ = useData(
    () => api.listAssets().then((rows) => rows.filter((a) => a.token_address)),
    fail,
  );
  const assets = useMemo(
    () => (assetsQ.data ?? []).map((a) => ({ id: a.id, title: a.title || a.symbol || `#${a.id}` })),
    [assetsQ.data],
  );

  const listQ = useData(
    () => (assetId == null ? Promise.resolve([] as CorporateActionItem[]) : api.listCorporateActions(assetId)),
    (e) => setErr(friendlyError(e)),
    assetId ?? 0,
  );
  const overviewQ = useData(
    () => (assetId == null ? Promise.resolve(null) : api.assetOverview(assetId)),
    (e) => setErr(friendlyError(e)),
    assetId ?? 0,
  );

  const isStaff = user?.role_label === "issuer" || user?.role_label === "admin";
  const isAdmin = user?.role_label === "admin";
  const allActions = listQ.data ?? [];
  const failedActions = allActions.filter((a) => a.status === "failed");
  const visibleActions = allActions.filter((a) => a.status !== "failed");
  const hasSwept = (listQ.data ?? []).some((a) => a.kind === "liquidation" && a.status === "swept");
  const dossierState = overviewQ.data?.header?.dossier_state ?? null;
  const recordAddress = overviewQ.data?.governance?.record_address ?? null;
  const spvWallet = overviewQ.data?.legal?.spv?.wallet_address ?? null;
  const canCloseAsset = hasSwept && dossierState === "liquidating";
  const actionableStatuses = new Set(["funding", "open", "finalized"]);

  function statusLabel(status: string) {
    const key = STATUS_KEYS[status];
    return key ? t(key, status) : status;
  }

  async function onCreateBuyback(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const price = toRaw(String(fd.get("price") || "0"), USDC_DECIMALS);
    const maxRaw = toRaw(String(fd.get("max_tokens") || "0"), TOKEN_DECIMALS);
    const days = Number(fd.get("days") || "7");
    const start = Math.floor(Date.now() / 1000) + 300; // 5 phút buffer khi ký ví
    const end = start + Math.max(1, days) * 86400;
    setErr("");
    await run("create-bb", async () => {
      try {
        await api.createBuyback(assetId, {
          price_per_token_raw: price,
          max_amount_raw: maxRaw,
          start,
          end,
        });
        notify(t("ca.createdBuyback", "Đã tạo đề nghị mua lại"));
        form.reset();
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onCreateLiquidation(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const proceeds = toRaw(String(fd.get("proceeds") || "0"), USDC_DECIMALS);
    const saleHuman = String(fd.get("sale_price") || "").trim();
    if (!saleHuman || Number(saleHuman) <= 0) {
      setErr(t("ca.salePriceRequired", "Giá bán tài sản bắt buộc và phải > 0"));
      return;
    }
    const sale = toRaw(saleHuman, USDC_DECIMALS);
    const days = Number(fd.get("liq_days") || "30");
    // Deadline is derived on the backend from the latest block timestamp (chain time), not the
    // browser clock: a lab whose chain time was advanced would otherwise reject the deadline.
    const durationDays = Math.max(1, Math.floor(days) || 30);
    const proposalRaw = String(fd.get("proposal_row_id") || "").trim();
    setErr("");
    await run("create-liq", async () => {
      try {
        await api.createLiquidation(assetId, {
          property_record: String(fd.get("property_record") || ""),
          spv_wallet: String(fd.get("spv_wallet") || ""),
          duration_days: durationDays,
          proceeds_raw: proceeds,
          sale_price_raw: sale,
          proposal_row_id: proposalRaw ? Number(proposalRaw) : null,
        });
        notify(t("ca.createdLiq", "Đã mở thanh lý"));
        form.reset();
        await listQ.reload();
      } catch (ex) {
        const msg = friendlyError(ex);
        setErr(
          msg === "Số dư không đủ (token hoặc mUSDC)" || /0xe450d38c/i.test(ex instanceof Error ? ex.message : String(ex))
            ? t("ca.liqUsdcShort", "Số dư mUSDC của ví không đủ để nạp tiền thanh lý. Hãy nạp thêm mUSDC (Nạp thử) hoặc giảm số tiền thanh lý.")
            : msg,
        );
        await listQ.reload();
      }
    });
  }

  async function fund(id: number, amountHuman: string) {
    setErr("");
    await run("fund", async () => {
      try {
        await api.fundCorporateAction(id, toRaw(amountHuman, USDC_DECIMALS));
        notify(t("ca.fundedOk", "Đã nạp mUSDC vào sổ cái"));
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function finalize(id: number) {
    setErr("");
    await run("finalize", async () => {
      try {
        await api.finalizeBuyback(id);
        notify(t("ca.finalizedOk", "Đã chốt tỷ lệ phân bổ mua lại"));
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function sweep(id: number) {
    setErr("");
    await run("sweep", async () => {
      try {
        await api.sweepLiquidation(id);
        notify(t("ca.swept", "Đã thu hồi phần dư về SPV"));
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function attachHash(id: number, hash: string, uri: string) {
    setErr("");
    await run("hash", async () => {
      try {
        await api.attachSaleContract(id, { file_sha256: hash.trim().toLowerCase(), file_uri: uri.trim() });
        notify(t("ca.hashSaved", "Đã lưu hash hợp đồng mua bán"));
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function sync() {
    setErr("");
    await run("sync", async () => {
      try {
        const r = await api.syncCorporateActions();
        const summary = [
          r.buybacks != null ? `${t("ca.kindBuyback", "Mua lại")}: ${r.buybacks}` : null,
          r.tenders != null ? `${t("ca.tendered", "Đã chào")}: ${r.tenders}` : null,
          r.for_sale != null ? `${t("ca.forSaleSynced", "Chào bán (ForSale)")}: ${r.for_sale}` : null,
        ]
          .filter(Boolean)
          .join(" · ");
        notify(`${t("ca.synced", "Đã đồng bộ sổ cái")}${summary ? ` — ${summary}` : ""}`);
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function closeAsset() {
    if (assetId == null || !closeReason.trim()) {
      setErr(t("ca.closeReasonRequired", "Cần ghi lý do đóng tài sản"));
      return;
    }
    setErr("");
    await run("close", async () => {
      try {
        await api.closeAssetAfterSettlement(assetId, closeReason.trim());
        notify(t("ca.closedOk", "Đã đóng tài sản trên sổ cái"));
        setCloseReason("");
        await Promise.all([listQ.reload(), overviewQ.reload()]);
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  return (
    <div className="ds-stack" style={{ gap: 20 }}>
      <header className="ds-panel">
        <div className="ds-panel-head">
          <h1 className="text-lg font-semibold">{t("ca.title", "Mua lại / thanh lý")}</h1>
          <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" disabled={!!busy} onClick={() => void sync()}>
            <RefreshCcw className="h-3.5 w-3.5" aria-hidden />
            {t("ca.sync", "Đồng bộ sổ cái")}
          </button>
        </div>
        <div className="ds-panel-body ds-stack">
          <p className="ds-muted text-sm">
            {t("ca.subtitle", "Quản lý đề nghị mua lại token và thanh lý trên sổ cái sau khi tài sản được bán.")}
          </p>
          <label className="ds-field">
            <span>{t("ca.pickAsset", "Tài sản")}</span>
            <select
              className="ds-input"
              value={assetId == null ? "" : String(assetId)}
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">{t("ca.pickAssetOpt", "— chọn tài sản —")}</option>
              {assets.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </label>
          {err ? <p className="ds-bad text-sm">{err}</p> : null}
        </div>
      </header>

      {isStaff && assetId != null ? (
        <div className="grid gap-4 md:grid-cols-2">
          <form className="ds-panel ds-stack" onSubmit={(e) => void onCreateBuyback(e)}>
            <div className="ds-panel-head">
              <h2 className="text-base font-medium">{t("ca.buybackForm", "Tạo đề nghị mua lại")}</h2>
            </div>
            <div className="ds-panel-body ds-stack">
              <label className="ds-field">
                <span>{t("ca.price", "Giá (mUSDC / token)")}</span>
                <input className="ds-input num" name="price" required type="number" step="any" min={0.000001} placeholder="50" />
              </label>
              <label className="ds-field">
                <span>{t("ca.maxTokens", "Số lượng tối đa (token)")}</span>
                <input className="ds-input num" name="max_tokens" required type="number" step={1} min={1} placeholder="100" />
              </label>
              <label className="ds-field">
                <span>{t("ca.windowDays", "Cửa sổ (ngày)")}</span>
                <input className="ds-input num" name="days" type="number" step={1} min={1} defaultValue={7} />
              </label>
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
                {t("ca.createBuyback", "Tạo mua lại")}
              </button>
            </div>
          </form>

          <form className="ds-panel ds-stack" onSubmit={(e) => void onCreateLiquidation(e)}>
            <div className="ds-panel-head">
              <h2 className="text-base font-medium">{t("ca.liqForm", "Mở thanh lý")}</h2>
            </div>
            <div className="ds-panel-body ds-stack">
              <label className="ds-field">
                <span>{t("ca.propertyRecord", "Địa chỉ sổ địa chính (PropertyRecord)")}</span>
                <input
                  className="ds-input mono"
                  name="property_record"
                  required
                  placeholder="0x…"
                  key={`record-${assetId ?? ""}-${recordAddress ?? ""}`}
                  defaultValue={recordAddress ?? ""}
                  readOnly={!!recordAddress}
                />
                {recordAddress ? (
                  <span className="ds-faint text-xs">
                    {t("ca.propertyRecordAuto", "Tự điền từ tài sản đã chọn.")}{" "}
                    <button
                      type="button"
                      className="ds-link underline"
                      onClick={() => void navigator.clipboard?.writeText(recordAddress)}
                    >
                      {t("ca.copy", "Sao chép")}
                    </button>
                  </span>
                ) : null}
              </label>
              <label className="ds-field">
                <span>{t("ca.spvWallet", "Ví SPV")}</span>
                <input
                  className="ds-input mono"
                  name="spv_wallet"
                  required
                  placeholder="0x…"
                  key={`spv-${assetId ?? ""}-${spvWallet ?? ""}`}
                  defaultValue={spvWallet ?? ""}
                  readOnly={!!spvWallet}
                />
                {spvWallet ? (
                  <span className="ds-faint text-xs">
                    {t("ca.spvWalletAuto", "Tự điền từ hồ sơ SPV của tài sản.")}{" "}
                    <button
                      type="button"
                      className="ds-link underline"
                      onClick={() => void navigator.clipboard?.writeText(spvWallet)}
                    >
                      {t("ca.copy", "Sao chép")}
                    </button>
                  </span>
                ) : null}
              </label>
              <label className="ds-field">
                <span>{t("ca.proceeds", "Tiền thanh lý (mUSDC)")}</span>
                <input className="ds-input num" name="proceeds" required type="number" step="any" min={0.000001} />
              </label>
              <label className="ds-field">
                <span>{t("ca.salePrice", "Giá bán tài sản (mUSDC)")}</span>
                <input className="ds-input num" name="sale_price" required type="number" step="any" min={0.000001} placeholder="100000" />
              </label>
              <label className="ds-field">
                <span>{t("ca.proposalId", "Đề xuất biểu quyết lần 2 (nếu giá thấp)")}</span>
                <input className="ds-input num" name="proposal_row_id" type="number" step={1} min={1} placeholder="id" />
              </label>
              <label className="ds-field">
                <span>{t("ca.liqDays", "Hạn đổi lấy tiền (ngày)")}</span>
                <input className="ds-input num" name="liq_days" type="number" step={1} min={1} defaultValue={30} />
              </label>
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
                {t("ca.openLiq", "Mở thanh lý")}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      {isAdmin && assetId != null && canCloseAsset ? (
        <section className="ds-panel">
          <div className="ds-panel-head">
            <h2 className="text-base font-medium">{t("ca.closeTitle", "Đóng tài sản trên sổ cái")}</h2>
          </div>
          <div className="ds-panel-body ds-stack">
            <label className="ds-field">
              <span>{t("ca.closeReason", "Lý do (bắt buộc)")}</span>
              <input className="ds-input" value={closeReason} onChange={(e) => setCloseReason(e.target.value)} />
            </label>
            <button type="button" className="ds-btn ds-btn-primary" disabled={!!busy} onClick={() => void closeAsset()}>
              {t("ca.closeBtn", "Đóng tài sản (liquidating → closed)")}
            </button>
          </div>
        </section>
      ) : null}

      <section className="ds-panel">
        <div className="ds-panel-head">
          <h2 className="text-base font-medium">{t("ca.listTitle", "Sự kiện trên sổ cái")}</h2>
        </div>
        <div className="ds-panel-body">
          {failedActions.length > 0 && (
            <details className="mb-3 text-sm">
              <summary className="cursor-pointer text-[var(--muted)]">
                {t("ca.failedAttempts", "Lần mở không thành công")} ({failedActions.length}) —{" "}
                {t("ca.failedAttemptsHint", "không có giao dịch nào lên sổ cái, không ảnh hưởng các đợt khác")}
              </summary>
              <ul className="mt-2 grid gap-1 text-xs text-[var(--muted)]">
                {failedActions.map((a) => (
                  <li key={a.id}>
                    #{a.id} · {a.kind === "buyback" ? t("ca.kindBuyback", "Mua lại") : t("ca.kindLiq", "Thanh lý")} ·{" "}
                    {t("ca.status.failedAttempt", "Không thành công (chưa mở)")}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {(listQ.data ?? []).length === 0 ? (
            <p className="ds-empty">{t("ca.empty", "Chưa có sự kiện mua lại / thanh lý.")}</p>
          ) : (
            <ul className="ds-stack" style={{ gap: 12 }}>
              {visibleActions.map((a) => (
                <li key={a.id} className="ds-panel" style={{ boxShadow: "none", border: "1px solid var(--ds-line)" }}>
                  <div className="ds-panel-body ds-stack">
                    <div className="flex flex-wrap items-center gap-2 justify-between">
                      <strong>
                        #{a.id} · {a.kind === "buyback" ? t("ca.kindBuyback", "Mua lại") : t("ca.kindLiq", "Thanh lý")}
                      </strong>
                      <span className="ds-chip">{statusLabel(a.status)}</span>
                    </div>
                    <dl className="grid gap-1 text-sm sm:grid-cols-2">
                      <div>
                        <dt className="ds-faint">{t("ca.onchainId", "Mã sổ cái")}</dt>
                        <dd>{a.onchain_id ?? t("ca.notOnLedger", "Chưa ghi lên sổ cái")}</dd>
                      </div>
                      {a.kind === "buyback" ? (
                        <>
                          <div>
                            <dt className="ds-faint">{t("ca.price", "Giá")}</dt>
                            <dd className="num">{usdc(a.price_per_token_raw)}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.maxTokens", "Tối đa")}</dt>
                            <dd className="num">{tokens(a.max_amount_raw)}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.tendered", "Đã chào")}</dt>
                            <dd className="num">{tokens(a.total_tendered_raw || "0")}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.ratio", "Tỷ lệ phân bổ")}</dt>
                            <dd>{ratioPct(a.accepted_ratio_x18)}</dd>
                          </div>
                        </>
                      ) : (
                        <>
                          <div>
                            <dt className="ds-faint">{t("ca.contractHash", "Hash hợp đồng")}</dt>
                            <dd title={a.contract_hash || undefined}>{a.contract_hash ? shortAddr(a.contract_hash) : t("ca.noContractHash", "Chưa gắn") }</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.deadline", "Hạn")}</dt>
                            <dd>{a.end ? new Date(a.end).toLocaleString() : "—"}</dd>
                          </div>
                        </>
                      )}
                      <div>
                        <dt className="ds-faint">{t("ca.funded", "Đã nạp")}</dt>
                        <dd className="num">{usdc(a.funded_raw)}</dd>
                      </div>
                    </dl>
                    {isStaff && actionableStatuses.has(a.status) ? (
                      <div className="flex flex-wrap gap-2">
                        {(a.status === "funding" || a.status === "open") ? (
                          <button
                            type="button"
                            className="ds-btn ds-btn-secondary ds-btn-sm"
                            disabled={!!busy}
                            onClick={() => {
                              const v = window.prompt(t("ca.fundPrompt", "Số mUSDC nạp thêm"), "1000");
                              if (v) void fund(a.id, v);
                            }}
                          >
                            {t("ca.fundBtn", "Nạp mUSDC")}
                          </button>
                        ) : null}
                        {a.kind === "buyback" && a.status === "open" ? (
                          <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" disabled={!!busy} onClick={() => void finalize(a.id)}>
                            {t("ca.finalizeBtn", "Chốt phân bổ")}
                          </button>
                        ) : null}
                        {a.kind === "liquidation" && a.status === "open" ? (
                          <>
                            <button
                              type="button"
                              className="ds-btn ds-btn-secondary ds-btn-sm"
                              disabled={!!busy}
                              onClick={() => {
                                const h = window.prompt(t("ca.hashPrompt", "SHA-256 hợp đồng mua bán (64 hex)"));
                                if (!h) return;
                                const uri = window.prompt(t("ca.uriPrompt", "URI (ipfs://…)"), "") || "";
                                void attachHash(a.id, h, uri);
                              }}
                            >
                              {t("ca.attachHash", "Gắn hash HĐ")}
                            </button>
                            <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" disabled={!!busy} onClick={() => void sweep(a.id)}>
                              {t("ca.sweepBtn", "Thu hồi phần dư")}
                            </button>
                          </>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
