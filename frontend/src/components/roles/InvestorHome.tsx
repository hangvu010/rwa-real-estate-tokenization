"use client";

import Link from "next/link";
import { type ReactNode } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { api } from "@/lib/api";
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
          Ví của bạn đã bị bộ phận tuân thủ gỡ khỏi whitelist: không mua, bán hay chuyển token được. Hãy cập nhật hồ
          sơ KYC để được xét duyệt lại.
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
          <Card title="Xác minh danh tính (KYC 5 bước)">
            <div className="ds-stack" style={{ gap: 12 }}>
              <p className="text-[13px] text-[var(--muted)]">
                Hồ sơ KYC đã gửi, đang chờ bộ phận tuân thủ xét duyệt. OCR chỉ là gợi ý — Compliance quyết định.
              </p>
              <Link href="/dashboard/kyc" className="ds-btn ds-btn-secondary ds-block">
                Xem tiến độ KYC &amp; ví liên kết
              </Link>
            </div>
          </Card>
        )}

        {k && !k.verified && k.kyc_status !== "pending" && (
          <Card title="Xác minh danh tính (KYC 5 bước)">
            <div className="ds-stack" style={{ gap: 12 }}>
              <p className="text-[13px] text-[var(--muted)]">
                Hoàn tất quy trình KYC 5 bước (hồ sơ, CCCD + OCR gợi ý, selfie cầm CCCD, bảng hỏi nhà đầu tư, liên kết ví ONCHAINID) để được duyệt bậc và giao dịch.
              </p>
              <Link href="/dashboard/kyc" className="ds-btn ds-btn-primary ds-block">
                Mở wizard KYC 5 bước
              </Link>
            </div>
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
