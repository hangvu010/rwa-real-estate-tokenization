"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { useShell } from "@/components/AppShell";
import { Card, Empty, Field, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { SUBTYPE_LABEL, tokens } from "@/lib/format";
import { useBusy } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

export function IssuerHome() {
  const { notify, fail } = useShell();
  const holdings = useHoldings(fail);
  const { busy, run } = useBusy();

  function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const area = String(fd.get("area_m2") || "").trim();
    void run("create", async () => {
      try {
        await api.createAsset({
          title: String(fd.get("title") || ""),
          subtype: String(fd.get("subtype") || "apartment"),
          location: String(fd.get("location") || ""),
          description: String(fd.get("description") || ""),
          symbol: String(fd.get("symbol") || "").toUpperCase(),
          area_m2: area ? Number(area) : null,
          legal_status: String(fd.get("legal_status") || ""),
        });
        notify("Đã tạo bất động sản");
        form.reset();
        await holdings.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader title="Tài sản phát hành" />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Danh sách" flush>
          {!holdings.data ? (
            <Empty>Đang tải…</Empty>
          ) : holdings.data.length === 0 ? (
            <Empty>Chưa có tài sản</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th>Loại</th>
                  <th>Mã</th>
                  <th className="text-right">Trong ví</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {holdings.data.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <div className="font-medium">{a.title}</div>
                      <div className="text-xs text-[var(--muted)]">{a.location}</div>
                    </td>
                    <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                    <td className="mono">{a.symbol}</td>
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
            <Field label="Mô tả" className="col-span-2">
              <textarea className="input" name="description" rows={2} />
            </Field>
            <button className="btn col-span-2" type="submit" disabled={busy === "create"}>
              {busy === "create" ? "Đang tạo…" : "Tạo"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}
