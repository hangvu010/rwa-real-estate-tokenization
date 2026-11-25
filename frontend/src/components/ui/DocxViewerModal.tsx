"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Check, Copy, Download, FileText, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { api, type DocumentPreview } from "@/lib/api";
import { friendlyError } from "@/lib/format";
import { Skeleton } from "@/components/ui/Skeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";

/**
 * A4 viewer for a .docx stored on our Kubo node (ported from the teammate IPFS Word viewer).
 * The backend fetches the CID, recomputes SHA-256 against the recorded hash and renders
 * escaped HTML, so nothing here talks to IPFS directly.
 */
export function DocxViewerModal({
  assetId,
  cid,
  filename,
  onClose,
}: {
  assetId: number;
  cid: string;
  filename: string;
  onClose: () => void;
}) {
  const [doc, setDoc] = useState<DocumentPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .previewDocument(assetId, cid)
      .then((d) => alive && setDoc(d))
      .catch((err) => alive && setError(friendlyError(err)));
    return () => {
      alive = false;
    };
  }, [assetId, cid]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const download = () => void api.downloadDocument(assetId, cid, filename).catch((err) => setError(friendlyError(err)));

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-900/60 p-3 backdrop-blur-[2px] sm:p-5"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-2xl">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900 px-5 py-3.5 text-white">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-blue-500/30 bg-blue-600/20">
              <FileText className="h-4 w-4 text-blue-400" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="truncate text-sm font-semibold text-white">{doc?.filename || filename}</h3>
                <span className="inline-flex shrink-0 items-center rounded-full bg-blue-500/15 px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap text-blue-300 ring-1 ring-blue-400/25 ring-inset">
                  {doc ? doc.format.toUpperCase() : "…"}
                </span>
                {doc && (
                  <span className="shrink-0 text-[11px] text-slate-400 tabular-nums">
                    {(doc.size_bytes / 1024).toFixed(1)} KB
                  </span>
                )}
              </div>
              <div className="mt-0.5 truncate text-xs text-slate-400">
                {doc
                  ? `${doc.title} (${doc.symbol}) · đọc từ IPFS (Kubo) qua backend`
                  : "Đang tải và kiểm tra toàn vẹn tài liệu…"}
              </div>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={download}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-xs transition-colors hover:bg-emerald-700"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span>Tải tài liệu</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Đóng"
              className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" strokeWidth={1.75} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto bg-slate-100 p-4 sm:p-6">
          {!doc && !error && (
            <div className="mx-auto max-w-[820px] space-y-4 rounded-xl border border-slate-200/80 bg-white p-10 shadow-xs">
              <Skeleton className="h-6 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
              <div className="space-y-2.5 pt-4">
                <Skeleton className="h-3.5 w-full" />
                <Skeleton className="h-3.5 w-11/12" />
                <Skeleton className="h-3.5 w-4/5" />
                <Skeleton className="mt-4 h-24 w-full" />
              </div>
            </div>
          )}
          {error && (
            <div className="mx-auto max-w-[720px] space-y-3 rounded-xl border border-rose-200 bg-white p-8 text-center shadow-xs">
              <AlertCircle className="mx-auto h-7 w-7 text-rose-500" strokeWidth={1.75} />
              <p className="text-sm font-semibold text-rose-700">Không thể hiển thị tài liệu</p>
              <p className="text-xs text-slate-500">{error}</p>
            </div>
          )}
          {doc &&
            (doc.html ? (
              // HTML is built server-side from the docx XML with every text run escaped.
              <div className="a4-page" data-no-i18n="true" dangerouslySetInnerHTML={{ __html: doc.html }} />
            ) : (
              <div className="mx-auto max-w-[720px] rounded-xl border border-slate-200/80 bg-white p-8 text-center text-sm text-slate-500 shadow-xs">
                Định dạng {doc.format} không xem trước được; bấm “Tải tài liệu” để mở bằng ứng dụng khác.
              </div>
            ))}
        </div>

        {doc && (
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-slate-50 px-5 py-2.5 text-xs text-slate-500">
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              {doc.integrity === "verified" ? (
                <StatusBadge variant="success" dot>
                  <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>SHA-256 khớp</span>
                </StatusBadge>
              ) : (
                <StatusBadge variant="danger" dot>
                  <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>SHA-256 không khớp</span>
                </StatusBadge>
              )}
              <span className="truncate font-mono text-xs text-slate-700" data-no-i18n="true">
                CID: <strong className="text-blue-600">{doc.cid}</strong>
              </span>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(doc.cid);
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1500);
                  } catch {
                    // clipboard blocked: ignore
                  }
                }}
                className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />}
                <span>{copied ? "Đã sao chép" : "Sao chép CID"}</span>
              </button>
            </div>
            <div className="max-w-md truncate font-mono text-[11px] text-slate-500" title={doc.sha256_computed} data-no-i18n="true">
              sha256: {doc.sha256_computed}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
