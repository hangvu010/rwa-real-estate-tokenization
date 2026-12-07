"use client";

/*
 * Hồ sơ phát hành: trình hướng dẫn 7 bước của issuer, cùng màn hình xét duyệt của Compliance / Admin.
 * Mọi thay đổi trạng thái đi qua POST .../transitions (máy trạng thái backend); bước 5 và 7 gửi giao dịch
 * lên chain (OfferingAssetFactory, OfferingEscrow). Lỗi thiếu điều kiện hiển thị đúng mục còn thiếu.
 */
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, Field, ProcessTrack, Tag } from "@/components/ds/primitives";
import type { AssetState } from "@/components/ds/states";
import {
  AssetStateTag,
  LEGAL_ITEMS,
  MOVE_LABEL,
  NEEDS_REASON,
  NEEDS_REASON_CODE,
  Notice,
  OfferingStateTag,
  PageHead,
  SUBTYPES,
  Timeline,
  localToUtcIso,
  musdc,
  n0,
  sha256File,
  utcToLocalInput,
} from "@/components/ds/workflow";
import { api, type Dossier, type WfOffering } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy } from "@/lib/useData";

const EDITABLE = ["draft", "needs_info"];
const LIVE = ["scheduled", "open", "paused", "succeeded", "settled"];

const STEPS = [
  { title: "Thông tin tài sản", hint: "Tên, loại, địa chỉ, diện tích" },
  { title: "Giấy chứng nhận", hint: "Số GCN và mã băm bản scan" },
  { title: "Token và SPV", hint: "Tổng cung, pháp nhân đứng tên" },
  { title: "Nộp và xét duyệt", hint: "Compliance, Admin" },
  { title: "Token hóa", hint: "Tạo token tổng cung cố định" },
  { title: "Điều khoản chào bán", hint: "Giá, soft cap, hard cap, hạn mức" },
  { title: "Lên lịch", hint: "Ghi đợt chào bán lên chain" },
];

function completeness(d: Dossier | null): { key: string; label: string; ok: boolean }[] {
  return [
    { key: "info", label: "Tên, loại, địa chỉ, diện tích", ok: !!(d && d.title && d.subtype && d.address && (d.area_m2 ?? 0) > 0) },
    { key: "cert", label: "Số GCN và mã băm bản scan", ok: !!(d && d.certificate_no && d.certificate_sha256) },
    { key: "supply", label: "Tổng số token", ok: !!(d && d.max_supply_tokens > 0) },
    { key: "spv", label: "Thông tin SPV", ok: !!d?.spv },
  ];
}

function liveOffering(d: Dossier | null): WfOffering | undefined {
  return d?.offerings?.find((o) => LIVE.includes(o.state));
}
function draftOffering(d: Dossier | null): WfOffering | undefined {
  return d?.offerings?.find((o) => o.state === "draft");
}

function unlocked(d: Dossier | null, step: number): boolean {
  if (step <= 1) return true;
  if (!d) return false;
  if (step <= 4) return true;
  if (step === 5) return ["approved", "offering", "operating", "offering_failed"].includes(d.state);
  if (step === 6) return !!d.token_address;
  return !!(draftOffering(d) || liveOffering(d));
}

function firstOpenStep(d: Dossier): number {
  if (EDITABLE.includes(d.state)) return completeness(d).every((c) => c.ok) ? 4 : completeness(d).findIndex((c) => !c.ok) < 2 ? completeness(d).findIndex((c) => !c.ok) + 1 : 3;
  if (d.state === "approved" && !d.token_address) return 5;
  if (d.state === "approved" && !draftOffering(d) && !liveOffering(d)) return 6;
  if (d.state === "approved" && draftOffering(d)) return 7;
  if (["offering", "operating"].includes(d.state)) return 7;
  return 4;
}

function DossierPage() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const { user } = useAuth();
  const { role, notify, fail } = useShell();
  const { busy, run } = useBusy();
  const isNew = params.id === "new";
  const [d, setD] = useState<Dossier | null>(null);
  const [step, setStep] = useState<number>(Number(search.get("step")) || 1);
  const [loaded, setLoaded] = useState(isNew);

  const reload = async (id = d?.id ?? Number(params.id)) => {
    const fresh = await api.dossier(id);
    setD(fresh);
    return fresh;
  };

  useEffect(() => {
    if (isNew) return;
    void api
      .dossier(Number(params.id))
      .then((fresh) => {
        setD(fresh);
        if (!search.get("step")) setStep(firstOpenStep(fresh));
      })
      .catch(fail)
      .finally(() => setLoaded(true));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.id]);

  const editable = isNew || (d != null && EDITABLE.includes(d.state) && role === "issuer");
  const staff = role === "compliance" || role === "admin";

  if (!loaded) return <p className="ds-empty">Đang tải hồ sơ…</p>;
  if (!isNew && !d) return <p className="ds-empty">Không mở được hồ sơ này.</p>;

  const act = (key: string, fn: () => Promise<void>) =>
    void run(key, async () => {
      try {
        await fn();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <>
      <PageHead
        crumbs={
          <>
            <Link href={staff ? "/dashboard/review" : "/dashboard/dossiers"}>{staff ? "Duyệt hồ sơ" : "Hồ sơ phát hành"}</Link> /{" "}
            {d?.title ?? "Hồ sơ mới"}
          </>
        }
        title={d?.title ?? "Hồ sơ phát hành mới"}
        tags={d && <AssetStateTag state={d.state} />}
        sub={
          d
            ? `${d.address || "Chưa có địa chỉ"}${d.area_m2 ? `, ${n0(d.area_m2)} m²` : ""}. Cập nhật ${isoTime(d.updated_at)}.`
            : "Điền thông tin tài sản. Hồ sơ được lưu ở trạng thái nháp tới khi bạn nộp."
        }
        actions={d && <ProcessTrack state={d.state as AssetState} />}
      />

      {staff && d ? (
        <ReviewPanel d={d} reload={reload} act={act} busy={busy} notify={notify} />
      ) : (
        <div className="ds-panel ds-wizard">
          <ol className="ds-steps" aria-label="Các bước phát hành">
            {STEPS.map((s, i) => {
              const n = i + 1;
              const open = unlocked(d, n);
              const cls = n === step ? "now" : n < step || (d && n < firstOpenStep(d)) ? "done" : open ? "" : "locked";
              return (
                <li key={s.title} className={cls} aria-current={n === step ? "step" : undefined}>
                  <b aria-hidden="true">{n}</b>
                  {open ? (
                    <button type="button" onClick={() => setStep(n)}>
                      <span>
                        {s.title}
                        <small>{s.hint}</small>
                      </span>
                    </button>
                  ) : (
                    <span>
                      {s.title}
                      <small>{s.hint}</small>
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
          <div className="ds-wizard-body">
            {step === 1 && (
              <StepInfo
                d={d}
                editable={editable}
                busy={busy === "info"}
                onSave={(body) =>
                  act("info", async () => {
                    if (!d) {
                      const created = await api.createDossier(body);
                      notify("Đã tạo hồ sơ nháp");
                      router.replace(`/dashboard/dossiers/${created.id}`);
                      setD(await api.dossier(created.id));
                    } else {
                      await api.patchDossier(d.id, body);
                      await reload();
                      notify("Đã lưu thông tin tài sản");
                    }
                    setStep(2);
                  })
                }
              />
            )}
            {step === 2 && d && (
              <StepCertificate
                d={d}
                editable={editable}
                busy={busy === "cert"}
                onSave={(body) =>
                  act("cert", async () => {
                    await api.patchDossier(d.id, body);
                    await reload();
                    notify("Đã lưu giấy chứng nhận");
                    setStep(3);
                  })
                }
              />
            )}
            {step === 3 && d && (
              <StepSpv
                d={d}
                editable={editable}
                defaultWallet={user?.address ?? ""}
                busy={busy === "spv"}
                onSave={(supply, spv) =>
                  act("spv", async () => {
                    await api.patchDossier(d.id, { max_supply_tokens: supply });
                    await api.putSpv(d.id, spv);
                    await reload();
                    notify("Đã lưu cấu trúc token và SPV");
                    setStep(4);
                  })
                }
              />
            )}
            {step === 4 && d && (
              <StepSubmit
                d={d}
                busy={busy === "submit"}
                onSubmit={() =>
                  act("submit", async () => {
                    await api.moveDossier(d.id, { to: "submitted" });
                    await reload();
                    notify("Đã nộp hồ sơ, chờ Compliance thẩm định");
                  })
                }
              />
            )}
            {step === 5 && d && (
              <StepTokenize
                d={d}
                busy={busy === "tokenize"}
                onTokenize={(symbol) =>
                  act("tokenize", async () => {
                    const out = await api.tokenizeDossier(d.id, symbol);
                    await reload();
                    notify(`Đã tạo token ${symbol} tại ${shortAddr(out.token_address)}`);
                    setStep(6);
                  })
                }
              />
            )}
            {step === 6 && d && (
              <StepTerms
                d={d}
                busy={busy === "terms"}
                onCreate={(body) =>
                  act("terms", async () => {
                    await api.createOffering(d.id, body);
                    await reload();
                    notify("Đã lưu điều khoản (bản nháp)");
                    setStep(7);
                  })
                }
              />
            )}
            {step === 7 && d && (
              <StepSchedule
                d={d}
                busy={busy}
                onSchedule={(o) =>
                  act("schedule", async () => {
                    await api.moveOffering(o.id, { to: "scheduled" });
                    await reload();
                    notify("Đợt chào bán đã ghi lên chain");
                  })
                }
                onCancel={(o, reason) =>
                  act("cancel", async () => {
                    await api.moveOffering(o.id, { to: "cancelled", reason });
                    await reload();
                    notify("Đã hủy bản nháp đợt chào bán");
                    setStep(6);
                  })
                }
              />
            )}
          </div>
        </div>
      )}

      {d?.timeline && (
        <section className="ds-panel" style={{ marginTop: 24 }} aria-labelledby="tl">
          <div className="ds-panel-head">
            <h2 id="tl">Nhật ký hồ sơ</h2>
            <span className="ds-faint">Chuỗi băm, kiểm tra tại Nhật ký kiểm toán</span>
          </div>
          <div className="ds-panel-body">
            <Timeline rows={d.timeline} entity="asset" />
          </div>
        </section>
      )}
    </>
  );
}

// ---------------------------------------------------------------- step 1

function StepInfo({ d, editable, busy, onSave }: {
  d: Dossier | null;
  editable: boolean;
  busy: boolean;
  onSave: (body: { title: string; subtype: string; address: string; area_m2: number | null; description: string }) => void;
}) {
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    onSave({
      title: String(fd.get("title") || "").trim(),
      subtype: String(fd.get("subtype") || ""),
      address: String(fd.get("address") || "").trim(),
      area_m2: fd.get("area_m2") ? Number(fd.get("area_m2")) : null,
      description: String(fd.get("description") || ""),
    });
  }
  return (
    <form onSubmit={submit} className="ds-stack">
      <h2>1. Thông tin tài sản</h2>
      <Field id="title" label="Tên tài sản" hint="Ví dụ: Căn hộ 2PN Lam Sơn Residence, B-1207">
        <input id="title" name="title" className="ds-input" required maxLength={256} defaultValue={d?.title ?? ""} disabled={!editable} autoComplete="off" />
      </Field>
      <div className="ds-grid2">
        <Field id="subtype" label="Loại tài sản">
          <select id="subtype" name="subtype" className="ds-input" defaultValue={d?.subtype || "apartment"} disabled={!editable}>
            {SUBTYPES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </Field>
        <Field id="area_m2" label="Diện tích sử dụng">
          <div className="ds-affix">
            <input id="area_m2" name="area_m2" className="ds-input num" type="number" min="1" step="0.1" required defaultValue={d?.area_m2 ?? ""} disabled={!editable} inputMode="decimal" />
            <span>m²</span>
          </div>
        </Field>
      </div>
      <Field id="address" label="Địa chỉ" hint="Theo giấy chứng nhận, ghi cả phường và tỉnh / thành phố">
        <input id="address" name="address" className="ds-input" required maxLength={512} defaultValue={d?.address ?? ""} disabled={!editable} autoComplete="street-address" />
      </Field>
      <Field id="description" label="Mô tả cho nhà đầu tư" hint="Hiện trạng, hợp đồng thuê, điểm cần lưu ý">
        <textarea id="description" name="description" className="ds-textarea" defaultValue={d?.description ?? ""} disabled={!editable} />
      </Field>
      {editable && (
        <div className="ds-wizard-foot">
          <span className="ds-faint">Lưu nháp, chưa gửi cho ai</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? "Đang lưu…" : d ? "Lưu và tiếp tục" : "Tạo hồ sơ nháp"}
          </Button>
        </div>
      )}
    </form>
  );
}

// ---------------------------------------------------------------- step 2

function StepCertificate({ d, editable, busy, onSave }: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  onSave: (body: { certificate_no: string; certificate_sha256: string }) => void;
}) {
  const [hash, setHash] = useState(d.certificate_sha256);
  const [fileName, setFileName] = useState("");
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        onSave({ certificate_no: String(fd.get("certificate_no") || "").trim(), certificate_sha256: hash });
      }}
    >
      <h2>2. Giấy chứng nhận quyền sử dụng đất, quyền sở hữu</h2>
      <Notice tone="legal">
        Chỉ mã băm SHA-256 của bản scan được lưu và đối chiếu; Compliance kiểm tra bản gốc trong bước thẩm định.
      </Notice>
      <Field id="certificate_no" label="Số vào sổ cấp GCN" hint="Ví dụ: CS 02218">
        <input id="certificate_no" name="certificate_no" className="ds-input num" required maxLength={64} defaultValue={d.certificate_no} disabled={!editable} autoComplete="off" />
      </Field>
      <div className="ds-drop">
        <div>
          <strong>Bản scan GCN</strong>
          <p className="ds-faint">{fileName ? `${fileName}, đã tính mã băm trên máy bạn` : "PDF hoặc ảnh, cả hai mặt"}</p>
        </div>
        {editable && (
          <label className="ds-btn ds-btn-secondary">
            Chọn tệp
            <input
              type="file"
              className="sr-only"
              accept=".pdf,image/*"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                setFileName(f.name);
                setHash(await sha256File(f));
              }}
            />
          </label>
        )}
      </div>
      <Field id="certificate_sha256" label="Mã băm SHA-256" hint="Tự điền khi chọn tệp; có thể dán mã băm đã có">
        <input
          id="certificate_sha256"
          className="ds-input ds-hash"
          value={hash}
          onChange={(e) => setHash(e.target.value.trim().toLowerCase())}
          pattern="^[0-9a-f]{64}$"
          required
          disabled={!editable}
          spellCheck={false}
          autoComplete="off"
        />
      </Field>
      {editable && (
        <div className="ds-wizard-foot">
          <span className="ds-faint">Bước 2 trên 7</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? "Đang lưu…" : "Lưu và tiếp tục"}
          </Button>
        </div>
      )}
    </form>
  );
}

// ---------------------------------------------------------------- step 3

function StepSpv({ d, editable, busy, defaultWallet, onSave }: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  defaultWallet: string;
  onSave: (supply: number, spv: { name: string; enterprise_code: string; registered_address: string; wallet_address: string; charter_sha256: string }) => void;
}) {
  const [charter, setCharter] = useState(d.spv?.charter_sha256 ?? "");
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        onSave(Number(fd.get("supply")), {
          name: String(fd.get("spv_name") || "").trim(),
          enterprise_code: String(fd.get("enterprise_code") || "").trim(),
          registered_address: String(fd.get("registered_address") || "").trim(),
          wallet_address: String(fd.get("wallet_address") || "").trim(),
          charter_sha256: charter,
        });
      }}
    >
      <h2>3. Cấu trúc token và SPV</h2>
      <Field id="supply" label="Tổng cung tối đa" hint="Cố định khi token hóa; gồm phần chào bán và phần issuer giữ lại">
        <div className="ds-affix">
          <input id="supply" name="supply" className="ds-input num" type="number" min="1" step="1" required defaultValue={d.max_supply_tokens || ""} disabled={!editable} inputMode="numeric" />
          <span>token</span>
        </div>
      </Field>
      <hr className="ds-rule" />
      <div className="ds-grid2">
        <Field id="spv_name" label="Tên pháp nhân SPV">
          <input id="spv_name" name="spv_name" className="ds-input" required defaultValue={d.spv?.name ?? ""} disabled={!editable} autoComplete="organization" />
        </Field>
        <Field id="enterprise_code" label="Mã số doanh nghiệp">
          <input id="enterprise_code" name="enterprise_code" className="ds-input num" defaultValue={d.spv?.enterprise_code ?? ""} disabled={!editable} autoComplete="off" />
        </Field>
      </div>
      <Field id="registered_address" label="Địa chỉ trụ sở">
        <input id="registered_address" name="registered_address" className="ds-input" defaultValue={d.spv?.registered_address ?? ""} disabled={!editable} />
      </Field>
      <Field id="wallet_address" label="Ví nhận tiền của SPV" hint="Tiền chào bán (trừ phí nền tảng) được chuyển về ví này khi phân bổ">
        <input id="wallet_address" name="wallet_address" className="ds-input ds-hash" pattern="^0x[0-9a-fA-F]{40}$" defaultValue={d.spv?.wallet_address ?? defaultWallet} disabled={!editable} spellCheck={false} />
      </Field>
      <div className="ds-drop">
        <div>
          <strong>Điều lệ SPV</strong>
          <p className="ds-faint ds-hash">{charter ? charter : "Tùy chọn, chỉ lưu mã băm"}</p>
        </div>
        {editable && (
          <label className="ds-btn ds-btn-secondary">
            Chọn tệp
            <input type="file" className="sr-only" accept=".pdf" onChange={async (e) => e.target.files?.[0] && setCharter(await sha256File(e.target.files[0]))} />
          </label>
        )}
      </div>
      {d.spv && (
        <p className="ds-faint">
          Trạng thái SPV: {d.spv.status === "registered" ? "Compliance đã xác nhận đăng ký" : "chờ Compliance xác nhận"}.
        </p>
      )}
      {editable && (
        <div className="ds-wizard-foot">
          <span className="ds-faint">Sửa SPV sẽ cần Compliance xác nhận lại</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? "Đang lưu…" : "Lưu và tiếp tục"}
          </Button>
        </div>
      )}
    </form>
  );
}

// ---------------------------------------------------------------- step 4

function StepSubmit({ d, busy, onSubmit }: { d: Dossier; busy: boolean; onSubmit: () => void }) {
  const checks = completeness(d);
  const ready = checks.every((c) => c.ok);
  const lastReason = [...(d.timeline ?? [])].reverse().find((t) => t.to_state === "needs_info" || t.to_state === "rejected");
  return (
    <div className="ds-stack">
      <h2>4. Nộp và xét duyệt</h2>
      <ul className="ds-check" aria-label="Điều kiện nộp hồ sơ">
        {checks.map((c) => (
          <li key={c.key}>
            <Tag tone={c.ok ? "good" : "action"}>{c.ok ? "Đủ" : "Thiếu"}</Tag>
            <span>{c.label}</span>
          </li>
        ))}
      </ul>
      {d.state === "needs_info" && lastReason && <Notice tone="action">Compliance yêu cầu bổ sung: {lastReason.reason}</Notice>}
      {d.state === "rejected" && lastReason && <Notice tone="action">Hồ sơ bị từ chối ({lastReason.reason_code}): {lastReason.reason}</Notice>}
      <dl className="ds-dl">
        <dt>Bước hiện tại</dt>
        <dd>
          <AssetStateTag state={d.state} />
        </dd>
        <dt>Người xử lý</dt>
        <dd>
          {d.state === "submitted" || d.state === "legal_review"
            ? "Compliance"
            : d.state === "listing_review"
              ? "Admin nền tảng"
              : EDITABLE.includes(d.state)
                ? "Bạn"
                : "Không còn chờ duyệt"}
        </dd>
      </dl>
      {d.allowed_transitions.includes("submitted") && (
        <div className="ds-wizard-foot">
          <span className="ds-faint">{ready ? "Sau khi nộp, các bước 1 đến 3 bị khóa" : "Hoàn thiện các mục còn thiếu trước khi nộp"}</span>
          <Button variant="primary" onClick={onSubmit} disabled={!ready || busy}>
            {busy ? "Đang nộp…" : "Nộp hồ sơ"}
          </Button>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- step 5

function StepTokenize({ d, busy, onTokenize }: { d: Dossier; busy: boolean; onTokenize: (symbol: string) => void }) {
  if (d.token_address)
    return (
      <div className="ds-stack">
        <h2>5. Token hóa</h2>
        <div className="ds-ok-box">Token đã tạo, tổng cung tối đa {n0(d.max_supply_tokens)}. Chỉ hợp đồng ký quỹ được mint khi đợt chào bán thành công.</div>
        <dl className="ds-dl">
          <dt>Địa chỉ token</dt>
          <dd className="ds-hash">{d.token_address}</dd>
          {d.real_estate_id && (
            <>
              <dt>Trang tài sản</dt>
              <dd>
                <Link href={`/dashboard/assets/${d.real_estate_id}`}>Mở trang tài sản #{d.real_estate_id}</Link>
              </dd>
            </>
          )}
        </dl>
      </div>
    );
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        onTokenize(String(new FormData(e.currentTarget).get("symbol") || "").trim().toUpperCase());
      }}
    >
      <h2>5. Token hóa</h2>
      <p className="ds-muted">
        Tạo token ERC-3643 cho tài sản đã duyệt. Tổng cung {n0(d.max_supply_tokens)} token là cố định; issuer không tự mint được.
      </p>
      <Field id="symbol" label="Mã token" hint="2 đến 11 ký tự in hoa hoặc số, ví dụ LSB1207">
        <input id="symbol" name="symbol" className="ds-input num" required pattern="^[A-Za-z0-9]{2,11}$" maxLength={11} autoComplete="off" spellCheck={false} />
      </Field>
      <div className="ds-wizard-foot">
        <span className="ds-faint">Giao dịch ký bằng ví issuer của nền tảng</span>
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Đang tạo token…" : "Tạo token"}
        </Button>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- step 6

/** Spec decision 4: offerings default to 50 mUSDC per token; the issuer may change it per asset. */
const DEFAULT_PRICE_MUSDC = 50;

function StepTerms({ d, busy, onCreate }: { d: Dossier; busy: boolean; onCreate: (body: Parameters<typeof api.createOffering>[1]) => void }) {
  const existing = draftOffering(d) ?? liveOffering(d);
  const defaults = useMemo(() => {
    const now = new Date(Date.now() + 10 * 60 * 1000);
    const close = new Date(Date.now() + 14 * 86400 * 1000);
    return { opens: utcToLocalInput(now.toISOString()), closes: utcToLocalInput(close.toISOString()) };
  }, []);
  if (existing)
    return (
      <div className="ds-stack">
        <h2>6. Điều khoản chào bán</h2>
        <TermsSummary o={existing} />
      </div>
    );
  const valuation = Number(d.valuation_raw || 0) / 1e6;
  const perToken = d.max_supply_tokens ? Math.max(1, Math.round(valuation / d.max_supply_tokens)) : 0;
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const v = (k: string) => Number(fd.get(k) || 0);
        onCreate({
          price_raw: String(Math.round(v("price") * 1e6)),
          soft_cap_tokens: v("soft"),
          hard_cap_tokens: v("hard"),
          min_purchase_tokens: v("min") || 1,
          tier1_max_tokens: v("tier1"),
          tier2_max_tokens: v("tier2"),
          opens_at: localToUtcIso(String(fd.get("opens"))),
          closes_at: localToUtcIso(String(fd.get("closes"))),
          fee_bps: v("fee_bps"),
          retained_tokens: v("retained"),
          retained_lockup_days: v("lockup"),
          foreign_only: fd.get("foreign_only") === "on",
        });
      }}
    >
      <h2>6. Điều khoản chào bán</h2>
      <p className="ds-muted">
        Giá mặc định {DEFAULT_PRICE_MUSDC} mUSDC mỗi token, Issuer được đổi. Định giá {musdc(d.valuation_raw)} mUSDC trên {n0(d.max_supply_tokens)} token,
        tức khoảng {n0(perToken)} mUSDC mỗi token.
      </p>
      <div className="ds-grid3">
        <Field id="price" label="Giá mỗi token">
          <div className="ds-affix">
            <input id="price" name="price" className="ds-input num" type="number" min="0.01" step="0.01" required defaultValue={DEFAULT_PRICE_MUSDC} inputMode="decimal" />
            <span>mUSDC</span>
          </div>
        </Field>
        <Field id="soft" label="Soft cap" hint="Không đạt thì hoàn tiền 100%">
          <input id="soft" name="soft" className="ds-input num" type="number" min="1" step="1" required inputMode="numeric" />
        </Field>
        <Field id="hard" label="Hard cap" hint="Số token chào bán tối đa">
          <input id="hard" name="hard" className="ds-input num" type="number" min="1" step="1" required inputMode="numeric" />
        </Field>
        <Field id="min" label="Mua tối thiểu">
          <input id="min" name="min" className="ds-input num" type="number" min="1" step="1" defaultValue={1} inputMode="numeric" />
        </Field>
        <Field id="tier1" label="Hạn mức KYC cấp 1" hint="0 là không cho cấp 1 mua">
          <input id="tier1" name="tier1" className="ds-input num" type="number" min="0" step="1" required inputMode="numeric" />
        </Field>
        <Field id="tier2" label="Hạn mức KYC cấp 2">
          <input id="tier2" name="tier2" className="ds-input num" type="number" min="0" step="1" required inputMode="numeric" />
        </Field>
        <Field id="opens" label="Mở nhận đăng ký">
          <input id="opens" name="opens" className="ds-input" type="datetime-local" required defaultValue={defaults.opens} />
        </Field>
        <Field id="closes" label="Đóng đợt">
          <input id="closes" name="closes" className="ds-input" type="datetime-local" required defaultValue={defaults.closes} />
        </Field>
        <Field id="fee_bps" label="Phí nền tảng" hint="Điểm cơ bản, 150 là 1,5%">
          <input id="fee_bps" name="fee_bps" className="ds-input num" type="number" min="0" max="1000" step="1" defaultValue={150} inputMode="numeric" />
        </Field>
        <Field id="retained" label="Issuer giữ lại">
          <div className="ds-affix">
            <input id="retained" name="retained" className="ds-input num" type="number" min="0" step="1" defaultValue={0} inputMode="numeric" />
            <span>token</span>
          </div>
        </Field>
        <Field id="lockup" label="Khóa phần giữ lại">
          <div className="ds-affix">
            <input id="lockup" name="lockup" className="ds-input num" type="number" min="0" step="1" defaultValue={365} inputMode="numeric" />
            <span>ngày</span>
          </div>
        </Field>
      </div>
      <label className="ds-checkrow">
        <input type="checkbox" name="foreign_only" />
        <span>Chỉ dành cho nhà đầu tư nước ngoài (cần token cho phép 100% sở hữu nước ngoài)</span>
      </label>
      <div className="ds-wizard-foot">
        <span className="ds-faint">Lưu dạng nháp; chưa có gì lên chain</span>
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Đang lưu…" : "Lưu điều khoản"}
        </Button>
      </div>
    </form>
  );
}

function TermsSummary({ o }: { o: WfOffering }) {
  return (
    <dl className="ds-dl">
      <dt>Trạng thái</dt>
      <dd>
        <OfferingStateTag state={o.state} />
      </dd>
      <dt>Giá</dt>
      <dd className="num">{musdc(o.price_raw)} mUSDC mỗi token</dd>
      <dt>Soft cap, hard cap</dt>
      <dd className="num">
        {n0(o.soft_cap_tokens)} / {n0(o.hard_cap_tokens)} token
      </dd>
      <dt>Hạn mức cấp 1, cấp 2</dt>
      <dd className="num">
        {n0(o.tier1_max_tokens)} / {n0(o.tier2_max_tokens)} token
      </dd>
      <dt>Thời gian</dt>
      <dd>
        {isoTime(o.opens_at)} đến {isoTime(o.closes_at)}
      </dd>
      <dt>Phí nền tảng</dt>
      <dd className="num">{(o.fee_bps / 100).toLocaleString("vi-VN")}%</dd>
      <dt>Issuer giữ lại</dt>
      <dd className="num">
        {n0(o.retained_tokens)} token, khóa {n0(o.retained_lockup_days)} ngày
      </dd>
      {o.chain_offering_id != null && (
        <>
          <dt>Mã đợt trên chain</dt>
          <dd className="num">#{o.chain_offering_id}</dd>
        </>
      )}
    </dl>
  );
}

// ---------------------------------------------------------------- step 7

function StepSchedule({ d, busy, onSchedule, onCancel }: {
  d: Dossier;
  busy: string | null;
  onSchedule: (o: WfOffering) => void;
  onCancel: (o: WfOffering, reason: string) => void;
}) {
  const draft = draftOffering(d);
  const live = liveOffering(d);
  const [reason, setReason] = useState("");
  if (live)
    return (
      <div className="ds-stack">
        <h2>7. Lên lịch</h2>
        <div className="ds-ok-box">Đợt chào bán đã ghi lên chain. Theo dõi đăng ký, chốt đợt và phân bổ ở trang đợt chào bán.</div>
        <TermsSummary o={live} />
        <div>
          <Link className="ds-btn ds-btn-primary" href={`/dashboard/offerings/${live.id}`}>
            Mở trang đợt chào bán
          </Link>
        </div>
      </div>
    );
  if (!draft) return <p className="ds-faint">Lưu điều khoản ở bước 6 trước.</p>;
  return (
    <div className="ds-stack">
      <h2>7. Lên lịch</h2>
      <TermsSummary o={draft} />
      <Notice tone="action">
        Lên lịch sẽ ghi điều khoản lên OfferingEscrow và không sửa được nữa; muốn đổi thì hủy đợt và lập đợt mới.
      </Notice>
      <div className="ds-wizard-foot">
        <div className="ds-row">
          <label className="sr-only" htmlFor="cancel-reason">
            Lý do hủy bản nháp
          </label>
          <input id="cancel-reason" className="ds-input" style={{ width: 240 }} placeholder="Lý do hủy…" value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button variant="danger" disabled={!reason.trim() || busy === "cancel"} onClick={() => onCancel(draft, reason.trim())}>
            Hủy bản nháp
          </Button>
        </div>
        <Button variant="primary" disabled={busy === "schedule"} onClick={() => onSchedule(draft)}>
          {busy === "schedule" ? "Đang ghi lên chain…" : "Lên lịch trên chain"}
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- compliance / admin

function ReviewPanel({ d, reload, act, busy, notify }: {
  d: Dossier;
  reload: () => Promise<Dossier>;
  act: (key: string, fn: () => Promise<void>) => void;
  busy: string | null;
  notify: (t: string) => void;
}) {
  const { role } = useShell();
  const canReview = role === "compliance" && d.state === "legal_review";
  const [checks, setChecks] = useState<Record<string, boolean>>(
    Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, !!d.legal_checklist?.[i.key]?.passed]))
  );
  const [notes, setNotes] = useState<Record<string, string>>(
    Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, d.legal_checklist?.[i.key]?.note ?? ""]))
  );
  const [reason, setReason] = useState("");
  const [code, setCode] = useState("");
  const moves = d.allowed_transitions.filter((t) => t !== "offering");

  return (
    <div className="ds-split">
      <div className="ds-stack">
        <section className="ds-panel" aria-labelledby="facts">
          <div className="ds-panel-head">
            <h2 id="facts">Hồ sơ issuer nộp</h2>
          </div>
          <div className="ds-panel-body">
            <dl className="ds-dl">
              <dt>Loại, diện tích</dt>
              <dd>
                {SUBTYPES.find((s) => s.value === d.subtype)?.label ?? d.subtype}, {n0(d.area_m2)} m²
              </dd>
              <dt>Địa chỉ</dt>
              <dd>{d.address}</dd>
              <dt>Giấy chứng nhận</dt>
              <dd className="num">{d.certificate_no || "—"}</dd>
              <dt>Mã băm bản scan</dt>
              <dd className="ds-hash">{d.certificate_sha256 || "—"}</dd>
              <dt>Tổng cung</dt>
              <dd className="num">{n0(d.max_supply_tokens)} token</dd>
              <dt>SPV</dt>
              <dd>
                {d.spv ? `${d.spv.name}, MSDN ${d.spv.enterprise_code || "—"}` : "Chưa có"}
                {d.spv && <span className="block ds-hash">{d.spv.wallet_address}</span>}
              </dd>
              {d.description && (
                <>
                  <dt>Mô tả</dt>
                  <dd>{d.description}</dd>
                </>
              )}
            </dl>
          </div>
        </section>

        <form
          className="ds-panel"
          aria-labelledby="legal"
          onSubmit={(e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            const until = String(fd.get("valid_until") || "");
            act("legal", async () => {
              await api.putLegalReview(d.id, {
                legal_checklist: Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, { passed: checks[i.key], note: notes[i.key] }])),
                valuation_raw: fd.get("valuation") ? String(Math.round(Number(fd.get("valuation")) * 1e6)) : undefined,
                valuation_valid_until: until ? localToUtcIso(until) : undefined,
                spv_status: fd.get("spv_registered") === "on" ? "registered" : "pending",
              });
              await reload();
              notify("Đã lưu kết quả thẩm định");
            });
          }}
        >
          <div className="ds-panel-head">
            <h2 id="legal">Thẩm định pháp lý</h2>
            {!canReview && <span className="ds-faint">Chỉ sửa được ở bước thẩm định pháp lý</span>}
          </div>
          <div className="ds-panel-body ds-stack">
            <ul className="ds-check" aria-label="Danh mục pháp lý">
              {LEGAL_ITEMS.map((i) => (
                <li key={i.key} style={{ gridTemplateColumns: "28px 1fr 220px", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    id={`chk-${i.key}`}
                    checked={checks[i.key]}
                    disabled={!canReview}
                    onChange={(e) => setChecks({ ...checks, [i.key]: e.target.checked })}
                    style={{ width: 16, height: 16, accentColor: "var(--ds-jade)" }}
                  />
                  <label htmlFor={`chk-${i.key}`}>{i.label}</label>
                  <input
                    className="ds-input"
                    aria-label={`Ghi chú: ${i.label}`}
                    placeholder="Ghi chú…"
                    value={notes[i.key]}
                    disabled={!canReview}
                    onChange={(e) => setNotes({ ...notes, [i.key]: e.target.value })}
                  />
                </li>
              ))}
            </ul>
            <div className="ds-grid2">
              <Field id="valuation" label="Định giá độc lập">
                <div className="ds-affix">
                  <input id="valuation" name="valuation" className="ds-input num" type="number" min="0" step="1" defaultValue={d.valuation_raw ? Number(d.valuation_raw) / 1e6 : ""} disabled={!canReview} inputMode="numeric" />
                  <span>mUSDC</span>
                </div>
              </Field>
              <Field id="valid_until" label="Chứng thư còn hạn đến">
                <input id="valid_until" name="valid_until" className="ds-input" type="datetime-local" defaultValue={utcToLocalInput(d.valuation_valid_until)} disabled={!canReview} />
              </Field>
            </div>
            <label className="ds-checkrow">
              <input type="checkbox" name="spv_registered" defaultChecked={d.spv?.status === "registered"} disabled={!canReview || !d.spv} />
              <span>Đã đối chiếu đăng ký doanh nghiệp của SPV</span>
            </label>
            {canReview && (
              <div>
                <Button type="submit" variant="secondary" disabled={busy === "legal"}>
                  {busy === "legal" ? "Đang lưu…" : "Lưu kết quả thẩm định"}
                </Button>
              </div>
            )}
          </div>
        </form>
      </div>

      <aside className="ds-panel ds-sticky" aria-labelledby="decide">
        <div className="ds-panel-head">
          <h2 id="decide">Quyết định</h2>
          <AssetStateTag state={d.state} />
        </div>
        <div className="ds-panel-body ds-stack">
          {moves.length === 0 ? (
            <p className="ds-muted">Không có bước nào vai trò của bạn được làm ở trạng thái này.</p>
          ) : (
            <>
              {moves.some((m) => NEEDS_REASON.has(m)) && (
                <Field id="reason" label="Lý do" hint="Bắt buộc khi yêu cầu bổ sung, từ chối hoặc trả về">
                  <textarea id="reason" className="ds-textarea" value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
              )}
              {moves.some((m) => NEEDS_REASON_CODE.has(m)) && (
                <Field id="code" label="Mã lý do từ chối" hint="Ví dụ: GCN_KHONG_KHOP">
                  <input id="code" className="ds-input num" value={code} onChange={(e) => setCode(e.target.value)} />
                </Field>
              )}
              {moves.map((to) => (
                <Button
                  key={to}
                  block
                  variant={to === "rejected" ? "danger" : NEEDS_REASON.has(to) || to === "legal_review" && d.state === "listing_review" ? "secondary" : "primary"}
                  disabled={busy === `move-${to}` || (NEEDS_REASON.has(to) && !reason.trim()) || (NEEDS_REASON_CODE.has(to) && !code.trim())}
                  onClick={() =>
                    (to !== "rejected" || window.confirm("Từ chối hồ sơ này? Issuer sẽ phải lập hồ sơ mới.")) &&
                    act(`move-${to}`, async () => {
                      await api.moveDossier(d.id, { to, reason: reason.trim(), reason_code: code.trim() });
                      await reload();
                      setReason("");
                      notify(`Đã chuyển: ${MOVE_LABEL[to] ?? to}`);
                    })
                  }
                >
                  {to === "legal_review" && d.state === "listing_review" ? "Trả về thẩm định" : (MOVE_LABEL[to] ?? to)}
                </Button>
              ))}
            </>
          )}
          {d.offerings?.map((o) => (
            <Link key={o.id} href={`/dashboard/offerings/${o.id}`} className="ds-btn ds-btn-quiet">
              Đợt chào bán #{o.id}
            </Link>
          ))}
        </div>
      </aside>
    </div>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "compliance", "admin"]}>
      <Suspense fallback={<p className="ds-empty">Đang tải…</p>}>
        <DossierPage />
      </Suspense>
    </AppShell>
  );
}
