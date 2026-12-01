"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Check, Copy, Download, FileText, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { api, type DocumentPreview } from "@/lib/api";
import { friendlyError } from "@/lib/format";
import { Skeleton } from "@/components/ui/Skeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { SignatureList } from "@/components/ui/DocSignatures";

/**
 * A4 viewer for a .docx stored on our Kubo node.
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
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#141413]/70 p-3 backdrop-blur-[2px] sm:p-5"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-[#1B2A24]/15 bg-white shadow-2xl">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#F4F1EA]/10 bg-[#1B2A24] px-5 py-3.5 text-[#F4F1EA]">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#B8844A]/35 bg-[#B8844A]/20">
              <FileText className="h-4 w-4 text-[#D7BC8D]" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="truncate text-sm font-semibold text-[#F4F1EA]">{doc?.filename || filename}</h3>
                <span className="inline-flex shrink-0 items-center rounded-full bg-[#B8844A]/20 px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap text-[#D7BC8D] ring-1 ring-[#B8844A]/35 ring-inset">
                  {doc ? doc.format.toUpperCase() : "…"}
                </span>
                {doc && (
                  <span className="shrink-0 text-[11px] text-[#F4F1EA]/65 tabular-nums">
                    {(doc.size_bytes / 1024).toFixed(1)} KB
                  </span>
                )}
              </div>
              <div className="mt-0.5 truncate text-xs text-[#F4F1EA]/65">
                {doc
                  ? `${doc.title} (${doc.symbol}) · hồ sơ pháp lý đã lưu trữ`
                  : "Đang tải và kiểm tra tính nguyên vẹn của hồ sơ…"}
              </div>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={download}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#B8844A] px-3.5 py-1.5 text-xs font-semibold text-[#F4F1EA] shadow-xs transition-colors hover:bg-[#A3713B] cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span>Tải tài liệu</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Đóng"
              className="rounded-lg p-1.5 text-[#F4F1EA]/65 transition-colors hover:bg-[#F4F1EA]/10 hover:text-white cursor-pointer"
            >
              <X className="h-4 w-4" strokeWidth={1.75} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto bg-[#EAE5DA]/75 p-4 sm:p-6">
          {!doc && !error && (
            <div className="mx-auto max-w-[820px] space-y-4 rounded-2xl border border-[#1B2A24]/12 bg-white p-10 shadow-xs">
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
            <div className="mx-auto max-w-[720px] space-y-3 rounded-2xl border border-[#A63A3A]/25 bg-white p-8 text-center shadow-xs">
              <AlertCircle className="mx-auto h-7 w-7 text-[#A63A3A]" strokeWidth={1.75} />
              <p className="text-sm font-semibold text-[#A63A3A]">Không thể hiển thị tài liệu</p>
              <p className="text-xs text-[#141413]/60">{error}</p>
            </div>
          )}
          {doc &&
            (doc.html ? (
              // HTML is built server-side from the docx XML with every text run escaped.
              <div className="a4-page" data-no-i18n="true" dangerouslySetInnerHTML={{ __html: doc.html }} />
            ) : (
              <div className="mx-auto max-w-[720px] rounded-2xl border border-[#1B2A24]/12 bg-white p-8 text-center text-sm text-[#141413]/60 shadow-xs">
                Định dạng {doc.format} không xem trước được; bấm “Tải tài liệu” để mở bằng ứng dụng khác.
              </div>
            ))}
          {doc?.signatures && (
            <div className="mx-auto mt-4 max-w-[820px]">
              <SignatureList sigs={doc.signatures} />
            </div>
          )}
        </div>

        {doc && (
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#1B2A24]/10 bg-[#FAF8F4] px-5 py-2.5 text-xs text-[#141413]/65">
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              {doc.integrity === "verified" ? (
                <StatusBadge variant="success" dot>
                  <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>Hồ sơ nguyên vẹn</span>
                </StatusBadge>
              ) : (
                <StatusBadge variant="danger" dot>
                  <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>Hồ sơ chưa khớp</span>
                </StatusBadge>
              )}
              <span className="truncate text-xs text-[#141413]/75">
                Mã lưu trữ: <strong className="mono text-[#1B2A24]">{doc.cid}</strong>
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
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#B8844A] hover:text-[#1B2A24]"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-[#1E6B52]" /> : <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />}
                <span>{copied ? "Đã sao chép" : "Sao chép mã lưu trữ"}</span>
              </button>
            </div>
            <div className="max-w-md truncate text-[11px] text-[#141413]/55" title={doc.sha256_computed}>
              Mã xác thực: <span className="mono">{doc.sha256_computed.slice(0, 16)}…</span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
