"use client";

import Link from "next/link";
import { FormEvent, useRef, useState, type ReactNode } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { api, type OcrExtraction } from "@/lib/api";
import { SUBTYPE_LABEL, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

export function InvestorHome() {
  const { notify, fail, usdcRaw, refreshUsdc, config } = useShell();
  const labMode = config?.lab_mode === true;
  const holdings = useHoldings(fail);
  const kyc = useData(api.kycStatus, fail);
  const flags = useData(api.myFlags, fail);
  const { busy, run } = useBusy();
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);
  const frontRef = useRef<HTMLInputElement>(null);
  const backRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));

  const faucet = () => {
    if (!labMode) return;
    return run("faucet", async () => {
      try {
        await api.faucet(toRaw("10000", USDC_DECIMALS));
        await refreshUsdc();
        notify("Đã nhận 10.000 mUSDC");
      } catch (e) {
        fail(e);
      }
    });
  };

  function onKyc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("kyc", async () => {
      try {
        await api.submitKyc({
          full_name: String(fd.get("full_name") || ""),
          id_number: String(fd.get("id_number") || ""),
          ocr_extraction_id: ocr?.id,
        });
        notify("Đã gửi hồ sơ KYC");
        form.reset();
        await kyc.reload();
        await flags.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const k = kyc.data;
  const kycBadge = !k ? (
    <Badge>…</Badge>
  ) : k.verified ? (
    <Badge tone="ok">Đã xác minh</Badge>
  ) : k.kyc_status === "pending" ? (
    <Badge tone="warn">Chờ duyệt</Badge>
  ) : k.removed ? (
    <Badge tone="bad">Đã bị gỡ whitelist</Badge>
  ) : k.kyc_status === "rejected" ? (
    <Badge tone="bad">Bị từ chối</Badge>
  ) : (
    <Badge>Chưa KYC</Badge>
  );

  return (
    <>
      <PageHeader
        title="Danh mục đầu tư"
        actions={
          labMode ? (
            <button className="btn" disabled={busy === "faucet"} onClick={() => void faucet()}>
              {busy === "faucet" ? "…" : "Nhận 10.000 mUSDC"}
            </button>
          ) : undefined
        }
      />
      {k?.removed && (
        <Banner>
          Ví của bạn đã bị bộ phận tuân thủ gỡ khỏi whitelist: không mua, bán hay chuyển token được. Gửi lại hồ
          sơ KYC bên dưới để được xét duyệt lại.
        </Banner>
      )}
      {(flags.data ?? [])
        .filter((f) => f.frozen)
        .map((f) => (
          <Banner key={`fz-${f.asset_id}`}>
            Ví của bạn đang bị đóng băng với {f.title} ({f.symbol}): không mua, bán hay chuyển token này được cho đến khi
            bộ phận tuân thủ mở băng.
          </Banner>
        ))}
      {(flags.data ?? [])
        .filter((f) => f.paused)
        .map((f) => (
          <Banner key={`ps-${f.asset_id}`} tone="warn">
            Token {f.title} ({f.symbol}) đang tạm dừng giao dịch theo quyết định của quản trị.
          </Banner>
        ))}
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label="Số dư mUSDC" value={usdcRaw == null ? "…" : usdc(usdcRaw, false)} />
        <Stat label="Tài sản nắm giữ" value={holdings.data ? owned.length : "…"} />
        <Stat label="KYC" value={kycBadge} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Token đang giữ" className={k && !k.verified ? "lg:col-span-2" : "lg:col-span-3"} flush>
          {!holdings.data ? (
            <Empty>Đang tải…</Empty>
          ) : owned.length === 0 ? (
            <Empty>
              Chưa có token.{" "}
              <Link className="font-medium text-[var(--accent)]" href="/dashboard/offerings">
                Xem đợt chào bán đang mở
              </Link>
            </Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th>Loại</th>
                  <th className="text-right">Số lượng</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {owned.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <div className="font-medium">{h.title}</div>
                      <div className="text-xs text-[var(--muted)]">{h.location}</div>
                    </td>
                    <td>{SUBTYPE_LABEL[h.subtype] ?? h.subtype}</td>
                    <td className="text-right tabular-nums">{tokens(h.balance, h.symbol)}</td>
                    <td className="text-right">
                      <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${h.id}`}>
                        Hồ sơ
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>


        {k && !k.verified && k.kyc_status === "pending" && (
          <Card title="Xác minh danh tính">
            <p className="text-[13px] text-[var(--muted)]">
              Hồ sơ KYC đã gửi, đang chờ bộ phận tuân thủ xét duyệt. OCR chỉ là gợi ý — Compliance quyết định, không tự whitelist.
            </p>
          </Card>
        )}

        {k && !k.verified && k.kyc_status !== "pending" && (
          <Card title="Xác minh danh tính">
            <form ref={formRef} className="grid gap-3" onSubmit={onKyc}>
              <p className="text-[12px] text-[var(--muted)]">
                Tải ảnh hai mặt CCCD để OCR điền sẵn (chỉ gợi ý). Ảnh không lên IPFS hay blockchain; sau khi trích xuất mặc định bị xóa, chỉ lưu SHA-256 và trường đã mã hóa.
              </p>
              <Field label="Mặt trước CCCD">
                <input className="input" ref={frontRef} type="file" accept="image/*" />
              </Field>
              <Field label="Mặt sau (MRZ)">
                <input className="input" ref={backRef} type="file" accept="image/*" />
              </Field>
              <Field label="Họ tên">
                <input className="input" name="full_name" required />
              </Field>
              <Field label="Số CCCD">
                <input className="input" name="id_number" required inputMode="numeric" />
              </Field>
              <button
                className="btn btn-ghost"
                type="button"
                disabled={busy === "ocr"}
                onClick={() =>
                  void run("ocr", async () => {
                    const front = frontRef.current?.files?.[0];
                    const back = backRef.current?.files?.[0];
                    if (!front) throw new Error("Hãy chọn ảnh mặt trước CCCD");
                    try {
                      const res = await api.ocrKyc(front, back || undefined);
                      setOcr(res);
                      const form = formRef.current;
                      const name = form?.elements.namedItem("full_name") as HTMLInputElement | null;
                      const id = form?.elements.namedItem("id_number") as HTMLInputElement | null;
                      const fields = res.fields || {};
                      if (name && fields.full_name) name.value = String(fields.full_name);
                      if (id && (fields.id_number || fields.id_number_masked)) {
                        // reveal payload includes the full number for the applicant
                        id.value = String(fields.id_number || "");
                      }
                      notify(`Đã đọc OCR (độ tin cậy ${res.confidence.toFixed(0)}%). Hãy kiểm tra lại trước khi gửi.`);
                    } catch (err) {
                      fail(err);
                    }
                  })
                }
              >
                {busy === "ocr" ? "Đang đọc…" : "Đọc OCR & điền sẵn"}
              </button>
              {ocr && (
                <div className="rounded-lg border border-[var(--line)] bg-[#F7F9FA] px-3 py-2 text-[12px]">
                  <div>
                    Độ tin cậy {ocr.confidence.toFixed(0)}% · {ocr.engine}
                  </div>
                  <div>
                    {ocr.qr_ok || ocr.fields.qr_ok ? "QR CCCD: đọc được (nguồn chính). " : "QR CCCD: không đọc được, đã dùng OCR/MRZ. "}
                    {ocr.mrz_ok || ocr.fields.mrz_ok ? "MRZ: checksum đạt." : "MRZ: checksum chưa đạt."}
                  </div>
                  {ocr.fields.birth_date ? <div>Ngày sinh: {String(ocr.fields.birth_date)}</div> : null}
                  {ocr.fields.sex_label || ocr.fields.sex ? <div>Giới tính: {String(ocr.fields.sex_label || ocr.fields.sex)}</div> : null}
                  {ocr.fields.nationality ? <div>Quốc tịch (từ MRZ/QR): {String(ocr.fields.nationality)}</div> : null}
                  {ocr.fields.residence ? <div>Nơi thường trú: {String(ocr.fields.residence)}</div> : null}
                  {(ocr.warnings || []).length > 0 && (
                    <ul className="mt-1 list-disc pl-4 break-words text-[#AD2417]">
                      {ocr.warnings.map((w) => (
                        <li key={w.code}>{w.message}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              <button className="btn" type="submit" disabled={busy === "kyc"}>
                Gửi KYC
              </button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}

function Banner({ tone = "bad", children }: { tone?: "bad" | "warn"; children: ReactNode }) {
  return (
    <div
      role="alert"
      className={`mb-3 rounded-lg border px-4 py-3 text-[13px] font-medium ${
        tone === "bad"
          ? "border-[var(--danger)] bg-[#FBE7E4] text-[var(--danger)]"
          : "border-[#8A5300] bg-[#F9EED9] text-[#8A5300]"
      }`}
    >
      {children}
    </div>
  );
}
