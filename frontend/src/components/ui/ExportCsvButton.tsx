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
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl border border-[#142030]/15 bg-white px-3.5 py-2 text-xs font-semibold text-[#142030] shadow-xs transition-colors hover:border-[#2C5584]/50 hover:bg-[#EEF1F4] disabled:opacity-50 cursor-pointer"
    >
      <Download className="h-3.5 w-3.5 text-[#2C5584]" strokeWidth={1.75} />
      <span>{busy ? "Đang xuất…" : label}</span>
    </button>
  );
}
