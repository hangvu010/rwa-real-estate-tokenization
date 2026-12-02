"use client";

import { useState } from "react";
import { CheckCircle2, Loader2, Sparkles } from "lucide-react";
import { api, type DemoSeedResult } from "@/lib/api";
import { friendlyError } from "@/lib/format";

type Props = {
  onSeeded?: (result: DemoSeedResult) => void | Promise<void>;
  compact?: boolean;
};

export function DemoSeedButton({ onSeeded, compact = false }: Props) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<DemoSeedResult | null>(null);
  const [error, setError] = useState("");

  async function runSeed() {
    setBusy(true);
    setError("");
    try {
      const res = await api.demoSeed();
      setResult(res);
      if (onSeeded) await onSeeded(res);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className={`rounded-2xl border border-[#B8844A]/30 bg-gradient-to-r from-[#FBF7F0] to-white ${
        compact ? "p-3.5" : "p-4"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 text-[13px] font-semibold text-[#1B2A24]">
            <Sparkles className="h-4 w-4 shrink-0 text-[#B8844A]" strokeWidth={1.8} />
            <span>Khởi tạo nhanh dữ liệu trải nghiệm</span>
          </div>
          <p className="mt-0.5 text-[12px] leading-relaxed text-[#141413]/65">
            Tự động tạo sẵn 3 dự án bất động sản, 2 đợt mở bán, lệnh chuyển nhượng, kỳ cổ tức và cảnh báo rủi ro mẫu.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-sm shrink-0"
          disabled={busy}
          onClick={() => void runSeed()}
        >
          {busy ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Đang khởi tạo…
            </>
          ) : (
            <>
              <Sparkles className="h-3.5 w-3.5" strokeWidth={1.8} />
              Tạo dữ liệu mẫu
            </>
          )}
        </button>
      </div>

      {result && (
        <div className="mt-2.5 flex items-center gap-2 rounded-xl border border-[#256D49]/20 bg-[#EEF7F2] px-3 py-2 text-[12px] text-[#256D49]">
          <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={2} />
          <span>
            {result.already_seeded ? "Dữ liệu mẫu đã sẵn sàng: " : "Đã tạo xong dữ liệu mẫu: "}
            {result.counts.properties} dự án · {result.counts.open_sales} đợt mở bán · {result.counts.active_listings} lệnh sàn · {result.counts.dividends} kỳ cổ tức · {result.counts.aml_alerts} cảnh báo rủi ro
          </span>
        </div>
      )}

      {error && (
        <p className="mt-2.5 rounded-xl border border-[#A63A3A]/20 bg-[#FBF0F0] px-3 py-2 text-[12px] text-[#A63A3A]">
          {error}
        </p>
      )}
    </div>
  );
}
