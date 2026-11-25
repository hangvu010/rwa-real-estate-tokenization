"use client";

import { useState } from "react";
import { Download } from "lucide-react";
import { downloadAuthed } from "@/lib/api";
import { friendlyError } from "@/lib/format";

/** CSV download from our /export/* endpoints (Bearer auth, UTF-8 BOM so Excel shows Vietnamese). */
export function ExportCsvButton({
  path,
  filename,
  label = "Xuất CSV",
  onError,
}: {
  path: string;
  filename: string;
  label?: string;
  onError?: (msg: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await downloadAuthed(path, filename);
        } catch (err) {
          onError?.(friendlyError(err));
        } finally {
          setBusy(false);
        }
      }}
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl border border-[#1B2A24]/15 bg-white px-3.5 py-2 text-xs font-semibold text-[#141413] shadow-xs transition-colors hover:border-[#B8844A]/50 hover:bg-[#F4F1EA] disabled:opacity-50 cursor-pointer"
    >
      <Download className="h-3.5 w-3.5 text-[#B8844A]" strokeWidth={1.75} />
      <span>{busy ? "Đang xuất…" : label}</span>
    </button>
  );
}
