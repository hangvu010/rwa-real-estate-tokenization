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
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#142030]/70 p-3 backdrop-blur-[2px] sm:p-5"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-[#142030]/15 bg-white shadow-2xl">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#EEF1F4]/10 bg-[#0D6A5B] px-5 py-3.5 text-[#EEF1F4]">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#2C5584]/35 bg-[#2C5584]/20">
              <FileText className="h-4 w-4 text-[#8FD3C1]" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="truncate text-sm font-semibold text-[#EEF1F4]">{doc?.filename || filename}</h3>
                <span className="inline-flex shrink-0 items-center rounded-full bg-[#2C5584]/20 px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap text-[#8FD3C1] ring-1 ring-[#2C5584]/35 ring-inset">
                  {doc ? doc.format.toUpperCase() : "…"}
                </span>
                {doc && (
                  <span className="shrink-0 text-[11px] text-[#EEF1F4]/65 tabular-nums">
                    {(doc.size_bytes / 1024).toFixed(1)} KB
                  </span>
                )}
              </div>
              <div className="mt-0.5 truncate text-xs text-[#EEF1F4]/65">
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
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#2C5584] px-3.5 py-1.5 text-xs font-semibold text-[#EEF1F4] shadow-xs transition-colors hover:bg-[#2C5584] cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span>Tải tài liệu</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Đóng"
              className="rounded-lg p-1.5 text-[#EEF1F4]/65 transition-colors hover:bg-[#EEF1F4]/10 hover:text-white cursor-pointer"
            >
              <X className="h-4 w-4" strokeWidth={1.75} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto bg-[#E4E8ED]/75 p-4 sm:p-6">
          {!doc && !error && (
            <div className="mx-auto max-w-[820px] space-y-4 rounded-2xl border border-[#142030]/12 bg-white p-10 shadow-xs">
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
            <div className="mx-auto max-w-[720px] space-y-3 rounded-2xl border border-[#AD2417]/25 bg-white p-8 text-center shadow-xs">
              <AlertCircle className="mx-auto h-7 w-7 text-[#AD2417]" strokeWidth={1.75} />
              <p className="text-sm font-semibold text-[#AD2417]">Không thể hiển thị tài liệu</p>
              <p className="text-xs text-[#142030]/60">{error}</p>
            </div>
          )}
          {doc &&
            (doc.html ? (
              // HTML is built server-side from the docx XML with every text run escaped.
              <div className="a4-page" data-no-i18n="true" dangerouslySetInnerHTML={{ __html: doc.html }} />
            ) : (
              <div className="mx-auto max-w-[720px] rounded-2xl border border-[#142030]/12 bg-white p-8 text-center text-sm text-[#142030]/60 shadow-xs">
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
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#142030]/10 bg-[#F7F9FA] px-5 py-2.5 text-xs text-[#142030]/65">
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
              <span className="truncate font-mono text-xs text-[#142030]/75" data-no-i18n="true">
                CID: <strong className="text-[#142030]">{doc.cid}</strong>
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
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#2C5584] hover:text-[#142030]"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-[#0D6A5B]" /> : <Copy className="h-3.5 w-3.5" strokeWidth={1.75} />}
                <span>{copied ? "Đã sao chép" : "Sao chép CID"}</span>
              </button>
            </div>
            <div className="max-w-md truncate font-mono text-[11px] text-[#142030]/55" title={doc.sha256_computed} data-no-i18n="true">
              sha256: {doc.sha256_computed}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
