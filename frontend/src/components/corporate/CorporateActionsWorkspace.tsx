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

export function CorporateActionsWorkspace() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const [assetId, setAssetId] = useState<number | null>(null);
  const [err, setErr] = useState("");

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

  const isStaff = user?.role_label === "issuer" || user?.role_label === "admin";

  async function onCreateBuyback(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const fd = new FormData(e.currentTarget);
    const price = toRaw(String(fd.get("price") || "0"), USDC_DECIMALS);
    const maxRaw = toRaw(String(fd.get("max_tokens") || "0"), TOKEN_DECIMALS);
    const days = Number(fd.get("days") || "7");
    const start = Math.floor(Date.now() / 1000) + 60;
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
        e.currentTarget.reset();
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onCreateLiquidation(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const fd = new FormData(e.currentTarget);
    const proceeds = toRaw(String(fd.get("proceeds") || "0"), USDC_DECIMALS);
    const sale = toRaw(String(fd.get("sale_price") || "0"), USDC_DECIMALS);
    const days = Number(fd.get("liq_days") || "30");
    const deadline = Math.floor(Date.now() / 1000) + Math.max(1, days) * 86400;
    const proposalRaw = String(fd.get("proposal_row_id") || "").trim();
    setErr("");
    await run("create-liq", async () => {
      try {
        await api.createLiquidation(assetId, {
          property_record: String(fd.get("property_record") || ""),
          spv_wallet: String(fd.get("spv_wallet") || ""),
          deadline,
          proceeds_raw: proceeds,
          sale_price_raw: sale,
          proposal_row_id: proposalRaw ? Number(proposalRaw) : null,
        });
        notify(t("ca.createdLiq", "Đã mở thanh lý"));
        e.currentTarget.reset();
        await listQ.reload();
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function fund(id: number, amountHuman: string) {
    setErr("");
    await run("fund", async () => {
      try {
        await api.fundCorporateAction(id, toRaw(amountHuman, USDC_DECIMALS));
        notify(t("ca.funded", "Đã nạp"));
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
        notify(t("ca.swept", "Đã sweep phần dư về SPV"));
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
        notify(`${t("ca.synced", "Đã đồng bộ")}: ${JSON.stringify(r)}`);
        await listQ.reload();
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
            {t("ca.sync", "Đồng bộ vault")}
          </button>
        </div>
        <div className="ds-panel-body ds-stack">
          <p className="ds-muted text-sm">{t("ca.subtitle", "Quản lý đề nghị mua lại token và thanh lý sau khi tài sản được bán.")}</p>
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
                <input className="ds-input num" name="price" required inputMode="decimal" placeholder="50" />
              </label>
              <label className="ds-field">
                <span>{t("ca.maxTokens", "Số lượng tối đa (token)")}</span>
                <input className="ds-input num" name="max_tokens" required inputMode="decimal" placeholder="100" />
              </label>
              <label className="ds-field">
                <span>{t("ca.windowDays", "Cửa sổ (ngày)")}</span>
                <input className="ds-input num" name="days" defaultValue={7} min={1} />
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
                <span>{t("ca.propertyRecord", "PropertyRecord")}</span>
                <input className="ds-input" name="property_record" required placeholder="0x…" />
              </label>
              <label className="ds-field">
                <span>{t("ca.spvWallet", "Ví SPV")}</span>
                <input className="ds-input" name="spv_wallet" required placeholder="0x…" />
              </label>
              <label className="ds-field">
                <span>{t("ca.proceeds", "Tiền thanh lý (mUSDC)")}</span>
                <input className="ds-input num" name="proceeds" required inputMode="decimal" />
              </label>
              <label className="ds-field">
                <span>{t("ca.salePrice", "Giá bán tài sản (mUSDC)")}</span>
                <input className="ds-input num" name="sale_price" inputMode="decimal" placeholder="0" />
              </label>
              <label className="ds-field">
                <span>{t("ca.proposalId", "Đề xuất biểu quyết lần 2 (nếu giá thấp)")}</span>
                <input className="ds-input num" name="proposal_row_id" inputMode="numeric" placeholder="id" />
              </label>
              <label className="ds-field">
                <span>{t("ca.liqDays", "Hạn redeem (ngày)")}</span>
                <input className="ds-input num" name="liq_days" defaultValue={30} min={1} />
              </label>
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
                {t("ca.openLiq", "Mở thanh lý")}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      <section className="ds-panel">
        <div className="ds-panel-head">
          <h2 className="text-base font-medium">{t("ca.listTitle", "Sự kiện doanh nghiệp")}</h2>
        </div>
        <div className="ds-panel-body">
          {(listQ.data ?? []).length === 0 ? (
            <p className="ds-empty">{t("ca.empty", "Chưa có sự kiện mua lại / thanh lý.")}</p>
          ) : (
            <ul className="ds-stack" style={{ gap: 12 }}>
              {(listQ.data ?? []).map((a) => (
                <li key={a.id} className="ds-panel" style={{ boxShadow: "none", border: "1px solid var(--ds-line)" }}>
                  <div className="ds-panel-body ds-stack">
                    <div className="flex flex-wrap items-center gap-2 justify-between">
                      <strong>
                        #{a.id} · {a.kind === "buyback" ? t("ca.kindBuyback", "Mua lại") : t("ca.kindLiq", "Thanh lý")}
                      </strong>
                      <span className="ds-chip">{a.status}</span>
                    </div>
                    <dl className="grid gap-1 text-sm sm:grid-cols-2">
                      <div>
                        <dt className="ds-faint">{t("ca.onchainId", "On-chain id")}</dt>
                        <dd>{a.onchain_id ?? "—"}</dd>
                      </div>
                      {a.kind === "buyback" ? (
                        <>
                          <div>
                            <dt className="ds-faint">{t("ca.price", "Giá")}</dt>
                            <dd>{usdc(a.price_per_token_raw)}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.maxTokens", "Tối đa")}</dt>
                            <dd>{tokens(a.max_amount_raw)}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.tendered", "Đã chào")}</dt>
                            <dd>{tokens(a.total_tendered_raw || "0")}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.ratio", "Tỷ lệ phân bổ")}</dt>
                            <dd>{ratioPct(a.accepted_ratio_x18)}</dd>
                          </div>
                        </>
                      ) : (
                        <>
                          <div>
                            <dt className="ds-faint">{t("ca.contractHash", "Hash HĐ")}</dt>
                            <dd title={a.contract_hash || undefined}>{a.contract_hash ? shortAddr(a.contract_hash) : "—"}</dd>
                          </div>
                          <div>
                            <dt className="ds-faint">{t("ca.deadline", "Hạn")}</dt>
                            <dd>{a.end ? new Date(a.end).toLocaleString() : "—"}</dd>
                          </div>
                        </>
                      )}
                      <div>
                        <dt className="ds-faint">{t("ca.funded", "Đã nạp")}</dt>
                        <dd>{usdc(a.funded_raw)}</dd>
                      </div>
                    </dl>
                    {isStaff ? (
                      <div className="flex flex-wrap gap-2">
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
                        {a.kind === "liquidation" ? (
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
                              {t("ca.sweepBtn", "Sweep")}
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
