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
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-xs transition-colors hover:bg-slate-50 disabled:opacity-50"
    >
      <Download className="h-3.5 w-3.5 text-slate-500" strokeWidth={1.75} />
      <span>{busy ? "Đang xuất…" : label}</span>
    </button>
  );
}
