"use client";

import Link from "next/link";
import { FormEvent, useRef } from "react";
import { FileClock, Trash2 } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { api, type AssetInput } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { SUBTYPE_LABEL, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

export function IssuerHome() {
  const { user } = useAuth();
  const { notify, fail } = useShell();
  const holdings = useHoldings(fail);
  const all = useData(api.listAssets, fail);
  const { busy, run } = useBusy();
  const mode = useRef<"draft" | "tokenize">("tokenize");

  const mine = (all.data ?? []).filter((a) => a.issuer_id === user?.id);
  const drafts = mine.filter((a) => a.status === "draft");
  const tokenized = (holdings.data ?? []).filter((a) => a.issuer_id == null || a.issuer_id === user?.id);
  const totalValuation = tokenized.reduce((sum, a) => sum + BigInt(a.valuation || "0"), BigInt(0));

  const reload = () => Promise.all([holdings.reload(), all.reload()]);

  function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const area = String(fd.get("area_m2") || "").trim();
    const valuation = String(fd.get("valuation") || "").trim();
    const body: AssetInput = {
      title: String(fd.get("title") || ""),
      subtype: String(fd.get("subtype") || "apartment"),
      location: String(fd.get("location") || ""),
      description: String(fd.get("description") || ""),
      symbol: String(fd.get("symbol") || "").toUpperCase(),
      area_m2: area ? Number(area) : null,
      legal_status: String(fd.get("legal_status") || ""),
      valuation: valuation ? toRaw(valuation, USDC_DECIMALS) : null,
    };
    const asDraft = mode.current === "draft";
    void run("create", async () => {
      try {
        if (asDraft) {
          await api.createDraft(body);
          notify("Đã lưu bản nháp (off-chain)");
        } else {
          await api.createAsset(body);
          notify("Đã tạo và token hóa bất động sản");
        }
        form.reset();
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const tokenize = (id: number) =>
    run(`tok-${id}`, async () => {
      try {
        const res = await api.tokenizeDraft(id);
        notify(`Đã token hóa ${res.symbol}`);
        await reload();
      } catch (err) {
        fail(err);
      }
    });

  const remove = (id: number, title: string) => {
    if (!window.confirm(`Xóa bản nháp “${title}”? Chỉ xóa dữ liệu off-chain, có ghi nhật ký kiểm toán.`)) return;
    void run(`del-${id}`, async () => {
      try {
        await api.deleteDraft(id);
        notify("Đã xóa bản nháp");
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <>
      <PageHeader
        title="Tài sản phát hành"
        subtitle="Lập hồ sơ bất động sản, token hóa qua AssetFactory và cập nhật định giá on-chain."
        actions={<ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Stat label="Đã token hóa" value={holdings.data ? tokenized.length : "…"} />
        <Stat label="Bản nháp" value={all.data ? drafts.length : "…"} hint="Chưa lên chain" />
        <Stat label="Tổng định giá" value={usdc(totalValuation.toString())} hint="Theo AssetToken.valuation" />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {drafts.length > 0 && (
            <Card
              title={
                <span className="inline-flex items-center gap-2">
                  <FileClock className="h-4 w-4 text-amber-600" strokeWidth={1.75} /> Bản nháp
                </span>
              }
              flush
            >
              <table className="table">
                <thead>
                  <tr>
                    <th>Tài sản</th>
                    <th>Mã</th>
                    <th>Trạng thái</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {drafts.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="font-medium">{a.title}</div>
                        <div className="text-xs text-[var(--muted)]">{a.location}</div>
                      </td>
                      <td className="mono">{a.symbol}</td>
                      <td>
                        <StatusBadge variant="warning" dot>
                          Bản nháp
                        </StatusBadge>
                      </td>
                      <td className="space-x-2 text-right whitespace-nowrap">
                        <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${a.id}`}>
                          Hồ sơ
                        </Link>
                        <button className="btn btn-sm" disabled={!!busy} onClick={() => void tokenize(a.id)}>
                          {busy === `tok-${a.id}` ? "Đang token hóa…" : "Token hóa"}
                        </button>
                        <button
                          className="btn btn-danger btn-sm"
                          disabled={!!busy}
                          title="Xóa bản nháp"
                          onClick={() => remove(a.id, a.title)}
                        >
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          <Card title="Đã token hóa" flush>
            {!holdings.data ? (
              <Empty>Đang tải…</Empty>
            ) : tokenized.length === 0 ? (
              <Empty>Chưa có tài sản</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Tài sản</th>
                    <th>Loại</th>
                    <th>Mã</th>
                    <th className="text-right">Định giá</th>
                    <th className="text-right">Trong ví</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {tokenized.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="font-medium">{a.title}</div>
                        <div className="text-xs text-[var(--muted)]">{a.location}</div>
                      </td>
                      <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                      <td className="mono">{a.symbol}</td>
                      <td className="text-right tabular-nums">
                        {a.valuation && a.valuation !== "0" ? usdc(a.valuation) : <span className="text-[var(--muted)]">—</span>}
                      </td>
                      <td className="text-right tabular-nums">{tokens(a.balance)}</td>
                      <td className="text-right">
                        <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${a.id}`}>
                          Hồ sơ
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>

        <Card title="Tạo bất động sản">
          <form className="grid grid-cols-2 gap-3" onSubmit={onCreate}>
            <Field label="Tên" className="col-span-2">
              <input className="input" name="title" required placeholder="Căn hộ Sunrise Q7" />
            </Field>
            <Field label="Loại">
              <select className="input" name="subtype" defaultValue="apartment">
                <option value="apartment">Căn hộ</option>
                <option value="house">Nhà</option>
                <option value="land">Đất</option>
              </select>
            </Field>
            <Field label="Mã token">
              <input className="input uppercase" name="symbol" required maxLength={8} placeholder="SUN" />
            </Field>
            <Field label="Địa chỉ" className="col-span-2">
              <input className="input" name="location" required placeholder="Quận 7, TP.HCM" />
            </Field>
            <Field label="Diện tích (m²)">
              <input className="input" name="area_m2" inputMode="decimal" placeholder="72" />
            </Field>
            <Field label="Pháp lý">
              <input className="input" name="legal_status" placeholder="Sổ hồng" />
            </Field>
            <Field label="Định giá (mUSDC, tùy chọn)" className="col-span-2">
              <input className="input" name="valuation" inputMode="decimal" placeholder="5000000" />
            </Field>
            <Field label="Mô tả" className="col-span-2">
              <textarea className="input" name="description" rows={2} />
            </Field>
            <button
              className="btn btn-ghost"
              type="submit"
              disabled={busy === "create"}
              onClick={() => (mode.current = "draft")}
            >
              Lưu nháp
            </button>
            <button className="btn" type="submit" disabled={busy === "create"} onClick={() => (mode.current = "tokenize")}>
              {busy === "create" ? "Đang tạo…" : "Tạo & token hóa"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}
