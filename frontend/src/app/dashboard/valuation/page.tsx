"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { Factors, ModelFacts, RangeBar, usdcWhole, vnd } from "@/components/valuation/parts";
import {
  valuationApi,
  type AiValuation,
  type AppraisalRow,
  type ModelCard,
  type OnchainValuation,
  type SignedAppraisal,
  type ValuationAsset,
  type ValuationInputs,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, dateTime, duration, friendlyError, fromRaw, shortAddr, toRaw, usdc } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";
import { useBusy, useData } from "@/lib/useData";

type Tone = "plain" | "ok" | "bad" | "warn" | "info";

function onchainState(on: OnchainValuation | null): { tone: Tone; text: string } {
  if (!on) return { tone: "plain", text: "Chưa thẩm định" };
  if (on.flagged) return { tone: "bad", text: "Gắn cờ: cần thêm thẩm định viên" };
  if (!on.fresh) return { tone: "warn", text: "Hết hạn" };
  return { tone: "ok", text: "Còn hạn" };
}

const STATUS: Record<string, { tone: Tone; text: string }> = {
  draft: { tone: "plain", text: "Chờ chữ ký ví" },
  pending: { tone: "info", text: "Đã ký, chờ nộp" },
  recorded: { tone: "ok", text: "Đã ghi on-chain" },
  rejected: { tone: "bad", text: "Bị từ chối" },
  superseded: { tone: "plain", text: "Đã thay thế" },
};

function guessInputs(asset: ValuationAsset | undefined, last: AiValuation | null | undefined): ValuationInputs {
  if (last) return { ...last.inputs };
  const loc = (asset?.location ?? "").toLowerCase();
  const hanoi = /hà nội|ha noi|hn\b|cầu giấy|đống đa|ba đình|hoàn kiếm|tây hồ|thanh xuân/.test(loc);
  const q = /q\.?\s?(\d{1,2})\b|quận\s?(\d{1,2})/.exec(loc);
  return {
    property_type: ["house", "land", "apartment", "villa", "shophouse"].includes(asset?.subtype ?? "") ? asset!.subtype : "apartment",
    province: hanoi ? "Hà Nội" : "Hồ Chí Minh",
    district: hanoi ? "Cầu Giấy" : q ? `Quận ${q[1] ?? q[2]}` : "Quận 7",
    area_m2: asset?.area_m2 ?? 75,
    legal_status: "so_do_hong",
    location_kind: "khong_ro",
    bedrooms: 2,
  };
}

function AiPanel({
  card,
  asset,
  last,
  appraised,
  readOnly = false,
  onDone,
}: {
  card: ModelCard;
  asset: ValuationAsset;
  last: AiValuation | null;
  appraised: string | null;
  readOnly?: boolean;
  onDone: (v: AiValuation) => void;
}) {
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const [form, setForm] = useState<ValuationInputs>(() => guessInputs(asset, last));
  const [result, setResult] = useState<AiValuation | null>(last);
  useEffect(() => {
    setForm(guessInputs(asset, last));
    setResult(last);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asset.asset_id, last?.id]);
  const districts = card.options.districts[form.province] ?? [];
  const set = (k: keyof ValuationInputs, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const numeric = (k: keyof ValuationInputs, label: string, hint: string) => (
    <Field label={label}>
      <input className="input" inputMode="decimal" placeholder={hint} value={(form[k] as string | number | null | undefined) ?? ""} onChange={(e) => set(k, e.target.value)} />
    </Field>
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (readOnly) return;
    void run("estimate", async () => {
      try {
        const clean: ValuationInputs = { ...form };
        for (const k of ["floors", "bedrooms", "frontage_m", "road_width_m"] as const) if (clean[k] === "") clean[k] = null;
        const r = await valuationApi.estimate(clean, asset.asset_id);
        setResult(r);
        notify(`AI ước tính ${vnd(r.estimate_vnd)} (${usdc(r.estimate_usdc)})`);
        onDone(r);
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <Card title="Ước tính của mô hình AI" actions={<span className="mono text-[var(--muted)]">{card.version}</span>}>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <form className="grid content-start gap-3" onSubmit={submit}>
          <fieldset disabled={readOnly} className="m-0 grid grid-cols-2 gap-3 border-0 p-0">
            <Field label="Loại hình">
              <select className="input" value={form.property_type} onChange={(e) => set("property_type", e.target.value)}>
                {Object.entries(card.options.property_types).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Diện tích (m²)">
              <input className="input" inputMode="decimal" required value={form.area_m2} onChange={(e) => set("area_m2", e.target.value)} />
            </Field>
            <Field label="Tỉnh / thành">
              <select
                className="input"
                value={form.province}
                onChange={(e) => setForm((f) => ({ ...f, province: e.target.value, district: card.options.districts[e.target.value]?.[0] ?? "" }))}
              >
                {Object.keys(card.options.districts).map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            </Field>
            <Field label="Quận / huyện">
              <select className="input" value={form.district} onChange={(e) => set("district", e.target.value)}>
                {!districts.includes(form.district) && <option value={form.district}>{form.district} (không có trong dữ liệu)</option>}
                {districts.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </Field>
            <Field label="Pháp lý">
              <select className="input" value={form.legal_status} onChange={(e) => set("legal_status", e.target.value)}>
                {Object.entries(card.options.legal_statuses).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Vị trí">
              <select className="input" value={form.location_kind} onChange={(e) => set("location_kind", e.target.value)}>
                {Object.entries(card.options.location_kinds).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            {numeric("bedrooms", "Phòng ngủ", "bỏ trống nếu không rõ")}
            {numeric("floors", "Số tầng", "bỏ trống nếu không rõ")}
            {numeric("frontage_m", "Mặt tiền (m)", "bỏ trống nếu không rõ")}
            {numeric("road_width_m", "Đường trước nhà (m)", "bỏ trống nếu không rõ")}
          </fieldset>
          {!readOnly ? (
            <button className="btn" type="submit" disabled={!!busy}>
              {busy === "estimate" ? "Đang tính…" : "Chạy mô hình"}
            </button>
          ) : (
            <p className="text-xs text-[var(--muted)]">Chế độ chỉ đọc (Kiểm toán): không thể chạy ước tính mới.</p>
          )}
          <p className="text-xs text-[var(--muted)]">
            Chạy ngay trên máy chủ, không gọi dịch vụ ngoài. Mỗi lần chạy được lưu kèm mã băm mô hình để thẩm định viên dẫn chiếu khi ký.
          </p>
        </form>

        <div className="min-w-0">
          {!result ? (
            <Empty>Chưa có ước tính cho tài sản này. Nhập thông số và chạy mô hình.</Empty>
          ) : (
            <div className="grid gap-5">
              <div>
                <div className="text-[13px] text-[var(--muted)]">Ước tính điểm</div>
                <div className="mt-0.5 flex flex-wrap items-baseline gap-x-3">
                  <span className="text-2xl font-bold tabular-nums">{vnd(result.estimate_vnd)}</span>
                  <span className="text-[var(--muted)] tabular-nums">≈ {usdcWhole(result.estimate_usdc)}</span>
                </div>
                <div className="mt-1 text-xs text-[var(--muted)]">
                  Khoảng 80%: {vnd(result.low_vnd)} – {vnd(result.high_vnd)} · quy đổi lab {result.vnd_per_usdc.toLocaleString("vi-VN")} ₫ = 1 mUSDC
                  {result.created_at ? ` · chạy lúc ${new Date(result.created_at).toLocaleString("vi-VN")}` : ""}
                </div>
              </div>
              <RangeBar ai={result} appraised={appraised} />
              <Factors items={result.contributions} baselineVnd={result.baseline_vnd} />
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

function SignPanel({
  asset,
  ai,
  canLabSign,
  lab,
  registry,
  onDone,
}: {
  asset: ValuationAsset;
  ai: AiValuation | null;
  canLabSign: boolean;
  lab: { index: number; label: string; address: string }[];
  registry: Record<string, string>;
  onDone: () => void;
}) {
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const [who, setWho] = useState(0);
  const [value, setValue] = useState("");
  const [days, setDays] = useState("90");
  const [note, setNote] = useState("");
  const [wallet, setWallet] = useState("");
  const [prepared, setPrepared] = useState<SignedAppraisal | null>(null);
  const [sig, setSig] = useState("");
  useEffect(() => {
    setValue(ai ? fromRaw(ai.estimate_usdc, USDC_DECIMALS) : "");
    setPrepared(null);
  }, [ai]);

  if (!ai) return <Card title="Thẩm định viên ký">{<Empty>Cần một lần chạy mô hình AI trước: bản thẩm định ký kèm số liệu và mã băm của lần chạy đó.</Empty>}</Card>;

  const raw = () => toRaw(value, USDC_DECIMALS);
  const outside = (() => {
    try {
      const v = BigInt(raw());
      return v < BigInt(ai.low_usdc) || v > BigInt(ai.high_usdc);
    } catch {
      return false;
    }
  })();

  const labSign = (e: FormEvent) => {
    e.preventDefault();
    void run("lab", async () => {
      try {
        const r = await valuationApi.labSign({ asset_id: asset.asset_id, ai_valuation_id: ai.id, appraiser_index: who, value_usdc: raw(), valid_days: Number(days), note });
        notify(`${r.appraisal.appraiser_label ?? shortAddr(r.appraisal.appraiser)} đã ký ${usdcWhole(r.appraisal.value_usdc)}`);
        setNote("");
        onDone();
      } catch (err) {
        fail(err);
      }
    });
  };
  const prepare = () =>
    run("prepare", async () => {
      try {
        const r = await valuationApi.prepare({ asset_id: asset.asset_id, ai_valuation_id: ai.id, appraiser: wallet.trim(), value_usdc: raw(), valid_days: Number(days), note });
        setPrepared(r);
        setSig("");
      } catch (err) {
        fail(err);
      }
    });
  const browserWallet = () =>
    run("wallet", async () => {
      try {
        const eth = (window as unknown as { ethereum?: { request: (a: { method: string; params: unknown[] }) => Promise<string> } }).ethereum;
        if (!eth || !prepared) throw new Error("Trình duyệt không có ví (MetaMask). Dán chữ ký từ cast wallet sign vào ô dưới.");
        setSig(await eth.request({ method: "eth_signTypedData_v4", params: [prepared.appraisal.appraiser, JSON.stringify(prepared.typed_data)] }));
      } catch (err) {
        fail(err);
      }
    });
  const attach = () =>
    run("attach", async () => {
      try {
        if (!prepared) return;
        await valuationApi.attachSignature(prepared.appraisal.id, sig.trim());
        notify("Chữ ký hợp lệ, bản thẩm định chờ nộp lên chuỗi");
        setPrepared(null);
        onDone();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <Card title="Thẩm định viên ký (EIP-712)">
      <div className="grid gap-5 xl:grid-cols-2">
        <form className="grid content-start gap-3" onSubmit={labSign}>
          <div className="grid grid-cols-[3fr_2fr] gap-3">
            <Field label="Giá thẩm định cả tài sản (mUSDC)">
              <input className="input tabular-nums" inputMode="decimal" required value={value} onChange={(e) => setValue(e.target.value)} />
            </Field>
            <Field label="Hiệu lực (ngày)">
              <input className="input" inputMode="numeric" required value={days} onChange={(e) => setDays(e.target.value)} />
            </Field>
          </div>
          {outside && (
            <p className="rounded-md bg-[var(--warn-soft)] px-3 py-2 text-xs text-[var(--warn)]">
              Giá này nằm ngoài khoảng 80% của AI ({usdcWhole(ai.low_usdc)} – {usdcWhole(ai.high_usdc)}). Nếu chỉ một thẩm định viên ký, hợp đồng sẽ gắn cờ và
              cần thêm một thẩm định viên đồng ý trước khi giá được dùng để rao bán.
            </p>
          )}
          <Field label="Ghi chú trong báo cáo (lưu IPFS, băm vào chữ ký)">
            <input className="input" placeholder="Đã khảo sát hiện trạng, đối chiếu 3 căn cùng dự án" value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          {canLabSign ? (
            <>
              <Field label="Ký bằng khóa lab của">
                <select className="input" value={who} onChange={(e) => setWho(Number(e.target.value))}>
                  {lab.map((l) => (
                    <option key={l.index} value={l.index}>
                      {l.label} · {shortAddr(l.address)} · {registry[l.address] ?? "?"}
                    </option>
                  ))}
                </select>
              </Field>
              <button className="btn" type="submit" disabled={!!busy || !value}>
                {busy === "lab" ? "Đang ký…" : "Ký bản thẩm định"}
              </button>
              <p className="text-xs text-[var(--muted)]">
                Lab giữ khóa của thẩm định viên trên máy chủ để demo, giống ví HĐQT. Ngoài thực tế họ ký trên ví riêng (cột bên).
              </p>
            </>
          ) : (
            <p className="text-xs text-[var(--muted)]">Tài khoản của bạn không giữ khóa lab của thẩm định viên. Dùng luồng ví riêng bên cạnh.</p>
          )}
        </form>

        <div className="grid content-start gap-3 border-t border-[var(--line)] pt-4 xl:border-t-0 xl:border-l xl:pt-0 xl:pl-5">
          <div className="text-[13px] font-semibold">Thẩm định viên dùng ví riêng</div>
          <Field label="Địa chỉ ví thẩm định viên">
            <input className="input mono" placeholder="0x…" value={wallet} onChange={(e) => setWallet(e.target.value)} />
          </Field>
          <button className="btn btn-ghost" type="button" disabled={!!busy || !wallet || !value} onClick={() => void prepare()}>
            {busy === "prepare" ? "Đang chuẩn bị…" : "Tạo dữ liệu cần ký"}
          </button>
          {prepared && (
            <>
              <details className="text-xs">
                <summary className="cursor-pointer text-[var(--muted)]">Typed data (eth_signTypedData_v4) · digest {shortAddr(prepared.digest)}</summary>
                <pre className="mono mt-2 max-h-56 overflow-auto rounded-md bg-[var(--surface-muted)] p-3 whitespace-pre-wrap">{JSON.stringify(prepared.typed_data, null, 2)}</pre>
              </details>
              <p className="text-xs text-[var(--muted)]">
                Ký bằng MetaMask, hoặc lưu JSON trên rồi chạy <span className="mono">cast wallet sign --data --from-file appraisal.json</span>.
              </p>
              <div className="flex gap-2">
                <button className="btn btn-ghost btn-sm" type="button" disabled={!!busy} onClick={() => void browserWallet()}>
                  Ký bằng ví trình duyệt
                </button>
              </div>
              <Field label="Chữ ký (0x…, 65 byte)">
                <input className="input mono" value={sig} onChange={(e) => setSig(e.target.value)} />
              </Field>
              <button className="btn" type="button" disabled={!!busy || !sig} onClick={() => void attach()}>
                {busy === "attach" ? "Đang kiểm…" : "Gửi chữ ký"}
              </button>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}

function PendingPanel({ asset, rows, now, minAppraisers, readOnly = false, onDone }: { asset: ValuationAsset; rows: AppraisalRow[]; now: number; minAppraisers: number; readOnly?: boolean; onDone: () => void }) {
  const { notify } = useShell();
  const { busy, run } = useBusy();
  const { lang } = useLanguage();
  const tRelay = lang === "en"
    ? {
        failed: "Could not submit to ValuationOracle",
        gas: "the relaying wallet has no ETH for gas. Use the lab faucet (Nạp thử) or ask the issuer to submit.",
      }
    : {
        failed: "Không nộp được lên ValuationOracle",
        gas: "ví nộp không có ETH để trả phí gas. Hãy dùng Nạp thử hoặc nhờ issuer nộp.",
      };
  const pending = rows.filter((r) => r.status === "pending");
  const [relayError, setRelayError] = useState<string | null>(null);
  const relay = () =>
    run("relay", async () => {
      setRelayError(null);
      try {
        const r = await valuationApi.relay(asset.asset_id);
        notify(
          `Đã ghi giá ${usdcWhole(r.onchain.value_usdc)} từ ${r.appraisers} thẩm định viên${r.onchain.flagged ? " · bị gắn cờ, cần thêm ý kiến" : ""} · ${r.gas_used.toLocaleString("vi-VN")} gas`,
          r.onchain.flagged ? "err" : "ok"
        );
        onDone();
      } catch (err) {
        const msg = friendlyError(err);
        const gas = /gas|insufficient funds|không đủ eth/i.test(err instanceof Error ? err.message : String(err));
        setRelayError(gas ? `${msg} — ${tRelay.gas}` : msg);
        // Inline message only: the toast would repeat it (S2 leftover).
      }
    });
  return (
    <Card
      title="Bản thẩm định đã ký"
      actions={
        !readOnly ? (
          <button className="btn btn-sm" type="button" disabled={!!busy || pending.length === 0} onClick={() => void relay()}>
            {busy === "relay" ? "Đang nộp…" : `Nộp ${pending.length || ""} bản lên ValuationOracle`}
          </button>
        ) : undefined
      }
      flush
    >
      {relayError && (
        <p role="alert" className="mx-4 mt-3 rounded-md bg-[var(--danger-soft)] px-3 py-2 text-sm text-[var(--danger)]">
          {tRelay.failed}: {relayError}
        </p>
      )}
      {rows.length === 0 ? (
        <Empty>Chưa có bản thẩm định nào.</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Thẩm định viên</th>
              <th className="text-right">Giá</th>
              <th>So với AI</th>
              <th>Hiệu lực</th>
              <th>Trạng thái</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 12).map((r) => {
              const st = STATUS[r.status] ?? { tone: "plain" as Tone, text: r.status };
              const left = r.valid_until - now;
              return (
                <tr key={r.id}>
                  <td>
                    <div className="font-medium">{r.appraiser_label ?? "Ví ngoài"}</div>
                    <div className="mono text-[var(--muted)]">{shortAddr(r.appraiser)}</div>
                  </td>
                  <td className="text-right tabular-nums">{usdcWhole(r.value_usdc)}</td>
                  <td>{r.outside_ai_range ? <Badge tone="warn">Ngoài khoảng 80%</Badge> : <span className="text-xs text-[var(--muted)]">Trong khoảng</span>}</td>
                  <td className="text-xs tabular-nums">{left > 0 ? `còn ${duration(left)}` : "đã hết"}</td>
                  <td>
                    <Badge tone={st.tone}>{st.text}</Badge>
                    {r.error && <div className="mt-1 max-w-[260px] text-xs text-[var(--danger)]">{r.error}</div>}
                    {r.report_cid && <div className="mono mt-1 text-[var(--muted)]" title={r.report_cid}>báo cáo {r.report_cid.slice(0, 10)}…</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="border-t border-[var(--line)] px-5 py-3 text-xs text-[var(--muted)]">
        Ai cũng nộp được, kể cả nhà đầu tư: hợp đồng chỉ tin chữ ký, kiểm nonce, hạn hiệu lực và giấy phép thẩm định viên. Cần tối thiểu {minAppraisers}{" "}
        thẩm định viên; nếu giá nằm ngoài khoảng AI thì cần thêm một người.
      </p>
    </Card>
  );
}

function ValuationPage() {
  const { user } = useAuth();
  const { role, fail, notify } = useShell();
  const card = useData(valuationApi.model, fail);
  const assets = useData(valuationApi.assets, fail);
  const reg = useData(() => valuationApi.appraisers().catch(() => ({ oracle: null, appraisers: [], lab: [] })), fail);
  const [selected, setSelected] = useState<number | null>(null);
  const detail = useData(() => (selected == null ? Promise.resolve(null) : valuationApi.asset(selected)), fail);
  const { busy, run } = useBusy();
  const [addr, setAddr] = useState({ address: "", license_id: "" });

  useEffect(() => {
    if (selected == null && assets.data?.length) {
      // Deep link from governance (sale precondition warning): /dashboard/valuation?asset=<id>
      const wanted = Number(new URLSearchParams(window.location.search).get("asset"));
      if (wanted && assets.data.some((a) => a.asset_id === wanted)) {
        setSelected(wanted);
        return;
      }
      const withData = assets.data.find((a) => a.onchain || a.ai);
      setSelected((withData ?? assets.data[0]).asset_id);
    }
  }, [assets.data, selected]);
  useEffect(() => {
    void detail.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected]);

  const asset = assets.data?.find((a) => a.asset_id === selected);
  const d = detail.data && detail.data.asset_id === selected ? detail.data : null;
  const lastAi = d?.ai_valuations[0] ?? null;
  const registry = useMemo(() => Object.fromEntries((reg.data?.appraisers ?? []).map((r) => [r.address, r.status === "active" ? "đang hoạt động" : r.status === "suspended" ? "bị đình chỉ" : r.status === "expired" ? "hết hạn giấy phép" : "chưa đăng ký"])), [reg.data]);
  const refresh = () => Promise.all([detail.reload(), assets.reload(), reg.reload()]);

  const st = onchainState(d?.onchain ?? null);
  const canSign = role === "admin" || role === "issuer" || role === "compliance" || role === "appraiser";
  const isIssuerOfAsset = role === "issuer" && asset && user && d && asset.issuer_id === user.id;

  const sync = () =>
    run("sync", async () => {
      try {
        const r = await valuationApi.syncToken(selected!);
        notify(`Đã cập nhật định giá token thành ${usdcWhole(r.valuation)}`);
        await refresh();
      } catch (err) {
        fail(err);
      }
    });
  const addAppraiser = (e: FormEvent) => {
    e.preventDefault();
    void run("add", async () => {
      try {
        await valuationApi.addAppraiser(addr.address.trim(), addr.license_id.trim());
        notify("Đã cấp quyền thẩm định viên");
        setAddr({ address: "", license_id: "" });
        await reg.reload();
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <>
      <PageHeader
        title="Định giá tài sản"
        subtitle="AI đưa ra ước tính kèm khoảng sai số; thẩm định viên có giấy phép ký giá chính thức (EIP-712); bất kỳ ai cũng nộp được lên ValuationOracle."
      />
      <div className="grid gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card title="Tài sản" flush className="self-start">
          {!assets.data ? (
            <Empty>Đang tải…</Empty>
          ) : assets.data.length === 0 ? (
            <Empty>Chưa có tài sản đã token hóa.</Empty>
          ) : (
            <ul className="max-h-[70vh] overflow-auto">
              {assets.data.map((a) => {
                const s = onchainState(a.onchain);
                const active = a.asset_id === selected;
                return (
                  <li key={a.asset_id}>
                    <button
                      type="button"
                      onClick={() => setSelected(a.asset_id)}
                      aria-current={active ? "true" : undefined}
                      className={`block w-full border-b border-[var(--line)] px-4 py-2.5 text-left transition-colors ${active ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--bg)]"}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[13px] font-medium">{a.title}</span>
                        <span className="mono shrink-0 text-[var(--muted)]">{a.symbol}</span>
                      </div>
                      <div className={`mt-0.5 text-xs ${s.tone === "ok" ? "text-[var(--ok)]" : s.tone === "bad" ? "text-[var(--danger)]" : s.tone === "warn" ? "text-[var(--warn)]" : "text-[var(--muted)]"}`}>
                        {a.onchain ? `${usdcWhole(a.onchain.value_usdc)} · ${s.text}` : a.ai ? `AI ${usdcWhole(a.ai.estimate_usdc)} · chưa thẩm định` : "Chưa định giá"}
                        {a.pending > 0 ? ` · ${a.pending} chờ nộp` : ""}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <div className="grid min-w-0 content-start gap-5">
          {assets.data && assets.data.length === 0 ? (
            <Card>
              <Empty>Chưa có tài sản đã token hóa để định giá.</Empty>
            </Card>
          ) : !asset || !card.data ? (
            <Card>
              <Empty>Đang tải…</Empty>
            </Card>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <Link href={`/dashboard/assets/${asset.asset_id}`} className="text-lg font-semibold hover:text-[var(--accent)]">
                    {asset.title}
                  </Link>
                  <div className="text-xs text-[var(--muted)]">
                    {asset.location} · <span className="mono">{shortAddr(asset.token_address)}</span>
                    {asset.token_valuation ? ` · định giá trên token ${usdcWhole(asset.token_valuation)}` : ""}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={st.tone} dot>
                    {st.text}
                  </Badge>
                  {isIssuerOfAsset && d?.onchain?.fresh && !d.onchain.flagged && d.onchain.value_usdc !== asset.token_valuation && (
                    <button className="btn btn-ghost btn-sm" type="button" disabled={!!busy} onClick={() => void sync()} title="Ghi giá thẩm định vào AssetToken.valuation thay cho con số tự khai">
                      {busy === "sync" ? "Đang ghi…" : "Dùng giá này cho token"}
                    </button>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
                <Stat label="Giá thẩm định on-chain" value={d?.onchain ? usdcWhole(d.onchain.value_usdc) : "—"} hint={d?.onchain ? `${d.onchain.appraisers} thẩm định viên · lần ${d.onchain.count}` : "chưa có bản nào"} />
                <Stat label="AI ước tính lúc ký" value={d?.onchain ? usdcWhole(d.onchain.ai_estimate_usdc) : lastAi ? usdcWhole(lastAi.estimate_usdc) : "—"} hint={lastAi ? `khoảng 80% ${usdcWhole(lastAi.low_usdc)} – ${usdcWhole(lastAi.high_usdc)}` : "chưa chạy mô hình"} />
                <Stat
                  label="Lệch so với AI"
                  value={d?.onchain?.deviation_from_ai_pct != null ? `${d.onchain.deviation_from_ai_pct > 0 ? "+" : ""}${d.onchain.deviation_from_ai_pct.toLocaleString("vi-VN")}%` : "—"}
                  hint={d?.onchain?.flagged ? "ngoài khoảng AI, chưa đủ người xác nhận" : d?.onchain ? "đủ chữ ký, không bị gắn cờ" : undefined}
                />
                <Stat
                  label="Hiệu lực đến"
                  value={d?.onchain ? dateTime(d.onchain.valid_until) : "—"}
                  hint={d?.onchain && d.now != null ? (d.onchain.fresh ? `còn ${duration(d.onchain.valid_until - d.now)}` : "đã hết hạn, cần thẩm định lại") : undefined}
                />
              </div>

              <AiPanel card={card.data} asset={asset} last={lastAi} appraised={d?.onchain?.value_usdc ?? null} readOnly={!canSign} onDone={() => void refresh()} />

              {canSign && (
                <SignPanel
                  asset={asset}
                  ai={lastAi}
                  canLabSign={canSign}
                  lab={reg.data?.lab ?? []}
                  registry={registry}
                  onDone={() => void refresh()}
                />
              )}

              {d && <PendingPanel asset={asset} rows={d.appraisals} now={d.now ?? Math.floor(Date.now() / 1000)} minAppraisers={d.oracle?.min_appraisers ?? 1} readOnly={role === "auditor" || role === "property_manager"} onDone={() => void refresh()} />}

              <Card title="Lịch sử trên ValuationOracle" flush>
                {!d ? (
                  <Empty>Đang tải…</Empty>
                ) : d.history.length === 0 ? (
                  <Empty>Chưa có giá nào được ghi on-chain cho tài sản này.</Empty>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Lần</th>
                        <th className="text-right">Giá ghi nhận</th>
                        <th className="text-right">AI</th>
                        <th>Người ký</th>
                        <th>Kết quả</th>
                        <th>Người nộp · giao dịch</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.history.map((h) => (
                        <tr key={h.index}>
                          <td className="tabular-nums">
                            #{h.index + 1}
                            <div className="text-xs text-[var(--muted)]">{dateTime(h.timestamp)}</div>
                          </td>
                          <td className="text-right tabular-nums">{usdcWhole(h.value_usdc)}</td>
                          <td className="text-right text-[var(--muted)] tabular-nums">{usdcWhole(h.ai_estimate_usdc)}</td>
                          <td className="text-xs">
                            {h.signed_by.map((s) => (
                              <div key={s.appraiser + s.nonce}>
                                {s.label ?? shortAddr(s.appraiser)} <span className="text-[var(--muted)] tabular-nums">{usdcWhole(s.value_usdc)}</span>
                                {s.ai_verified === false && (
                                  <span className="ml-1 text-[var(--danger)]" title="Số AI trong chữ ký không khớp lần chạy mô hình nào hệ thống đã lưu cho tài sản này">
                                    · số AI không khớp lần chạy nào
                                  </span>
                                )}
                              </div>
                            ))}
                          </td>
                          <td>{h.flagged ? <Badge tone="bad">Gắn cờ</Badge> : <Badge tone="ok">Hợp lệ</Badge>}</td>
                          <td className="mono text-[var(--muted)]">
                            {shortAddr(h.relayer)}
                            <div title={h.tx_hash}>{shortAddr(h.tx_hash)}</div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
            </>
          )}

          <div className="grid gap-5">
            <Card title="Thẩm định viên được cấp phép" flush>
              {!reg.data ? (
                <Empty>Đang tải…</Empty>
              ) : (
                <>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Ví</th>
                        <th>Giấy phép</th>
                        <th>Trạng thái</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reg.data.appraisers.map((r) => (
                        <tr key={r.address}>
                          <td>
                            <div className="font-medium">{r.label ?? "Ví ngoài"}</div>
                            <div className="mono text-[var(--muted)]">{shortAddr(r.address)}</div>
                          </td>
                          <td className="text-xs">
                            {r.license_id || "—"}
                            {r.licensed_until > 0 && <div className="text-[var(--muted)]">đến {dateTime(r.licensed_until)}</div>}
                          </td>
                          <td>
                            <Badge tone={r.status === "active" ? "ok" : r.status === "suspended" ? "bad" : r.status === "expired" ? "warn" : "plain"}>{registry[r.address]}</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {role === "admin" && (
                    <form className="grid max-w-3xl grid-cols-[2fr_1fr_auto] items-end gap-2 border-t border-[var(--line)] px-5 py-4" onSubmit={addAppraiser}>
                      <Field label="Cấp quyền cho ví">
                        <input className="input mono" required pattern="^0x[0-9a-fA-F]{40}$" placeholder="0x…" value={addr.address} onChange={(e) => setAddr({ ...addr, address: e.target.value })} />
                      </Field>
                      <Field label="Số giấy phép">
                        <input className="input" required value={addr.license_id} onChange={(e) => setAddr({ ...addr, license_id: e.target.value })} />
                      </Field>
                      <button className="btn" type="submit" disabled={!!busy}>
                        {busy === "add" ? "…" : "Cấp"}
                      </button>
                    </form>
                  )}
                  <p className="border-t border-[var(--line)] px-5 py-3 text-xs text-[var(--muted)]">
                    Sau khi bàn giao quyền quản trị, cấp quyền đi qua multisig 2/3 và AdminTimelock; đình chỉ chạy ngay khi đủ 2 chữ ký (
                    <Link className="underline underline-offset-2" href="/dashboard/governance">
                      Multisig &amp; biểu quyết
                    </Link>
                    ).
                  </p>
                </>
              )}
            </Card>
            <Card title="Thẻ mô hình">{card.data ? <ModelFacts card={card.data} /> : <Empty>Đang tải…</Empty>}</Card>
          </div>
        </div>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "appraiser", "auditor"]}>
      <ValuationPage />
    </AppShell>
  );
}
