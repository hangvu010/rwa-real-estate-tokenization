"use client";

/*
 * Hồ sơ phát hành (issuer) — câu hỏi của màn hình: hồ sơ nào đang chờ tôi làm gì?
 * Bảng thay cho lưới thẻ; cột "Việc tiếp theo" là hành động, thanh tiến trình là điểm nhấn duy nhất.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { AssetStateTag, DossierTrack, PageHead, n0, nextStep } from "@/components/ds/workflow";
import { api } from "@/lib/api";
import { isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

function DossiersPage() {
  const { role, fail } = useShell();
  const router = useRouter();
  // Issuers have one list (Tài sản) for dossiers and tokens alike; this page is the staff view.
  useEffect(() => {
    if (role === "issuer") router.replace("/dashboard");
  }, [role, router]);
  const list = useData(() => api.dossiers(), fail);
  const rows = list.data;
  return (
    <>
      <PageHead
        title="Hồ sơ phát hành"
        sub="Mọi hồ sơ tài sản của các issuer, theo 9 bước từ nháp tới vận hành."
      />
      <section className="ds-panel" aria-label="Danh sách hồ sơ">
        {rows == null ? (
          <p className="ds-empty">Đang tải hồ sơ…</p>
        ) : rows.length === 0 ? (
          <div className="ds-empty">
            <p>Chưa có hồ sơ nào.</p>
          </div>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Trạng thái</th>
                <th>Tiến trình</th>
                <th className="r">Tổng cung</th>
                <th>Cập nhật</th>
                <th>Việc tiếp theo</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id}>
                  <td>
                    <Link className="ds-asset-name" href={`/dashboard/dossiers/${d.id}`}>
                      {d.title}
                    </Link>
                    <div className="ds-parcel">{d.certificate_no ? `GCN ${d.certificate_no}` : "Chưa có GCN"}</div>
                  </td>
                  <td>
                    <AssetStateTag state={d.state} />
                  </td>
                  <td>
                    <DossierTrack d={d} />
                  </td>
                  <td className="r num">{n0(d.max_supply_tokens)}</td>
                  <td className="nowrap ds-muted">{isoTime(d.updated_at)}</td>
                  <td>
                    <Link href={`/dashboard/dossiers/${d.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                      {nextStep(d, role)}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "compliance", "admin", "appraiser", "auditor"]}>
      <DossiersPage />
    </AppShell>
  );
}
