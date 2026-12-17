import { sendWalletTx, signTypedData, type WalletTx } from "@/lib/wallet";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export type LabUser = {
  id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
  email?: string | null;
  self_registered?: boolean;
  full_name?: string | null;
  cccd_masked?: string | null;
};


export type OcrWarning = {
  code: string;
  field: string;
  message: string;
  front?: string | null;
  mrz?: string | null;
  extracted?: unknown;
  expected?: unknown;
};

export type OcrExtraction = {
  id: number;
  kind: "cccd" | "legal" | string;
  fields: Record<string, unknown>;
  warnings: OcrWarning[];
  confidence: number;
  fields_hash: string | null;
  engine: string;
  status: string;
  qr_ok?: boolean;
  mrz_ok?: boolean;
  sources?: Record<string, string>;
  image_sha256: string;
  back_image_sha256?: string | null;
  image_kept?: boolean;
  message?: string;
  created_at?: string | null;
  asset?: {
    id: number;
    title: string;
    location: string;
    area_m2: number | null;
    legal_status: string;
    metadata_sha256: string;
  };
};

export type KycQuestionnaireAnswers = {
  experience: string;
  risk_tolerance: string;
  source_of_funds: string;
  annual_income: string;
  professional: boolean;
  understands_rwa_risks: boolean;
};

export type KycOnboarding = {
  status: string;
  draft_id: number | null;
  application_id: number | null;
  rejection_count?: number;
  locked_until?: string | null;
  can_submit: boolean;
  steps: {
    profile: { done: boolean; full_name: string; id_masked: string };
    documents: { done: boolean; ocr_extraction_id: number | null };
    selfie: { done: boolean; sha256: string | null };
    questionnaire: { done: boolean; answers: KycQuestionnaireAnswers | Record<string, unknown> | null };
    wallet: { done: boolean; address: string; multi_wallet_soon: boolean; linked_count?: number };
  };
  claims: {
    kyc: boolean;
    kyc_status: string | null;
    tier: number;
    residency: number | null;
    expires_at: string | null;
    verified: boolean;
    identity: string | null;
    foreign: boolean | null;
  };
};

export type LinkedWallet = {
  id: number;
  user_id: number;
  address: string;
  identity: string | null;
  status: "pending" | "approving" | "approved" | "unlinking" | "rejected" | "unlinked";
  label: string;
  signature_preview: string;
  message: string;
  tx_hash: string | null;
  unlink_tx_hash: string | null;
  reviewer_id: number | null;
  review_note: string;
  created_at: string | null;
  reviewed_at: string | null;
  unlinked_at: string | null;
  user?: { id: number; username: string; display_name: string; address: string };
};

export type LinkedWalletChallenge = {
  address: string;
  identity: string | null;
  nonce: string;
  chain_id: number;
  expires_at: string;
  message: string;
};

export type MyLinkedWalletsResponse = {
  primary_address: string | null;
  identity: string | null;
  wallets: LinkedWallet[];
};

export type PendingKycRow = {
  id: number;
  full_name: string;
  /** Masked (••••1234); the full CCCD is AES-256-GCM encrypted, see revealIdentity. */
  id_number: string;
  id_encrypted?: boolean;
  note: string;
  user: { id: number; username: string; address: string } | null;
  /** Wallet already whitelisted: re-approval prefills this stored nationality. */
  verified: boolean;
  foreign: boolean | null;
  ocr?: {
    id: number;
    confidence: number;
    warnings: OcrWarning[];
    fields: Record<string, unknown>;
    fields_hash: string | null;
    status: string;
    engine: string;
    qr_ok?: boolean;
    mrz_ok?: boolean;
  } | null;
  has_selfie?: boolean;
  selfie_sha256?: string | null;
  questionnaire?: KycQuestionnaireAnswers | Record<string, unknown> | null;
};

export const API_URL = API_BASE;

/** RFC 6266: prefer filename*=UTF-8''<percent-encoded>, then the ASCII filename=. */
export function filenameFromContentDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i.exec(header);
  if (star?.[1]) {
    const raw = star[1].trim().replace(/^"(.*)"$/, "$1");
    try {
      const name = decodeURIComponent(raw);
      if (name) return name;
    } catch {
      /* header was not percent-encoded; try the ASCII filename */
    }
  }
  const plain = /filename\s*=\s*"([^"]*)"|filename\s*=\s*([^;]+)/i.exec(header);
  const ascii = (plain?.[1] || plain?.[2] || "").trim();
  return ascii || fallback;
}

function activeLang(): "vi" | "en" {
  if (typeof window === "undefined") return "vi";
  try {
    return window.localStorage.getItem("rwa_platform_lang") === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

function tr(vi: string, en: string): string {
  return activeLang() === "en" ? en : vi;
}

function authHeaders(): HeadersInit {
  if (typeof window === "undefined") return {};
  const token = localStorage.getItem("lab_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function errorText(res: Response): Promise<string> {
  const text = await res.text();
  try {
    const body = JSON.parse(text) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail) return body.detail;
    // FastAPI 422: a list of field errors. Surface concise field names without raw JSON.
    if (Array.isArray(body.detail)) {
      const items = body.detail
        .slice(0, 3)
        .map((e) => {
          if (!e || typeof e !== "object") return null;
          const row = e as { loc?: unknown[]; msg?: string };
          const loc = Array.isArray(row.loc) ? row.loc.filter((x) => x !== "body") : [];
          const field = loc.length ? String(loc[loc.length - 1]) : "";
          const msg = row.msg ? String(row.msg) : tr("không hợp lệ", "invalid");
          return field ? `${field}: ${msg}` : msg;
        })
        .filter(Boolean);
      return items.length
        ? tr(`Dữ liệu gửi lên không hợp lệ (${items.join("; ")})`, `Invalid input (${items.join("; ")})`)
        : tr("Dữ liệu gửi lên không hợp lệ", "Invalid input");
    }
  } catch {
    /* response was not JSON */
  }
  return text || res.statusText;
}

/** Error with the HTTP status, so callers can react to e.g. 428 (OTP needed). */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** 409 body when an investor must sign in their own wallet (backend app/services/wallet.py). */
type WalletActionRequired = {
  code: "wallet_action_required";
  kind: "tx" | "typed_data";
  tx?: WalletTx;
  action_id?: string | null;
  signer?: string;
  typed_data?: { domain?: { chainId?: number | string } };
  deadline?: number;
};

function walletAction(body: unknown): WalletActionRequired | null {
  const d = (body as { detail?: unknown } | null)?.detail as WalletActionRequired | undefined;
  return d && typeof d === "object" && d.code === "wallet_action_required" ? d : null;
}

async function send(path: string, init: RequestInit | undefined, extra: Record<string, string>): Promise<Response> {
  const headers = new Headers(init?.headers);
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  if (!isForm && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (!headers.has("Accept-Language")) headers.set("Accept-Language", activeLang());
  const auth = authHeaders();
  if ("Authorization" in auth && auth.Authorization && !headers.has("Authorization")) {
    headers.set("Authorization", String(auth.Authorization));
  }
  for (const [k, v] of Object.entries(extra)) headers.set(k, v);
  return fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
}

/**
 * API call. When the backend answers 409 wallet_action_required, the investor's browser wallet
 * signs: a transaction with an action_id is confirmed at /wallet/actions/{id}/confirm (that reply
 * replaces the original one); other transactions and signatures are retried on the same
 * endpoint with X-Wallet-Tx / X-Wallet-Signature. At most 4 wallet steps per call.
 */
/** Guard names from app/services/workflow.py, in words a user understands. */
const MISSING_LABELS: Record<string, { vi: string; en: string }> = {
  title: { vi: "tên tài sản", en: "asset name" },
  address: { vi: "địa chỉ", en: "address" },
  area_m2: { vi: "diện tích sử dụng", en: "usable area" },
  "info.core": { vi: "tên, loại hoặc địa chỉ", en: "name, type, or address" },
  "info.location": { vi: "tỉnh/thành, xã/phường hoặc hiện trạng", en: "province/city, ward, or condition" },
  "info.building": { vi: "năm xây hoặc số tầng", en: "year built or floors" },
  certificate_no: { vi: "số giấy chứng nhận", en: "certificate number" },
  certificate_sha256: { vi: "bản scan giấy chứng nhận", en: "certificate scan" },
  "certificate.scan": { vi: "số GCN hoặc bản scan xác thực", en: "certificate number or verified scan" },
  "certificate.details": { vi: "số phát hành hoặc tên chủ sở hữu", en: "issue number or owner name" },
  "certificate.parcel": { vi: "thửa, tờ bản đồ, mục đích/thời hạn/hình thức sở hữu", en: "parcel, map sheet, land use/term/ownership" },
  "owner_legal.id_card": { vi: "CCCD/ĐKKD chủ sở hữu", en: "owner ID / business registration" },
  "owner_legal.co_owner_consent": { vi: "đồng ý đồng sở hữu", en: "co-owner consent" },
  "owner_legal.no_dispute": { vi: "xác nhận không tranh chấp", en: "no-dispute confirmation" },
  "owner_legal.no_seizure": { vi: "xác nhận không kê biên", en: "no-seizure confirmation" },
  "owner_legal.mortgage_cleared": { vi: "xác nhận giải chấp thế chấp", en: "mortgage release confirmation" },
  "owner_legal.planning_ok": { vi: "xác nhận không vướng quy hoạch", en: "zoning clearance confirmation" },
  "owner_legal.building_permit": { vi: "giấy phép xây dựng", en: "building permit" },
  "photos.min_6": { vi: "tối thiểu 6 ảnh hiện trạng", en: "at least 6 property photos" },
  inspection: { vi: "tối thiểu 1 báo cáo kiểm định", en: "at least 1 inspection report" },
  "appraisals.min_2": { vi: "tối thiểu 2 báo cáo định giá độc lập đã ký xác nhận số", en: "at least 2 digitally signed independent appraisals" },
  max_supply_tokens: { vi: "tổng số token", en: "total token supply" },
  spv: { vi: "thông tin pháp nhân sở hữu tài sản (SPV)", en: "asset entity (SPV) details" },
  "spv.identity": { vi: "tên hoặc mã số doanh nghiệp SPV", en: "SPV legal name or registration code" },
  "spv.details": { vi: "người đại diện hoặc vốn điều lệ SPV", en: "SPV representative or charter capital" },
  "spv.docs": { vi: "hợp đồng chuyển nhượng hoặc GCN đứng tên SPV", en: "transfer contract or certificate under SPV" },
  "spv.registered": { vi: "SPV đã đăng ký", en: "registered SPV" },
  terms_draft: { vi: "điều khoản chào bán (giá, mục tiêu tối thiểu/tối đa)", en: "offering terms (price, min/max target)" },
  legal_checklist: { vi: "danh mục pháp lý", en: "legal checklist" },
  valuation: { vi: "định giá còn hạn", en: "valid valuation" },
  notice_period: { vi: "thời gian thông báo trước khi mở bán", en: "pre-opening notice period" },
  "dossier.approved": { vi: "hồ sơ đã duyệt niêm yết", en: "approved listing dossier" },
  "dossier.tokenized": { vi: "token của tài sản", en: "asset token" },
  "offering.unique": { vi: "chỉ một đợt chào bán", en: "a single offering" },
  "offering.scheduled": { vi: "đợt chào bán đã lên lịch", en: "scheduled offering" },
};
export const missingLabel = (k: string) => {
  const entry = MISSING_LABELS[k];
  return entry ? entry[activeLang()] : k;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const txHashes: string[] = [];
  const extra: Record<string, string> = {};
  for (let step = 0; step < 5; step++) {
    const res = await send(path, init, extra);
    if (res.ok) return res.json() as Promise<T>;
    if (res.status !== 409) throw new ApiError(await errorText(res), res.status);
    const text = await res.text();
    let parsed: unknown = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      /* not JSON */
    }
    const action = walletAction(parsed);
    if (!action) {
      const detail = (parsed as { detail?: unknown } | null)?.detail;
      if (detail && typeof detail === "object" && "message" in detail) {
        const d = detail as { message: string; missing?: string[] };
        const missing = d.missing?.length
          ? ` (${tr("thiếu", "missing")}: ${d.missing.map(missingLabel).join(", ")})`
          : "";
        throw new ApiError(d.message + missing, res.status);
      }
      throw new ApiError(typeof detail === "string" && detail ? detail : text || res.statusText, res.status);
    }
    if (action.kind === "typed_data" && action.signer && action.typed_data) {
      extra["X-Wallet-Signature"] = await signTypedData(action.signer, action.typed_data);
      extra["X-Wallet-Deadline"] = String(action.deadline ?? "");
      continue;
    }
    if (action.kind === "tx" && action.tx) {
      const hash = await sendWalletTx(action.tx, walletRpcUrl());
      if (action.action_id) {
        return request<T>(`/wallet/actions/${action.action_id}/confirm`, {
          method: "POST",
          body: JSON.stringify({ tx_hash: hash }),
        });
      }
      txHashes.push(hash);
      extra["X-Wallet-Tx"] = txHashes.join(",");
      continue;
    }
    throw new ApiError(tr("Yêu cầu xác nhận từ ví không hợp lệ", "Invalid wallet confirmation request"), 409);
  }
  throw new ApiError(tr("Quá nhiều bước xác nhận ví cho một thao tác", "Too many wallet confirmation steps for one action"), 409);
}

/** RPC the wallet should add for the demo chain: whatever the backend /config reported last. */
let lastRpcUrl: string | undefined;
function walletRpcUrl(): string | undefined {
  return lastRpcUrl;
}

export async function publicRequest<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: { "Accept-Language": activeLang() },
      credentials: "omit",
    });
  } catch (err) {
    if (err instanceof TypeError) {
      throw new ApiError(
        tr("Không thể kết nối máy chủ. Vui lòng thử lại sau.", "Unable to reach the server. Please try again."),
        0
      );
    }
    throw err;
  }
  if (!res.ok) throw new ApiError(await errorText(res), res.status);
  return res.json() as Promise<T>;
}

/** Download a file from an authenticated GET endpoint (CSV export, documents). */
export async function downloadAuthed(path: string, fallbackName: string): Promise<string> {
  const headers = new Headers();
  headers.set("Accept-Language", activeLang());
  const auth = authHeaders();
  if ("Authorization" in auth && auth.Authorization) headers.set("Authorization", String(auth.Authorization));
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { headers, credentials: "include" });
  } catch (err) {
    if (err instanceof TypeError) {
      throw new Error(tr("Không thể kết nối máy chủ. Vui lòng thử lại sau.", "Unable to reach the server. Please try again."));
    }
    throw err;
  }
  if (!res.ok) throw new ApiError(await errorText(res), res.status);
  const filename = filenameFromContentDisposition(res.headers.get("Content-Disposition"), fallbackName);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
  return filename;
}

export type NetworkNode = {
  name: string;
  rpc_url: string;
  address: string | null;
  up: boolean;
  block_number: number | null;
  peer_count: number | null;
  is_validator: boolean;
};

export type NetworkValidator = {
  address: string;
  name: string | null;
  up: boolean | null;
  proposed: number;
  last_proposed_block: number | null;
};

export type NetworkBlock = {
  number: number;
  timestamp: number;
  tx_count: number;
  gas_used: number;
  proposer: string | null;
  proposer_name: string | null;
};

export type NetworkStatus = {
  chain: string;
  rpc_url: string;
  connected: boolean;
  chain_id: number | null;
  block_number: number | null;
  last_block_time: number | null;
  last_block_age_s: number | null;
  peer_count: number | null;
  block_period_s: number | null;
  consensus: string | null;
  validators: NetworkValidator[];
  bft: { n: number; f: number; quorum: number; alive?: number; spare?: number };
  nodes: NetworkNode[];
  recent_blocks: NetworkBlock[];
  status: "ok" | "degraded" | "halted" | "offline";
  checked_at: number;
  error?: string;
};

export const api = {
  // ------------------------------------------------------------ P0 workflow (dossiers, offerings, audit)
  dossiers: (state?: string) => request<Dossier[]>(`/workflow/dossiers${state ? `?state=${encodeURIComponent(state)}` : ""}`),
  dossier: (id: number) => request<Dossier>(`/workflow/dossiers/${id}`),
  createDossier: (body: DossierInput) =>
    request<Dossier>("/workflow/dossiers", { method: "POST", body: JSON.stringify(body) }),
  patchDossier: (id: number, body: Partial<DossierInput>) =>
    request<Dossier>(`/workflow/dossiers/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  putSpv: (id: number, body: SpvInput) =>
    request<Dossier>(`/workflow/dossiers/${id}/spv`, { method: "PUT", body: JSON.stringify(body) }),
  putLegalReview: (id: number, body: LegalReviewInput) =>
    request<Dossier>(`/workflow/dossiers/${id}/legal-review`, { method: "PUT", body: JSON.stringify(body) }),
  putAppraisals: (id: number, body: { appraisals: AppraisalInput[] }) =>
    request<Dossier>(`/workflow/dossiers/${id}/appraisals`, { method: "PUT", body: JSON.stringify(body) }),
  dossierCompleteness: (id: number) => request<DossierCompleteness>(`/workflow/dossiers/${id}/completeness`),
  dossierDocuments: (id: number) => request<DossierDocument[]>(`/workflow/dossiers/${id}/documents`),
  registerDossierDocument: (id: number, body: DossierDocumentInput) =>
    request<DossierDocument>(`/workflow/dossiers/${id}/documents`, { method: "POST", body: JSON.stringify(body) }),
  uploadDossierDocument: (id: number, kind: string, file: File) => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    return request<DossierDocument>(`/workflow/dossiers/${id}/documents/upload`, { method: "POST", body: form });
  },
  deleteDossierDocument: (id: number, docId: number) =>
    request<{ deleted: number }>(`/workflow/dossiers/${id}/documents/${docId}`, { method: "DELETE" }),
  moveDossier: (id: number, body: TransitionInput) =>
    request<Dossier>(`/workflow/dossiers/${id}/transitions`, { method: "POST", body: JSON.stringify(body) }),
  tokenizeDossier: (id: number, symbol: string) =>
    request<{ dossier_id: number; real_estate_id: number; token_address: string; tx_hash: string; metadata_uri: string }>(
      `/workflow/dossiers/${id}/tokenize`,
      { method: "POST", body: JSON.stringify({ symbol }) }
    ),
  createOffering: (dossierId: number, body: OfferingTermsInput) =>
    request<WfOffering>(`/workflow/dossiers/${dossierId}/offerings`, { method: "POST", body: JSON.stringify(body) }),
  wfOffering: (id: number) => request<WfOffering & { timeline: TransitionRow[] }>(`/workflow/offerings/${id}`),
  moveOffering: (id: number, body: TransitionInput) =>
    request<WfOffering & { tx_hash: string | null }>(`/workflow/offerings/${id}/transitions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  auditAnchorStatus: () => request<AuditAnchorStatus>("/workflow/audit/anchor"),
  anchorAudit: () =>
    request<{ head: string; entries: number; last_transition_id: number; tx_hash: string }>("/workflow/audit/anchor", {
      method: "POST",
    }),
  offerings: (state?: string) => request<OfferingView[]>(`/offerings${state ? `?state=${encodeURIComponent(state)}` : ""}`),
  offering: (id: number) => request<OfferingView>(`/offerings/${id}`),
  subscribeOffering: (id: number, amount: string, otp?: OtpAnswer, wallet?: string) =>
    request<{ tx_hash: string; requested_tokens: number; offering: OfferingView }>(`/offerings/${id}/subscribe`, {
      method: "POST",
      body: JSON.stringify({ amount, ...(wallet ? { wallet } : {}), ...(otp ?? {}) }),
    }),
  cancelSubscription: (id: number, wallet?: string) =>
    request<{ tx_hash: string; offering: OfferingView }>(`/offerings/${id}/cancel-subscription`, {
      method: "POST",
      body: JSON.stringify(wallet ? { wallet } : {}),
    }),
  claimRefund: (id: number, wallet?: string) =>
    request<{ tx_hash: string; offering: OfferingView }>(`/offerings/${id}/claim-refund`, {
      method: "POST",
      body: JSON.stringify(wallet ? { wallet } : {}),
    }),
  finalizeOffering: (id: number) =>
    request<{ tx_hash: string; offering: OfferingView }>(`/offerings/${id}/finalize`, { method: "POST" }),
  resolveHeld: (id: number, investor: string, refund: boolean) =>
    request<{ tx_hash: string }>(`/offerings/${id}/resolve-held`, { method: "POST", body: JSON.stringify({ investor, refund }) }),
  settleOffering: (id: number, maxCount = 100) =>
    request<{ tx_hash: string; offering: OfferingView }>(`/offerings/${id}/settle`, {
      method: "POST",
      body: JSON.stringify({ max_count: maxCount }),
    }),
  accounts: () => request<LabUser[]>("/auth/accounts"),
  config: () =>
    request<PublicConfig>("/config").then((c) => {
      lastRpcUrl = c.rpc_url || lastRpcUrl;
      return c;
    }),
  register: (body: RegisterBody) =>
    request<{ access_token: string; user: LabUser }>("/auth/register", { method: "POST", body: JSON.stringify(body) }),
  registerSlots: () => request<{ total: number; free: number }>("/auth/register/slots"),
  updateProfile: (body: { email: string | null }) =>
    request<LabUser>("/auth/me", { method: "PUT", body: JSON.stringify(body) }),
  notifications: (limit = 30) =>
    request<{ unread_count: number; items: NotificationItem[] }>(`/notifications?limit=${limit}`),
  readNotification: (id: number) => request<{ ok: boolean }>(`/notifications/${id}/read`, { method: "POST" }),
  readAllNotifications: () => request<{ ok: boolean; updated: number }>("/notifications/read-all", { method: "POST" }),
  syncStatus: () => request<SyncReport>("/system/sync-status"),
  reconcile: () =>
    request<{ reconciled_records: number; before: SyncReport; sync_report: SyncReport }>("/system/reconcile", {
      method: "POST",
    }),
  auditLog: (limit = 200) => request<AuditRow[]>(`/system/audit?limit=${limit}`),
  network: () => request<NetworkStatus>("/system/network"),
  updateDraft: (id: number, body: AssetInput) =>
    request<Asset>(`/assets/drafts/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteDraft: (id: number) =>
    request<{ ok: boolean; id: number; deleted_documents: number }>(`/assets/${id}`, { method: "DELETE" }),
  updateValuation: (id: number, valuation: string) =>
    request<{ old_valuation: string; valuation: string; tx_hash: string }>(`/assets/${id}/valuation`, {
      method: "POST",
      body: JSON.stringify({ valuation }),
    }),
  valuations: (id: number) => request<ValuationEvent[]>(`/assets/${id}/valuations`),
  generateDeed: (id: number) =>
    request<{ document: StoredDocument; tx_hash: string | null; metadata_sha256: string }>(
      `/assets/${id}/documents/deed`,
      { method: "POST" }
    ),
  previewDocument: (id: number, cid: string) =>
    request<DocumentPreview>(`/assets/${id}/documents/${encodeURIComponent(cid)}/preview`),
  /** EIP-712: Issuer attests / Compliance countersigns a document (lab key signs on the server). */
  signDocument: (id: number, cid: string, purpose: SignPurpose) =>
    request<SignResult>(`/assets/${id}/documents/${encodeURIComponent(cid)}/sign`, {
      method: "POST",
      body: JSON.stringify({ purpose }),
    }),
  documentSignatures: (id: number, cid: string) =>
    request<DocSignatures>(`/assets/${id}/documents/${encodeURIComponent(cid)}/signatures`),
  pendingReview: () => request<PendingReview[]>("/documents/pending-review"),
  ackTypedData: (assetId: number, amount: string) =>
    request<AckTypedData>(`/sales/${assetId}/ack-typed-data?amount=${encodeURIComponent(amount)}`),
  /** EIP-712 PurchaseAck: "I have read the signed deed, buying this amount at this price". */
  acknowledgePurchase: (assetId: number, amount: string) =>
    request<AckResult>(`/sales/${assetId}/ack`, { method: "POST", body: JSON.stringify({ amount }) }),
  dividendPreview: (assetId: number, totalAmount: string) =>
    request<DividendPlan>(`/dividends/preview?asset_id=${assetId}&total_amount=${encodeURIComponent(totalAmount)}`),
  distributeDividend: (body: { asset_id: number; total_amount: string; period_label: string; notes?: string }) =>
    request<Distribution>("/dividends/distribute", { method: "POST", body: JSON.stringify(body) }),
  distributions: (assetId?: number) =>
    request<Distribution[]>(`/dividends${assetId != null ? `?asset_id=${assetId}` : ""}`),
  distribution: (id: number) => request<Distribution>(`/dividends/${id}`),
  myDividends: () =>
    request<{ total_received: string; total_claimable?: string; items: MyPayout[] }>("/dividends/mine"),
  // Merkle (pull) dividends: DividendDistributor holds the funds, investors claim with a proof.
  merklePreview: (assetId: number, totalAmount: string) =>
    request<DividendPlan>(
      `/dividends/merkle/preview?asset_id=${assetId}&total_amount=${encodeURIComponent(totalAmount)}`
    ),
  createMerkleDividend: (body: {
    asset_id: number;
    total_amount: string;
    period_label: string;
    notes?: string;
    claim_days?: number;
    period_report_id?: number;
    tax_bps?: number;
  }) => request<Distribution>("/dividends/merkle", { method: "POST", body: JSON.stringify(body) }),
  claimDividend: (id: number) =>
    request<{ tx_hash: string; status: string; amount: string; distribution_id: number }>(`/dividends/${id}/claim`, {
      method: "POST",
    }),
  reclaimDividend: (id: number) => request<Distribution>(`/dividends/${id}/reclaim`, { method: "POST" }),
  dividendProof: (id: number) =>
    request<{
      distributor: string;
      distribution_id: number;
      account: string;
      amount: string;
      proof: string[];
      merkle_root: string;
      deadline: number;
      status: string;
    }>(`/dividends/${id}/proof`),
  paymentConfig: () =>
    request<{ otp_mode: string; otp_required: boolean; smtp: boolean; email_masked: string | null }>(
      "/payments/config"
    ),
  requestOtp: (body: { tx_type: "PRIMARY_BUY" | "MARKET_BUY" | "OFFERING_SUBSCRIBE"; target_id: number; amount: string }) =>
    request<OtpTicket>("/payments/otp", { method: "POST", body: JSON.stringify(body) }),
  receipts: () =>
    request<{ id: number; subject: string; tx_hash: string | null; delivery: string; status: string; recipient: string; created_at: string | null }[]>(
      "/payments/receipts"
    ),
  revealIdentity: (kycId: number) =>
    request<{ id: number; full_name: string; id_number: string; encrypted: boolean }>(`/kyc/${kycId}/identity`),
  login: (username: string, password = "lab") =>
    request<{ access_token: string; user: LabUser }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<LabUser>("/auth/me"),
  /** Revoke the session on the server and clear the cookie. */
  logout: () => request<{ ok: boolean; revoked: boolean }>("/auth/logout", { method: "POST" }),
  submitKyc: (body: { full_name: string; id_number: string; note?: string; ocr_extraction_id?: number }) =>
    request<{ id: number; status: string }>("/kyc/submit", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  kycOnboarding: () => request<KycOnboarding>("/kyc/me/onboarding"),
  saveKycProfile: (body: { full_name: string; id_number: string; note?: string }) =>
    request<KycOnboarding>("/kyc/me/onboarding/profile", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  saveKycDocuments: (body: { ocr_extraction_id: number }) =>
    request<KycOnboarding>("/kyc/me/onboarding/documents", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  uploadKycSelfie: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<KycOnboarding & { selfie_sha256: string; size_bytes: number }>("/kyc/me/onboarding/selfie", {
      method: "POST",
      body: fd,
    });
  },
  saveKycQuestionnaire: (answers: KycQuestionnaireAnswers) =>
    request<KycOnboarding>("/kyc/me/onboarding/questionnaire", {
      method: "PUT",
      body: JSON.stringify({ answers }),
    }),
  submitKycOnboarding: () =>
    request<{ id: number; status: string }>("/kyc/me/onboarding/submit", { method: "POST" }),
  linkedWalletChallenge: (address: string) =>
    request<LinkedWalletChallenge>(`/kyc/me/linked-wallets/challenge?address=${encodeURIComponent(address)}`),
  myLinkedWallets: () => request<MyLinkedWalletsResponse>("/kyc/me/linked-wallets"),
  requestLinkedWallet: (body: { address: string; signature: string; nonce?: string; label?: string }) =>
    request<LinkedWallet>("/kyc/me/linked-wallets", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  complianceLinkedWallets: (status?: string) =>
    request<LinkedWallet[]>(`/kyc/linked-wallets${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  approveLinkedWallet: (id: number) =>
    request<LinkedWallet>(`/kyc/linked-wallets/${id}/approve`, { method: "POST" }),
  rejectLinkedWallet: (id: number, reason?: string) =>
    request<LinkedWallet>(`/kyc/linked-wallets/${id}/reject`, {
      method: "POST",
      body: JSON.stringify(reason ? { reason } : {}),
    }),
  unlinkLinkedWallet: (id: number, reason?: string) =>
    request<LinkedWallet>(`/kyc/linked-wallets/${id}/unlink`, {
      method: "POST",
      body: JSON.stringify(reason ? { reason } : {}),
    }),
  kycSelfieUrl: (kycId: number) => `${API_BASE}/kyc/${kycId}/selfie`,
  fetchKycSelfieBlob: async (kycId: number) => {
    const res = await send(`/kyc/${kycId}/selfie`, { method: "GET" }, {});
    if (!res.ok) throw new ApiError(await errorText(res), res.status);
    return res.blob();
  },
  ocrStatus: () => request<{ available: boolean; engine: string }>("/kyc/ocr/status"),
  ocrKyc: (front: File, back?: File | null, keepImage = false) => {
    const fd = new FormData();
    fd.append("front", front);
    if (back) fd.append("back", back);
    fd.append("keep_image", keepImage ? "true" : "false");
    return request<OcrExtraction>("/kyc/ocr", { method: "POST", body: fd });
  },
  ocrAssetDocument: (assetId: number, body: FormData) =>
    request<OcrExtraction>(`/assets/${assetId}/documents/ocr`, { method: "POST", body }),
  listAssetOcr: (assetId: number) => request<OcrExtraction[]>(`/assets/${assetId}/documents/ocr`),
  myKyc: () =>
    request<{ id: number; full_name: string; status: string; tx_hash?: string }[]>("/kyc/mine"),
  pendingKyc: () =>
    request<PendingKycRow[]>("/kyc/pending"),
  labWallets: () =>
    request<
      {
        id: number;
        username: string;
        display_name: string;
        role_label: string;
        address: string;
        verified: boolean;
        foreign: boolean;
        kyc_status: string | null;
        pending_kyc_id: number | null;
      }[]
    >("/kyc/lab-wallets"),
  whitelistLabWallet: (userId: number, foreign?: boolean) =>
    request<{
      user_id: number;
      username: string;
      address: string;
      verified: boolean;
      tx_hash: string | null;
      already_whitelisted: boolean;
    }>(`/kyc/whitelist/${userId}${foreign == null ? "" : `?foreign=${foreign}`}`, { method: "POST" }),
  approveKyc: (id: number, foreign?: boolean, tier: 1 | 2 = 1, country?: number) => {
    const q = new URLSearchParams();
    if (foreign != null) q.set("foreign", String(foreign));
    q.set("tier", String(tier));
    if (country != null) q.set("country", String(country));
    const qs = q.toString();
    return request<{
      id: number;
      status: string;
      tx_hash: string | null;
      address: string;
      tier?: number;
      residency_country?: number;
    }>(`/kyc/${id}/approve${qs ? `?${qs}` : ""}`, { method: "POST" });
  },
  setNationality: (userId: number, foreign: boolean) =>
    request<{ user_id: number; foreign: boolean }>("/kyc/nationality", {
      method: "POST",
      body: JSON.stringify({ user_id: userId, foreign }),
    }),
  listRules: () => request<AssetRules[]>("/rules"),
  rules: (assetId: number) => request<AssetRules>(`/rules/${assetId}`),
  setRules: (assetId: number, body: { foreign_cap_bps: number; max_holders: number; lockup_seconds: number }) =>
    request<AssetRules>(`/rules/${assetId}`, { method: "PUT", body: JSON.stringify(body) }),
  setForeignOnly: (assetId: number, foreign_only: boolean) =>
    request<AssetRules & { tx_hash: string | null }>(`/rules/${assetId}/foreign-only`, {
      method: "PUT",
      body: JSON.stringify({ foreign_only }),
    }),
  setTrustedEscrow: (assetId: number, escrow: string, allowed: boolean) =>
    request<AssetRules & { escrow: string; allowed: boolean; tx_hash: string | null }>(`/rules/${assetId}/trusted-escrow`, {
      method: "PUT",
      body: JSON.stringify({ escrow, allowed }),
    }),
  listAssets: () =>
    request<
      {
        id: number;
        title: string;
        subtype: string;
        location: string;
        description: string;
        metadata_uri: string;
        token_address: string | null;
        symbol: string;
        create_tx_hash?: string;
        status?: "draft" | "tokenized";
        valuation?: string;
        issuer_id?: number;
        area_m2?: number | null;
        legal_status?: string;
        created_at?: string | null;
      }[]
    >("/assets"),
  balance: (assetId: number, address: string) =>
    request<{ token_address: string; address: string; balance: string; transferable: string }>(
      `/assets/${assetId}/balance/${address}`
    ),
  transfer: (assetId: number, body: { to: string; amount: string }) =>
    request<{
      token_address: string;
      from: string;
      to: string;
      amount: string;
      tx_hash: string;
    }>(`/assets/${assetId}/transfer`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  chainStatus: () =>
    request<{ connected: boolean; block?: number; deployments: Record<string, unknown> }>(
      "/assets/chain/status"
    ),
  usdcMe: () => request<{ address: string; balance: string; decimals: number }>("/usdc/me"),
  faucet: (amount: string) =>
    request<{ address: string; amount: string; balance: string; tx_hash: string }>("/usdc/faucet", {
      method: "POST",
      body: JSON.stringify({ amount }),
    }),
  assetDetail: (id: number) => request<AssetDetail>(`/assets/${id}`),
  assetOverview: (id: number) => request<AssetOverview>(`/assets/${id}/overview`),
  publicAssets: (status?: string) =>
    publicRequest<PublicAssetItem[]>(`/public/assets${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  publicAssetDetail: (id: number) => publicRequest<PublicAssetOverview>(`/public/assets/${id}`),
  publicAssetMediaUrl: (assetId: number, cid: string) =>
    `${API_BASE}/public/assets/${assetId}/media/${encodeURIComponent(cid)}`,
  uploadDocuments: (id: number, form: FormData) =>
    request<{
      metadata_cid: string;
      metadata_sha256: string;
      tx_hash: string;
      documents: { filename: string; cid: string; sha256: string }[];
    }>(`/assets/${id}/documents`, { method: "POST", body: form }),
  downloadDocument: async (id: number, cid: string, fallbackName = "document") => {
    const headers = new Headers();
    headers.set("Accept-Language", activeLang());
    const auth = authHeaders();
    if ("Authorization" in auth && auth.Authorization) {
      headers.set("Authorization", String(auth.Authorization));
    }
    let res: Response;
    try {
      res = await fetch(`${API_BASE}/assets/${id}/documents/${encodeURIComponent(cid)}`, {
        headers,
        credentials: "include",
      });
    } catch (err) {
      if (err instanceof TypeError) {
        throw new Error(
          tr("Không thể tải hồ sơ vì máy chủ không phản hồi.", "Could not download the document — server is not responding.")
        );
      }
      throw err;
    }
    if (!res.ok) throw new Error(await errorText(res));
    const filename = filenameFromContentDisposition(res.headers.get("Content-Disposition"), fallbackName);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
    return filename;
  },
  listSales: () => request<PrimarySale[]>("/sales"),
  openSale: (body: { asset_id: number; amount: string; price_per_token: string }) =>
    request<PrimarySale>("/sales", { method: "POST", body: JSON.stringify(body) }),
  buySale: (assetId: number, amount: string, otp?: OtpAnswer) =>
    request<{ tx_hash: string; cost: string; token_balance: string; usdc_balance: string }>(
      `/sales/${assetId}/buy`,
      { method: "POST", body: JSON.stringify({ amount, ...(otp ?? {}) }) }
    ),
  closeSale: (assetId: number) =>
    request<{ tx_hash: string }>(`/sales/${assetId}/close`, { method: "POST" }),
  listListings: () => request<Listing[]>("/market/listings"),
  createListing: (body: { asset_id: number; amount: string; price_per_token: string }) =>
    request<Listing & { tx_hash?: string }>("/market/listings", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  buyListing: (chainId: number, amount: string, otp?: OtpAnswer) =>
    request<{ tx_hash: string; cost: string; fee: string; seller_proceeds: string; remaining: string; active: boolean }>(
      `/market/listings/${chainId}/buy`,
      { method: "POST", body: JSON.stringify({ amount, ...(otp ?? {}) }) }
    ),
  cancelListing: (chainId: number) =>
    request<Listing>(`/market/listings/${chainId}/cancel`, { method: "POST" }),
  marketFee: () => request<MarketFee>("/market/fee"),
  setMarketFee: (fee_bps: number, recipient?: string) =>
    request<MarketFee & { tx_hash: string }>("/market/fee", {
      method: "PUT",
      body: JSON.stringify({ fee_bps, ...(recipient ? { recipient } : {}) }),
    }),
  kycStatus: () =>
    request<{
      address: string;
      verified: boolean;
      foreign: boolean | null;
      kyc_status: string | null;
      /** Approved before, then removed from the whitelist by compliance. */
      removed: boolean;
    }>("/kyc/status"),
  myFlags: () =>
    request<{ asset_id: number; title: string; symbol: string; paused: boolean; frozen: boolean }[]>(
      "/kyc/my-flags"
    ),
  rejectKyc: (id: number) =>
    request<{ id: number; status: string }>(`/kyc/${id}/reject`, { method: "POST" }),
  unwhitelistLabWallet: (userId: number) =>
    request<{ user_id: number; verified: boolean; tx_hash: string | null }>(`/kyc/unwhitelist/${userId}`, {
      method: "POST",
    }),
  freezes: (assetId: number) => request<FreezeRow[]>(`/kyc/freezes/${assetId}`),
  setFrozen: (body: {
    asset_id: number;
    user_id: number;
    frozen: boolean;
    reason_code: string;
    reason_text: string;
    basis_doc_sha256?: string;
    basis_doc_uri?: string;
    /** Freeze only: also revoke the investor's KYC (ONCHAINID claims + legacy whitelist). */
    revoke_kyc?: boolean;
  }) =>
    request<{
      frozen: boolean;
      tx_hash: string;
      reason_code: string;
      reason_text: string;
      basis_doc_sha256: string;
      kyc_revocation?: KycRevocationResult;
    }>("/kyc/freeze", { method: "POST", body: JSON.stringify(body) }),
  forcedTransfer: (body: ForcedTransferBody) =>
    request<ForcedTransferResult>("/compliance/forced-transfer", { method: "POST", body: JSON.stringify(body) }),
  forcedTransfers: (assetId: number) =>
    request<ForcedTransferLog[]>(`/compliance/forced-transfers?asset_id=${assetId}`),
  enforcementReasonCodes: () =>
    request<EnforcementReasonCode[]>("/auditor/reason-codes").catch(() => Promise.resolve(ENFORCEMENT_REASON_CODES)),
  auditorAuditLog: (opts?: {
    actor?: string;
    asset_id?: number;
    entity_type?: string;
    from?: string;
    to?: string;
  }) => {
    const q = new URLSearchParams();
    if (opts?.actor) q.set("actor", opts.actor);
    if (opts?.asset_id != null) q.set("asset_id", String(opts.asset_id));
    if (opts?.entity_type) q.set("entity_type", opts.entity_type);
    if (opts?.from) q.set("from", opts.from);
    if (opts?.to) q.set("to", opts.to);
    const s = q.toString();
    return request<AuditorAuditLogResponse>(`/auditor/audit-log${s ? `?${s}` : ""}`);
  },
  auditorReconcileHolders: (assetId: number) =>
    request<AuditorHoldersReconcile>(`/auditor/reconcile/holders/${assetId}`),
  auditorReconcileEscrow: () => request<AuditorEscrowReconcile>("/auditor/reconcile/escrow"),
  auditorReconcileOrders: () => request<AuditorOrdersReconcile>("/auditor/reconcile/orders"),
  adminOverview: () => request<AdminOverview>("/admin/overview"),
  adminRoles: () => request<RoleRow[]>("/admin/roles"),
  grantRole: (userId: number, role: ManagedRole) =>
    request<RoleChange>("/admin/roles/grant", { method: "POST", body: JSON.stringify({ user_id: userId, role }) }),
  revokeRole: (userId: number, role: ManagedRole) =>
    request<RoleChange>("/admin/roles/revoke", { method: "POST", body: JSON.stringify({ user_id: userId, role }) }),

  amlIndex: () =>
    request<{ head: number; scanned_logs: number; inserted: number; scored_new_flagged: number; inserted_alerts?: number; trades: number }>(
      "/compliance/aml/index",
      { method: "POST" },
    ),
  amlScore: () => request<{ scored_new_flagged: number; inserted: number; trades: number }>("/compliance/aml/score", { method: "POST" }),
  amlAlerts: (opts?: { status?: string; kind?: string }) => {
    const q = new URLSearchParams();
    if (opts?.status) q.set("status", opts.status);
    if (opts?.kind) q.set("kind", opts.kind);
    const s = q.toString();
    return request<{ open: number; items: AmlAlert[]; model?: AmlModelStatus }>(`/compliance/aml/alerts${s ? `?${s}` : ""}`);
  },
  amlAlert: (id: number) => request<AmlAlert>(`/compliance/aml/alerts/${id}`),
  amlDismiss: (id: number, note = "") =>
    request<AmlAlert>(`/compliance/aml/alerts/${id}/dismiss`, { method: "POST", body: JSON.stringify({ note }) }),
  amlEscalate: (id: number, note = "") =>
    request<AmlAlert>(`/compliance/aml/alerts/${id}/escalate`, { method: "POST", body: JSON.stringify({ note }) }),
  amlFreeze: (id: number, note = "", revokeKyc = false) =>
    request<AmlAlert & { freeze_tx_hash?: string; kyc_revocation?: KycRevocationResult }>(
      `/compliance/aml/alerts/${id}/freeze`,
      {
        method: "POST",
        body: JSON.stringify({ note, revoke_kyc: revokeKyc }),
      },
    ),
  setPaused: (assetId: number, paused: boolean) =>
    request<{ asset_id: number; paused: boolean; tx_hash: string | null }>(
      `/admin/assets/${assetId}/${paused ? "pause" : "unpause"}`,
      { method: "POST" }
    ),

  // ------------------------------------------------------------ P2-02/P2-03 Orderbook (EIP-712 + OrderSettlement)
  orderbook: (assetId: number, depth = 50) =>
    request<OrderbookSnapshot>(`/orderbook/assets/${assetId}/book?depth=${depth}`),
  orderTypedData: (
    assetId: number,
    body: { side: "buy" | "sell"; amount: string; price: string; expiry?: number; salt?: string; wallet?: string },
  ) =>
    request<OrderTypedDataResponse>(`/orderbook/assets/${assetId}/typed-data`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  submitOrder: (body: { order: OrderMessage; signature: string; asset_id?: number }) =>
    request<{ order: OrderItem; fills: OrderFillItem[] }>("/orderbook/orders", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  myOrders: (opts?: { asset_id?: number; status?: string }) => {
    const q = new URLSearchParams();
    if (opts?.asset_id != null) q.set("asset_id", String(opts.asset_id));
    if (opts?.status) q.set("status", opts.status);
    const s = q.toString();
    return request<{ items: OrderItem[] }>(`/orderbook/my-orders${s ? `?${s}` : ""}`);
  },
  cancelOrderTypedData: (orderId: number) =>
    request<CancelTypedDataResponse>(`/orderbook/orders/${orderId}/cancel-typed-data`),
  cancelOrder: (orderId: number, signature: string) =>
    request<OrderItem>(`/orderbook/orders/${orderId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ signature }),
    }),
  orderFills: (orderId: number) => request<OrderFillItem[]>(`/orderbook/orders/${orderId}/fills`),
  syncOrderbook: () => request<Record<string, number>>("/orderbook/sync", { method: "POST" }),

  // ------------------------------------------------------------ P2-05 Operations (leases / ledger / incidents)
  listLeases: (assetId: number) => request<LeaseItem[]>(`/operations/assets/${assetId}/leases`),
  createLease: (assetId: number, body: LeaseCreateInput) =>
    request<LeaseItem>(`/operations/assets/${assetId}/leases`, { method: "POST", body: JSON.stringify(body) }),
  updateLease: (leaseId: number, body: Partial<LeaseCreateInput>) =>
    request<LeaseItem>(`/operations/leases/${leaseId}`, { method: "PUT", body: JSON.stringify(body) }),
  listLedger: (assetId: number, period?: string) =>
    request<LedgerEntryItem[]>(
      `/operations/assets/${assetId}/ledger${period ? `?period=${encodeURIComponent(period)}` : ""}`,
    ),
  createLedgerEntry: (assetId: number, body: LedgerCreateInput) =>
    request<LedgerEntryItem>(`/operations/assets/${assetId}/ledger`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  voidLedgerEntry: (entryId: number, reason: string) =>
    request<LedgerEntryItem>(`/operations/ledger/${entryId}/void`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getReserves: (assetId: number) => request<ReservePolicyItem>(`/operations/assets/${assetId}/reserves`),
  putReserves: (assetId: number, body: { vacancy_bps: number; maintenance_bps: number }) =>
    request<ReservePolicyItem>(`/operations/assets/${assetId}/reserves`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  periodSummary: (assetId: number, period: string) =>
    request<PeriodSummary>(`/operations/assets/${assetId}/periods/${encodeURIComponent(period)}/summary`),
  listIncidents: (assetId: number) => request<IncidentItem[]>(`/operations/assets/${assetId}/incidents`),
  createIncident: (assetId: number, body: IncidentCreateInput) =>
    request<IncidentItem>(`/operations/assets/${assetId}/incidents`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateIncident: (incidentId: number, body: Partial<IncidentCreateInput>) =>
    request<IncidentItem>(`/operations/incidents/${incidentId}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  // ------------------------------------------------------------ P2-06 Period reports
  listPeriodReports: (assetId: number) =>
    request<PeriodReportItem[]>(`/operations/assets/${assetId}/period-reports`),
  createPeriodReport: (assetId: number, period: string) =>
    request<PeriodReportItem>(`/operations/assets/${assetId}/period-reports`, {
      method: "POST",
      body: JSON.stringify({ period }),
    }),
  periodReport: (id: number) => request<PeriodReportItem>(`/operations/period-reports/${id}`),
  periodReportTypedData: (id: number) =>
    request<{ report: PeriodReportItem; typed_data: Eip712TypedData; digest: string }>(
      `/operations/period-reports/${id}/typed-data`,
    ),
  signPeriodReport: (id: number, signature: string) =>
    request<PeriodReportItem>(`/operations/period-reports/${id}/sign`, {
      method: "POST",
      body: JSON.stringify({ signature }),
    }),

  // ------------------------------------------------------------ P3-02 Corporate actions (buyback / liquidation)
  listCorporateActions: (assetId: number) =>
    request<CorporateActionItem[]>(`/corporate-actions/assets/${assetId}`),
  corporateAction: (id: number) => request<CorporateActionItem>(`/corporate-actions/${id}`),
  myCorporateActions: () => request<CorporateActionItem[]>("/corporate-actions/mine"),
  createBuyback: (
    assetId: number,
    body: {
      price_per_token_raw: string;
      max_amount_raw: string;
      start: number | string;
      end: number | string;
      proposal_row_id?: number | null;
    },
  ) =>
    request<CorporateActionItem>(`/corporate-actions/assets/${assetId}/buybacks`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  fundCorporateAction: (id: number, amount_raw: string) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/fund`, {
      method: "POST",
      body: JSON.stringify({ amount_raw }),
    }),
  finalizeBuyback: (id: number) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/finalize`, { method: "POST" }),
  tenderBuyback: (id: number, amount_raw: string) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/tender`, {
      method: "POST",
      body: JSON.stringify({ amount_raw }),
    }),
  claimBuyback: (id: number) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/claim`, { method: "POST" }),
  chainTime: () => request<{ block_number: number; timestamp: number }>("/corporate-actions/chain-time"),
  createLiquidation: (
    assetId: number,
    body: {
      property_record: string;
      spv_wallet: string;
      deadline?: number | string;
      /** Preferred: backend computes deadline = latest block timestamp + duration_days. */
      duration_days?: number;
      proceeds_raw: string;
      sale_price_raw: string;
      proposal_row_id?: number | null;
    },
  ) =>
    request<CorporateActionItem>(`/corporate-actions/assets/${assetId}/liquidations`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  redeemLiquidation: (id: number, amount_raw: string) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/redeem`, {
      method: "POST",
      body: JSON.stringify({ amount_raw }),
    }),
  sweepLiquidation: (id: number) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/sweep`, { method: "POST" }),
  attachSaleContract: (id: number, body: { file_sha256: string; file_uri?: string }) =>
    request<CorporateActionItem>(`/corporate-actions/${id}/sale-contract`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  closeAssetAfterSettlement: (assetId: number, reason: string) =>
    request<{ asset_id: number; state: string; reason: string }>(`/corporate-actions/assets/${assetId}/close`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  syncCorporateActions: () => request<Record<string, number | string>>("/corporate-actions/sync", { method: "POST" }),

  // ------------------------------------------------------------ P3-03 Disclosures
  listDisclosures: (assetId: number) =>
    request<DisclosureItem[]>(`/disclosures/assets/${assetId}`),
  disclosureDue: (assetId: number) =>
    request<DisclosureDueResponse>(`/disclosures/assets/${assetId}/due`),
  createDisclosure: (
    assetId: number,
    body: {
      category: string;
      kind: string;
      title: string;
      body?: string;
      period?: string | null;
      file_sha256: string;
      file_uri?: string;
      halt_trading?: boolean;
    },
  ) =>
    request<DisclosureItem>(`/disclosures/assets/${assetId}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  publishDisclosure: (id: number) =>
    request<DisclosureItem>(`/disclosures/${id}/publish`, { method: "POST" }),
  disclosure: (id: number) => request<DisclosureItem>(`/disclosures/${id}`),
  verifyDisclosure: (id: number, fileSha256?: string) =>
    request<DisclosureVerifyResult>(
      `/disclosures/${id}/verify${fileSha256 ? `?file_sha256=${encodeURIComponent(fileSha256)}` : ""}`,
    ),

  // ------------------------------------------------------------ P3-04 Complaint tickets
  createTicket: (body: {
    category: string;
    subject: string;
    body: string;
    asset_id?: number | null;
    priority?: string;
    attachment_sha256?: string;
    attachment_uri?: string;
  }) =>
    request<TicketItem>("/tickets", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  myTickets: () => request<TicketItem[]>("/tickets/mine"),
  ticketQueue: (params?: { state?: string; overdue?: boolean }) => {
    const q = new URLSearchParams();
    if (params?.state) q.set("state", params.state);
    if (params?.overdue === true) q.set("overdue", "true");
    if (params?.overdue === false) q.set("overdue", "false");
    const qs = q.toString();
    return request<TicketItem[]>(`/tickets/queue${qs ? `?${qs}` : ""}`);
  },
  ticket: (id: number) => request<TicketDetail>(`/tickets/${id}`),
  postTicketMessage: (
    id: number,
    body: { body: string; internal?: boolean; attachment_sha256?: string; attachment_uri?: string },
  ) =>
    request<TicketDetail>(`/tickets/${id}/messages`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  transitionTicket: (id: number, body: { to: string; reason?: string }) =>
    request<TicketDetail>(`/tickets/${id}/transition`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  assignTicket: (id: number, assignee_id: number) =>
    request<TicketItem>(`/tickets/${id}/assign`, {
      method: "POST",
      body: JSON.stringify({ assignee_id }),
    }),
  reopenTicket: (id: number) =>
    request<TicketDetail>(`/tickets/${id}/reopen`, { method: "POST" }),
};

export type TicketMessage = {
  id: number;
  ticket_id: number;
  author_id: number;
  body: string;
  attachment_sha256: string;
  attachment_uri: string;
  internal: boolean;
  created_at: string | null;
};

export type TicketItem = {
  id: number;
  public_code: string;
  user_id: number;
  asset_id: number | null;
  category: string;
  subject: string;
  body: string;
  state: string;
  priority: string;
  sla_due_at: string | null;
  first_response_at: string | null;
  assignee_id: number | null;
  overdue: boolean;
  created_at: string | null;
  updated_at: string | null;
};

export type TicketDetail = TicketItem & { messages: TicketMessage[] };

export type DisclosureItem = {
  id: number;
  asset_id: number;
  category: "periodic" | "extraordinary" | string;
  kind: string;
  title: string;
  body: string;
  period: string | null;
  file_sha256: string;
  file_uri: string;
  halt_trading: boolean;
  status: "draft" | "published" | string;
  published_at: string | null;
  registry_tx: string | null;
  created_by: number;
  created_at: string | null;
};

export type DisclosureDueItem = {
  kind: string;
  period: string;
  category: string;
  label: string;
};

export type DisclosureDueResponse = {
  asset_id: number;
  as_of: string;
  due: DisclosureDueItem[];
};

export type DisclosureVerifyResult = {
  disclosure_id: number;
  file_sha256: string;
  registry_tx: string | null;
  matched: boolean;
  onchain_signer: string | null;
  onchain_doc_type: string | null;
  onchain_signed_at?: number | null;
  offline?: boolean;
  reason?: string;
  provided_sha256?: string;
  file_matches_provided?: boolean;
  error?: string;
};

export type CorporateActionPositionItem = {
  holder: string;
  tendered_raw: string;
  accepted_raw: string;
  paid_raw: string;
  claimed: boolean;
};

export type CorporateActionItem = {
  id: number;
  asset_id: number;
  asset_title?: string;
  kind: "buyback" | "liquidation" | string;
  onchain_id: number | null;
  proposal_row_id: number | null;
  price_per_token_raw: string;
  max_amount_raw: string;
  funded_raw: string;
  total_tendered_raw?: string;
  accepted_ratio_x18?: string;
  start: string | null;
  end: string | null;
  status: string;
  contract_hash: string;
  contract_uri?: string;
  sale_price_raw?: string;
  spv_address?: string | null;
  property_record?: string | null;
  created_by: number;
  created_at: string | null;
  positions?: CorporateActionPositionItem[];
  my_position?: {
    tendered_raw: string;
    accepted_raw: string;
    paid_raw: string;
    claimed: boolean;
  };
  tx_hash?: string;
};

export type ForcedTransferBody = {
  asset_id: number;
  from_user_id: number;
  to_user_id: number;
  amount: string;
  reason?: string;
  reason_code?: string;
  reason_text?: string;
  basis_doc_sha256?: string;
  basis_doc_uri?: string;
};

export type ForcedTransferResult = {
  asset_id: number;
  from: string;
  to: string;
  amount: string;
  reason: string;
  reason_code?: string;
  basis_doc_sha256?: string;
  tx_hash: string;
  from_balance: string;
  to_balance: string;
};

export type EnforcementReasonCode = {
  code: string;
  label_vi: string;
  label_en: string;
  basis_required: boolean;
};

/** Shared with compliance freeze/forced forms (auditor endpoint is admin/auditor-only). */
export const ENFORCEMENT_REASON_CODES: EnforcementReasonCode[] = [
  { code: "COURT_ORDER", label_vi: "Lệnh tòa án", label_en: "Court order", basis_required: true },
  { code: "AUTHORITY_DECISION", label_vi: "Quyết định cơ quan", label_en: "Authority decision", basis_required: true },
  { code: "AML_SUSPICION", label_vi: "Nghi ngờ AML", label_en: "AML suspicion", basis_required: true },
  { code: "KYC_EXPIRED", label_vi: "KYC hết hạn", label_en: "KYC expired", basis_required: false },
  { code: "LOST_WALLET_RECOVERY", label_vi: "Khôi phục ví mất khóa", label_en: "Lost wallet recovery", basis_required: true },
  { code: "ERROR_CORRECTION", label_vi: "Sửa sai", label_en: "Error correction", basis_required: false },
  { code: "OTHER", label_vi: "Khác", label_en: "Other", basis_required: true },
];

export type AuditorAuditLogItem = {
  source: string;
  id: number;
  created_at?: string;
  actor_id?: number | null;
  actor_role?: string;
  reason?: string;
  reason_code?: string;
  tx_hash?: string;
  entity_type?: string;
  kind?: string;
  action?: string;
  to_state?: string;
  attachment_sha256?: string;
  basis_doc_sha256?: string;
  entry_hash?: string;
};

export type AuditorAuditLogResponse = {
  items: AuditorAuditLogItem[];
  verify: { ok?: boolean; chain_ok?: boolean; first_bad_id?: number | null; entries?: number };
  anchor: Record<string, unknown>;
};

export type AuditorHoldersReconcile = {
  asset_id: number;
  symbol?: string;
  snapshot_block?: number;
  match: boolean;
  error?: string;
  rows: Array<{
    address: string;
    onchain_balance: string;
    db_user_id?: number | null;
    username?: string | null;
    in_db: boolean;
    match: boolean;
    severity: string;
  }>;
  mismatches: unknown[];
};

export type AuditorEscrowReconcile = {
  marketplace: Array<Record<string, unknown>>;
  offering_escrow: Array<Record<string, unknown>>;
  match: boolean;
  mismatches: unknown[];
};

export type AuditorOrdersReconcile = {
  rows: Array<{
    order_id: number;
    order_hash: string;
    asset_id?: number;
    db_filled_raw: string;
    onchain_filled?: string;
    match: boolean;
    severity: string;
    error?: string;
  }>;
  match: boolean;
  mismatches: unknown[];
  error?: string;
  total_orders?: number;
  truncated?: boolean;
};

export type ForcedTransferLog = {
  id: number;
  tx_hash: string;
  created_at: string;
  officer: string | null;
  asset_id?: number;
  symbol?: string;
  from?: string;
  to?: string;
  amount?: string;
  reason?: string;
};

/** Result of the opt-in KYC revocation after a freeze (freeze succeeded even when partial). */
export type KycRevocationResult = {
  requested: boolean;
  ok: boolean;
  partial: boolean;
  wallet: string;
  claim_tx_hashes: string[];
  whitelist_tx_hash: string | null;
  tx_hashes: string[];
  profile_status: string | null;
  already_revoked: boolean;
  message_vi: string;
  message_en: string;
  error: string | null;
};

export type FreezeRow = {
  user_id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
  frozen: boolean;
  balance: string;
};

export type AdminOverview = {
  chain: { connected: boolean; block?: number; chain_id?: number; error?: string };
  counts: {
    users: number;
    assets: number;
    open_sales: number;
    active_listings: number;
    pending_kyc: number;
    pending_listing_review?: number;
  };
  assets: {
    id: number;
    title: string;
    symbol: string;
    subtype: string;
    token_address: string | null;
    paused: boolean | null;
    total_supply: string | null;
    status?: string;
    valuation?: string;
  }[];
};

export type ManagedRole = "issuer" | "compliance" | "appraiser" | "property_manager" | "auditor";

export type RoleFlags = { admin: boolean; compliance: boolean; issuer: boolean };

export type RoleRow = {
  id: number;
  username: string;
  display_name: string;
  role_label: string;
  address: string;
  roles: RoleFlags;
};

export type RoleChange = { user_id: number; role: string; granted: boolean; role_label?: string; tx_hashes: string[]; roles: RoleFlags };

export type Asset = Awaited<ReturnType<typeof api.listAssets>>[number];
export type LabWallet = Awaited<ReturnType<typeof api.labWallets>>[number];
export type PendingKyc = Awaited<ReturnType<typeof api.pendingKyc>>[number];

export type RuleState = {
  foreign_cap_bps: number;
  max_holders: number;
  lockup_seconds: number;
  foreign_only?: boolean;
  trusted_escrow?: { address: string; allowed: boolean } | null;
  holder_count: number;
  total_supply: string;
  foreign_held: string;
  foreign_cap: string;
  foreign_share_bps: number;
  mine?: { locked: string; locked_until: number; transferable: string };
};

export type AssetRules = RuleState & { asset_id: number; title: string; symbol: string; token_address: string };

export type AssetDetail = {
  id: number;
  /** P0 dossier and latest offering this asset was issued through; null for older lab assets. */
  dossier?: { dossier_id: number; state: string; offering_id: number | null } | null;
  title: string;
  subtype: string;
  location: string;
  description: string;
  area_m2: number | null;
  legal_status: string;
  metadata_uri: string;
  metadata_cid: string;
  metadata_sha256: string;
  token_address: string | null;
  symbol: string;
  stored_documents: (StoredDocument & { signatures?: DocSignatures })[];
  /** EIP-712 gate: a primary sale needs the current deed signed by Issuer + Compliance. */
  doc_signing?: {
    gate: boolean;
    deed_id: number | null;
    deed_cid: string | null;
    deed_signed: boolean;
    registry: string | null;
  } | null;
  rules: RuleState | null;
  status?: "draft" | "tokenized";
  valuation?: string;
  issuer_id?: number;
  chain: {
    valuation: string;
    valuation_updated_at: number;
    valuation_per_token: string;
    total_supply: string;
  } | null;
  verification: null | {
    status: string;
    error: string | null;
    onchain_uri: string;
    onchain_sha256: string;
    computed_sha256: string | null;
    metadata_cid: string;
    documents: {
      name?: string;
      cid?: string;
      sha256?: string;
      content_type?: string;
      status: string;
      size_bytes?: number;
      error?: string;
    }[];
  };
};

export type PrimarySale = {
  id: number;
  asset_id: number;
  title: string;
  symbol: string;
  subtype: string;
  token_address: string | null;
  seller: string;
  seller_username: string | null;
  price_per_token: string;
  inventory: string;
  open: boolean;
  tx_hash?: string;
  /** The seller wallet is frozen on this token: buys are refused until compliance unfreezes it. */
  seller_frozen?: boolean;
};

export type Listing = {
  id: number;
  chain_id: number;
  asset_id: number;
  title: string;
  symbol: string;
  seller: string;
  seller_username: string | null;
  seller_display_name?: string | null;
  token_address: string;
  amount: string;
  remaining: string;
  price_per_token: string;
  active: boolean;
  /** Marketplace fee for this listing (bps of the payment, from the seller's proceeds), fixed at listing time. */
  fee_bps: number;
  /** Listed tokens sit in the Marketplace contract until filled or cancelled. */
  escrow?: boolean;
  tx_hash?: string;
};

export type MarketFee = {
  fee_bps: number;
  max_fee_bps: number;
  fee_recipient: string;
  marketplace: string;
  escrowed_by_marketplace: boolean;
};

export type AssetInput = {
  title: string;
  subtype: string;
  location: string;
  description?: string;
  symbol: string;
  area_m2?: number | null;
  legal_status?: string;
  /** Raw mUSDC (6 decimals) for the whole property. */
  valuation?: string | null;
};

export type RegisterBody = {
  username: string;
  password: string;
  display_name: string;
  email: string;
  full_name: string;
  cccd: string;
  note?: string;
  /** Own wallet: address + personal_sign of walletLinkMessage(username, address). */
  wallet_address?: string;
  wallet_signature?: string;
};

export type PublicConfig = {
  chain: string;
  chain_id: number | null;
  rpc_url: string;
  network_name: string;
  contracts: Record<string, string>;
  payment_otp: string;
  smtp: boolean;
  ipfs: boolean;
  lab_mode: boolean;
  /** Off-market P2P transfers; default false (P2-04). */
  p2p_transfer_enabled?: boolean;
};

export type NotificationItem = {
  id: number;
  category: string;
  title: string;
  message: string;
  tx_hash?: string | null;
  link?: string | null;
  is_read: boolean;
  created_at?: string | null;
};

export type SyncDrift = {
  type: string;
  entity: string;
  db_value: unknown;
  onchain_value: unknown;
  fixable: boolean;
  real_estate_id?: number;
  user_id?: number;
};

export type SyncReport = {
  status: "SYNCED" | "DRIFT_DETECTED" | "OFFLINE";
  chain: string;
  rpc_url: string;
  chain_id: number | null;
  expected_chain_id: number | null;
  rpc_connected: boolean;
  block_number: number | null;
  core_contracts: Record<string, { address: string | null; deployed: boolean }>;
  drifts: SyncDrift[];
  drift_count: number;
  fixed: number;
  checked_at: string;
  error?: string;
};

export type AuditRow = {
  id: number;
  user_id: number | null;
  username: string | null;
  role_label: string;
  action: string;
  contract: string;
  tx_hash: string;
  payload: string;
  created_at: string | null;
};

export type StoredDocument = {
  id: number;
  filename: string;
  cid: string;
  sha256: string;
  content_type: string;
  size_bytes: number;
  /** legal_deed = generated .docx deed (needs EIP-712 signatures before a sale); supporting = upload */
  doc_type?: "legal_deed" | "supporting";
};

export type SignPurpose = "issuer_attest" | "compliance_review";

export type PendingReview = {
  asset_id: number;
  title: string;
  symbol: string;
  document_id: number;
  filename: string;
  cid: string;
  doc_type: string;
  issuer_signed_at: string | null;
  issuer_tx_hash: string | null;
};

export type DocSignature = {
  id: number;
  purpose: SignPurpose | "purchase_ack";
  purpose_label: string;
  signer_address: string;
  signer_name: string | null;
  signer_role: string | null;
  document_hash: string;
  cid: string;
  digest: string;
  signature: string;
  nonce: number;
  deadline: number;
  signed_via: "lab" | "wallet";
  status: string;
  tx_hash: string | null;
  amount: string | null;
  created_at: string | null;
};

export type DocSignatures = {
  items: DocSignature[];
  issuer: { signer: string; signed_at: number } | null;
  compliance: { signer: string; signed_at: number } | null;
  complete: boolean;
  registry: string | null;
  error: string | null;
};

export type Eip712Parts = {
  type_string: string;
  type_hash: string;
  domain_separator: string;
  struct_hash: string;
  digest: string;
};

export type TypedData = {
  types: Record<string, { name: string; type: string }[]>;
  primaryType: string;
  domain: { name: string; version: string; chainId: number; verifyingContract: string };
  message: Record<string, string | number>;
};

export type SignResult = Eip712Parts & {
  signature: DocSignature;
  typed_data: TypedData;
  tx_hash: string;
  signatures: DocSignatures;
};

export type AckTypedData = Eip712Parts & {
  typed_data: TypedData;
  signer: string;
  deed: { filename: string; cid: string; sha256: string };
};

export type AckResult = Eip712Parts & {
  ack: DocSignature;
  typed_data: TypedData;
  tx_hash: string;
  summary: string;
};

export type DocumentPreview = {
  asset_id: number;
  title: string;
  symbol: string;
  filename: string;
  cid: string;
  content_type: string;
  size_bytes: number;
  sha256_recorded: string;
  sha256_computed: string;
  integrity: "verified" | "mismatch";
  format: string;
  html: string | null;
  paragraph_count: number;
  table_count: number;
  doc_type?: "legal_deed" | "supporting";
  signatures?: DocSignatures | null;
};

export type ValuationEvent = {
  old_valuation: string;
  valuation: string;
  issuer: string;
  block: number;
  timestamp: number;
  tx_hash: string;
};

export type DividendPlan = {
  asset_id: number;
  symbol: string;
  snapshot_block: number;
  total_supply: string;
  eligible_supply: string;
  total_amount: string;
  distributed_amount: string;
  dust: string;
  mode?: "merkle";
  merkle_root?: string | null;
  snapshot_check?: "events+eth_call" | "events";
  leaves?: number;
  payouts: {
    address: string;
    user_id: number | null;
    display_name: string | null;
    balance: string;
    share_bps: number;
    amount: string;
    claim_blocked?: string | null;
  }[];
  excluded: { address: string; user_id: number | null; display_name: string | null; balance: string; reason: string }[];
};

export type PeriodReportBrief = {
  id: number;
  period: string;
  status: string;
  report_sha256: string;
  report_uri: string;
  distributable_raw: string;
} | null; // report_uri is a relative API path, not file://

export type PeriodReportItem = {
  id: number;
  asset_id: number;
  period: string;
  income_raw: string;
  expense_raw: string;
  reserve_raw: string;
  distributable_raw: string;
  report_sha256: string;
  report_uri: string;
  status: string;
  issuer_signature: string | null;
  issuer_signed_at: string | null;
  auditor_signature: string | null;
  auditor_signed_at: string | null;
  registry_tx: string | null;
  zero_reason: string | null;
  vacant?: boolean;
  created_at: string | null;
};

export type Distribution = {
  id: number;
  asset_id: number;
  title: string | null;
  symbol: string | null;
  token_address: string;
  period_label: string;
  notes: string;
  total_amount: string;
  distributed_amount: string;
  snapshot_block: number;
  eligible_supply: string;
  recipients_count: number;
  excluded: DividendPlan["excluded"];
  status: string;
  created_at: string | null;
  mode?: "push" | "merkle";
  onchain_id?: number | null;
  distributor_address?: string | null;
  merkle_root?: string | null;
  deadline?: number | null;
  create_tx?: string | null;
  claimed_amount?: string;
  reclaimed_amount?: string | null;
  reclaim_tx?: string | null;
  period_report_id?: number | null;
  period_report?: PeriodReportBrief;
  tax_bps?: number;
  zero_reason?: string;
  payouts?: {
    id: number;
    investor_id: number | null;
    display_name: string | null;
    address: string;
    balance: string;
    share_bps: number;
    amount: string;
    gross_raw?: string | null;
    tax_raw?: string | null;
    net_raw?: string | null;
    tx_hash: string | null;
    status: string;
    error: string | null;
  }[];
};

export type MyPayout = {
  id: number;
  distribution_id: number;
  period_label: string | null;
  asset_id: number | null;
  title: string | null;
  symbol: string | null;
  snapshot_block: number | null;
  balance: string;
  share_bps: number;
  amount: string;
  gross_raw?: string;
  tax_raw?: string;
  net_raw?: string;
  tx_hash: string | null;
  status: string;
  created_at: string | null;
  mode?: "push" | "merkle";
  deadline?: number | null;
  dist_status?: string | null;
  claim_note?: string | null;
  claimable?: string;
  period_report?: PeriodReportBrief;
  tax_bps?: number;
  zero_reason?: string | null;
};

export type OtpTicket = {
  otp_id: string;
  expires_at: string;
  ttl_seconds: number;
  max_attempts: number;
  delivery: "smtp" | "lab";
  email_masked: string | null;
  lab_code?: string;
  summary: string;
  cost: string;
};

export type OtpAnswer = { otp_id: string; otp_code: string };

export type AmlRuleFlag = { code: string; label: string; severity: string; detail: string };
export type AmlContribution = { feature: string; value: number; mean?: number; std?: number; z: number };
export type AmlModelStatus = {
  model_loaded: boolean;
  model_path: string;
  sklearn_version: string;
  error: string | null;
  model_version?: string;
  trained_at?: string | null;
};

export type AmlAlert = {
  id: number;
  event_id?: number | null;
  tx_hash: string;
  log_index: number;
  kind: string;
  wallet: string;
  wallet_name?: string | null;
  wallet_user_id?: number | null;
  counterparty?: string | null;
  counterparty_name?: string | null;
  real_estate_id?: number | null;
  title?: string | null;
  symbol?: string | null;
  token_address?: string | null;
  amount?: string | null;
  cost?: string | null;
  price_per_token?: string | null;
  block_number?: number | null;
  block_timestamp?: number | null;
  risk_score: number;
  iforest_score?: number | null;
  rule_flags: AmlRuleFlag[];
  feature_vector: Record<string, number>;
  contributions: AmlContribution[];
  model_version: string;
  status: string;
  reviewer?: string | null;
  reviewed_at?: string | null;
  note?: string | null;
  report_hash?: string | null;
  anchor_tx_hash?: string | null;
  created_at?: string | null;
  freeze_tx_hash?: string;
};


// =========================================================================== governance
// Holder voting (AssetGovernor + per-asset TimelockController) and the admin 2-of-3 multisig.

export type GovConfig = {
  voting_delay_blocks: number;
  voting_period_blocks: number;
  proposal_threshold: string;
  quorum_percent: number;
  timelock_delay_seconds: number;
};

export type HandoverRow = {
  contract: string;
  address: string;
  admin_eoa?: boolean;
  admin_timelock?: boolean;
  error?: string;
};

export type GovOverview =
  | { available: false; chain: string }
  | {
      available: true;
      chain: string;
      current_block: number;
      now: number;
      config: GovConfig;
      factory: string;
      multisig: { address: string; threshold: number; owners: { address: string; label: string }[] };
      admin_timelock: { address: string; delay_seconds: number };
      handover: { admin_eoa: string; admin_timelock: string; done: boolean; contracts: HandoverRow[] } | null;
      lab_time_travel: boolean;
    };

export type PropertyStatus = "Active" | "ForSale" | "UnderRenovation" | "Sold";

export type GovAsset = {
  asset_id: number;
  title: string;
  symbol: string;
  token_address: string;
  enabled: boolean;
  supports_votes: boolean;
  governor?: string;
  timelock?: string;
  record?: string;
  treasury_musdc?: string;
  property_status?: PropertyStatus;
  property_status_label?: string;
  manager?: string;
  manager_name?: string;
  decision_count?: number;
  votable_supply?: string;
  total_supply?: string;
  timelock_delay_seconds?: number;
  guardian_can_cancel?: boolean;
  my_votes?: string;
};

export type GovActionInput =
  | { type: "treasury_payout"; recipient?: string; recipient_user_id?: number; amount: string }
  | { type: "set_status"; status: PropertyStatus; note?: string }
  | { type: "set_manager"; manager?: string; manager_user_id?: number; name: string; note?: string }
  | { type: "record_decision"; document_hash: string; note?: string };

export type GovAction = {
  type: GovActionInput["type"] | "require_fresh_appraisal";
  recipient?: string;
  recipient_name?: string | null;
  amount?: string;
  amount_display?: string;
  status?: PropertyStatus;
  status_label?: string;
  manager?: string;
  manager_name?: string | null;
  name?: string;
  note?: string;
  document_hash?: string;
};

export type ProposalState =
  | "Pending"
  | "Active"
  | "Canceled"
  | "Defeated"
  | "Succeeded"
  | "Queued"
  | "Expired"
  | "Executed";

export type GovVote = {
  voter: string;
  voter_name: string | null;
  support: number;
  support_label: string;
  weight: string;
  weight_display: string;
  reason: string | null;
  tx_hash: string;
};

export type Proposal = {
  /** ForSale action without the ValuationOracle guard before it (proposed straight on the Governor). */
  missing_valuation_guard?: boolean;
  /** Present when the proposal carries the oracle sale guard. */
  sale_appraisal?: SaleAppraisal | null;
  id: number;
  asset_id: number;
  symbol: string;
  asset_title: string;
  proposal_id: string;
  proposer: string;
  proposer_name: string | null;
  title: string;
  body: string;
  actions: GovAction[];
  create_tx: string | null;
  queue_tx: string | null;
  execute_tx: string | null;
  cancel_tx: string | null;
  governor: string;
  timelock: string;
  state: ProposalState;
  for_votes: string;
  against_votes: string;
  abstain_votes: string;
  quorum: string;
  votable_supply_at_snapshot: string;
  quorum_reached: boolean;
  snapshot_block: number;
  deadline_block: number;
  current_block: number;
  blocks_until_start: number;
  blocks_until_end: number;
  eta: number | null;
  now: number;
  my_has_voted?: boolean;
  my_votes?: string | null;
  votes?: GovVote[];
  tx_hash?: string;
  gas_used?: number;
};

export type MultisigAction =
  | "pause"
  | "unpause"
  | "grant_role"
  | "revoke_role"
  | "emergency_revoke"
  | "set_governance_config"
  | "cancel_proposal"
  | "add_appraiser"
  | "remove_appraiser"
  | "suspend_appraiser";

export type MultisigTx = {
  id: number;
  tx_id: number;
  to: string;
  description: string;
  action: MultisigAction | null;
  action_meta: Record<string, unknown>;
  proposer: string;
  submit_tx: string | null;
  execute_tx: string | null;
  timelock_execute_tx: string | null;
  data: string;
  confirmations: number;
  threshold: number;
  executed: boolean;
  signers: { address: string; label: string; confirmed: boolean }[];
  timelock: { operation_id: string; state: "Unset" | "Waiting" | "Ready" | "Done"; ready_at: number | null } | null;
  tx_hash?: string;
  gas_used?: number;
  mode?: "on-chain" | "eip712";
};

export type MultisigActionBody = {
  action: MultisigAction;
  asset_id?: number;
  user_id?: number;
  role?: "issuer" | "compliance";
  proposal_row_id?: number;
  voting_delay_blocks?: number;
  voting_period_blocks?: number;
  proposal_threshold?: string;
  quorum_percent?: number;
  timelock_delay_seconds?: number;
  appraiser?: string;
  license_id?: string;
  license_days?: number;
  note?: string;
};

const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body ?? {}) });

export type MotionTemplate =
  | "sell_asset"
  | "major_renovation"
  | "change_manager"
  | "change_rent"
  | "accept_buyback"
  | "new_issuance"
  | "confirm_sale";

export type MotionStage =
  | "draft"
  | "awaiting_second"
  | "discussion"
  | "voting"
  | "passed"
  | "rejected"
  | "queued"
  | "executed"
  | "expired";

/** Sale precondition from ValuationOracle.requireFreshAppraisal (sell_asset motions / ForSale proposals). */
export type SaleAppraisal = {
  required: boolean;
  ok: boolean | null;
  reason: "ok" | "missing" | "expired" | "flagged" | "unavailable";
  fresh?: boolean;
  flagged?: boolean;
  valid_until?: number | null;
  value_usdc?: string | null;
  now?: number;
};

export type GovernanceMotion = {
  sale_appraisal?: SaleAppraisal | null;
  property_status?: string | null;
  id: number;
  asset_id: number;
  symbol: string;
  asset_title: string;
  proposal_id: string;
  template: MotionTemplate;
  stage: MotionStage;
  title: string;
  body: string;
  payload: Record<string, unknown>;
  proposer: string;
  proposer_name: string | null;
  author_user_id: number | null;
  seconded_by: string | null;
  seconded_at: string | null;
  second_deadline: string | null;
  discussion_ends_at: string | null;
  second_seconds_left: number | null;
  discussion_seconds_left: number | null;
  similarity_key: string | null;
  actions: GovAction[];
  threshold: { rule: string; label_vi: string; label_en: string };
  issuer_votes_excluded: boolean;
  create_tx: string | null;
  governor: string;
  on_chain: boolean;
  state: string;
  for_votes: string;
  against_votes: string;
  abstain_votes: string;
  is_author?: boolean;
  can_second?: boolean;
  can_open_voting?: boolean;
  tx_hash?: string;
};

export type MotionComment = {
  id: number;
  proposal_row_id: number;
  author_id: number;
  author_name: string | null;
  author_role: string | null;
  body: string;
  created_at: string | null;
};

export const governanceApi = {
  overview: () => request<GovOverview>("/governance/overview"),
  assets: () => request<GovAsset[]>("/governance/assets"),
  enable: (assetId: number) => request<GovAsset & { tx_hash?: string; already?: boolean }>(`/governance/assets/${assetId}/enable`, post({})),
  fundTreasury: (assetId: number, amount: string) =>
    request<GovAsset & { tx_hash: string }>(`/governance/assets/${assetId}/treasury`, post({ amount })),
  proposals: (assetId?: number) => request<Proposal[]>(`/governance/proposals${assetId != null ? `?asset_id=${assetId}` : ""}`),
  proposal: (id: number) => request<Proposal>(`/governance/proposals/${id}`),
  propose: (body: { asset_id: number; title: string; body?: string; actions: GovActionInput[] }) =>
    request<Proposal>("/governance/proposals", post(body)),
  vote: (id: number, support: "for" | "against" | "abstain", reason = "") =>
    request<Proposal>(`/governance/proposals/${id}/vote`, post({ support, reason })),
  queue: (id: number) => request<Proposal>(`/governance/proposals/${id}/queue`, post({})),
  execute: (id: number) => request<Proposal>(`/governance/proposals/${id}/execute`, post({})),
  advance: (blocks: number, seconds = 0) =>
    request<{ current_block: number; now: number }>("/governance/lab/advance", post({ blocks, seconds })),
  multisigTxs: () => request<MultisigTx[]>("/governance/multisig/transactions"),
  submitMultisig: (body: MultisigActionBody) => request<MultisigTx>("/governance/multisig/transactions", post(body)),
  confirmMultisig: (id: number, signer: "admin" | "board1" | "board2") =>
    request<MultisigTx>(`/governance/multisig/transactions/${id}/confirm`, post({ signer })),
  executeMultisig: (id: number) => request<MultisigTx>(`/governance/multisig/transactions/${id}/execute`, post({})),
  executeTimelock: (id: number) => request<MultisigTx>(`/governance/multisig/transactions/${id}/timelock-execute`, post({})),
  handover: () =>
    request<{ transactions: { contract: string; action: string; tx_hash: string }[]; status: NonNullable<Extract<GovOverview, { available: true }>["handover"]> }>(
      "/governance/admin/handover",
      post({})
    ),
  // P2-07 business motions
  motions: (assetId?: number) =>
    request<GovernanceMotion[]>(`/governance/motions${assetId != null ? `?asset_id=${assetId}` : ""}`),
  motion: (id: number) => request<GovernanceMotion>(`/governance/motions/${id}`),
  createMotion: (body: {
    asset_id: number;
    template: MotionTemplate;
    title: string;
    body?: string;
    payload?: Record<string, unknown>;
  }) => request<GovernanceMotion>("/governance/motions", post(body)),
  submitMotion: (id: number) => request<GovernanceMotion>(`/governance/motions/${id}/submit`, post({})),
  secondMotion: (id: number) => request<GovernanceMotion>(`/governance/motions/${id}/second`, post({})),
  motionComments: (id: number) => request<MotionComment[]>(`/governance/motions/${id}/comments`),
  addMotionComment: (id: number, body: string) =>
    request<MotionComment>(`/governance/motions/${id}/comments`, post({ body })),
  openMotionVoting: (id: number) => request<GovernanceMotion>(`/governance/motions/${id}/open-voting`, post({})),
};

// ---------------------------------------------------------------- AI valuation + appraiser oracle

export type ValContribution = { factor: string; label: string; log_contribution: number; percent: number };

export type ValuationInputs = {
  property_type: string;
  province: string;
  district: string;
  area_m2: number | string;
  legal_status?: string;
  location_kind?: string;
  floors?: number | string | null;
  bedrooms?: number | string | null;
  frontage_m?: number | string | null;
  road_width_m?: number | string | null;
};

export type AiValuation = {
  id: number;
  asset_id: number | null;
  inputs: ValuationInputs;
  estimate_vnd: string | number;
  low_vnd: string | number;
  high_vnd: string | number;
  estimate_usdc: string;
  low_usdc: string;
  high_usdc: string;
  vnd_per_usdc: number;
  contributions: ValContribution[];
  model_version: string;
  model_hash: string;
  created_at: string | null;
  low90_vnd?: string;
  high90_vnd?: string;
  baseline_vnd?: string;
};

export type OnchainValuation = {
  value_usdc: string;
  ai_estimate_usdc: string;
  issued_at: number;
  valid_until: number;
  recorded_at: number;
  appraisers: number;
  flagged: boolean;
  model_hash: string;
  report_hash: string;
  fresh: boolean;
  count: number;
  deviation_from_ai_pct: number | null;
};

export type AppraisalRow = {
  id: number;
  asset_id: number;
  ai_valuation_id: number | null;
  appraiser: string;
  appraiser_label: string | null;
  value_usdc: string;
  ai_estimate_usdc: string;
  ai_low_usdc: string;
  ai_high_usdc: string;
  outside_ai_range: boolean;
  model_hash: string;
  report_hash: string;
  report_cid: string;
  issued_at: number;
  valid_until: number;
  nonce: string;
  signature: string | null;
  note: string;
  status: "draft" | "pending" | "recorded" | "rejected" | "superseded" | string;
  relay_tx: string | null;
  error: string | null;
};

export type ValuationHistoryRow = {
  index: number;
  value_usdc: string;
  ai_estimate_usdc: string;
  appraisers: number;
  flagged: boolean;
  valid_until: number;
  relayer: string;
  tx_hash: string;
  block: number;
  timestamp: number;
  signed_by: {
    appraiser: string;
    label: string | null;
    nonce: string;
    value_usdc: string;
    report_cid: string;
    report_hash: string;
    ai_verified?: boolean;
    current_model?: boolean;
  }[];
};

export type OracleParams = { address: string; min_appraisers: number; max_spread_bps: number; max_validity_seconds: number };

export type ValuationAsset = {
  asset_id: number;
  symbol: string;
  title: string;
  location: string;
  subtype: string;
  area_m2: number | null;
  token_address: string;
  issuer_id: number;
  token_valuation: string;
  ai: AiValuation | null;
  onchain: OnchainValuation | null;
  pending: number;
};

export type ValuationDetail = {
  asset_id: number;
  symbol: string;
  title: string;
  location: string;
  token_address: string;
  token_valuation: string;
  ai_valuations: AiValuation[];
  appraisals: AppraisalRow[];
  oracle: OracleParams | null;
  onchain: OnchainValuation | null;
  history: ValuationHistoryRow[];
  now?: number;
};

export type AppraiserEntry = {
  address: string;
  label: string | null;
  lab_key: boolean;
  status: "active" | "expired" | "suspended" | "unregistered";
  license_id: string;
  licensed_until: number;
  active: boolean;
};

export type ModelCard = {
  version: string;
  model_hash: string;
  algorithm: string;
  trained_at: string;
  data: {
    name: string;
    source: string;
    revision: string;
    license: string;
    synthetic: boolean;
    kind: string;
    published_range: { train: [string, string]; out_of_time: [string, string] };
    rows: Record<string, number>;
  };
  metrics: Record<"test" | "out_of_time", { n: number; mae_vnd: number; mape: number; median_ape: number; within_20pct: number; r2_log: number; coverage_80: number; coverage_90: number }>;
  conformal: { q80: number; q90: number; n_calibration: number };
  limits: string[];
  options: {
    property_types: Record<string, string>;
    legal_statuses: Record<string, string>;
    location_kinds: Record<string, string>;
    districts: Record<string, string[]>;
    area_range: [number, number];
  };
};

export type PriceCheck = {
  level: "none" | "warn" | "ok" | "outside";
  message?: string;
  appraised_per_token?: string;
  deviation?: number;
  band?: number;
};

export type SignedAppraisal = { appraisal: AppraisalRow; typed_data: Record<string, unknown>; digest: string };

export type AppraisalDraftBody = {
  asset_id: number;
  ai_valuation_id: number;
  value_usdc: string;
  valid_days: number;
  note?: string;
  appraiser?: string;
  appraiser_index?: number;
};

export const valuationApi = {
  model: () => request<ModelCard>("/valuation/model"),
  estimate: (inputs: ValuationInputs, assetId?: number) =>
    request<AiValuation>("/valuation/estimate", post({ inputs, asset_id: assetId ?? null })),
  assets: () => request<ValuationAsset[]>("/valuation/assets"),
  asset: (id: number) => request<ValuationDetail>(`/valuation/assets/${id}`),
  priceCheck: (id: number, pricePerToken: string, kind: "sale" | "market" = "sale") =>
    request<PriceCheck>(`/valuation/assets/${id}/price-check?price_per_token=${encodeURIComponent(pricePerToken)}&kind=${kind}`),
  appraisers: () =>
    request<{ oracle: OracleParams; appraisers: AppraiserEntry[]; lab: { index: number; label: string; address: string }[] }>("/valuation/appraisers"),
  addAppraiser: (address: string, license_id: string, license_days = 730) =>
    request<{ tx_hash: string; gas_used: number }>("/valuation/appraisers", post({ address, license_id, license_days })),
  labSign: (body: AppraisalDraftBody) => request<SignedAppraisal>("/valuation/appraisals/sign", post(body)),
  prepare: (body: AppraisalDraftBody) => request<SignedAppraisal>("/valuation/appraisals/prepare", post(body)),
  attachSignature: (id: number, signature: string) => request<AppraisalRow>(`/valuation/appraisals/${id}/signature`, post({ signature })),
  relay: (assetId: number, ids?: number[]) =>
    request<{ tx_hash: string; gas_used: number; appraisers: number; onchain: OnchainValuation }>(
      `/valuation/assets/${assetId}/relay`,
      post(ids?.length ? { appraisal_ids: ids } : {})
    ),
  syncToken: (assetId: number) => request<{ tx_hash: string; valuation: string }>(`/valuation/assets/${assetId}/sync-token`, post({})),
};

// ------------------------------------------------------------ P0 workflow types (backend app/api/workflow.py, offerings.py)

export type TransitionRow = {
  id: number;
  from_state: string;
  to_state: string;
  actor_id: number | null;
  actor_role: string;
  reason: string;
  reason_code: string;
  attachment_sha256: string;
  tx_hash: string;
  created_at: string | null;
  entry_hash: string;
};

export type Spv = {
  name: string;
  enterprise_code: string;
  status: string;
  registered_address: string;
  charter_sha256: string;
  wallet_address: string | null;
  charter_capital_raw?: string;
  representative_name?: string;
  transfer_contract_sha256?: string;
  spv_certificate_sha256?: string;
};

export type ChecklistItem = { passed: boolean; note?: string };

export type WfOffering = {
  id: number;
  dossier_id: number;
  state: string;
  price_raw: string;
  soft_cap_tokens: number;
  hard_cap_tokens: number;
  min_purchase_tokens: number;
  tier1_max_tokens: number;
  tier2_max_tokens: number;
  opens_at: string | null;
  closes_at: string | null;
  announced_at: string | null;
  foreign_only: boolean;
  fee_bps: number;
  retained_tokens: number;
  retained_lockup_days: number;
  chain_offering_id: number | null;
  allowed_transitions: string[];
};

export type DossierDocument = {
  id: number;
  dossier_id: number;
  kind: "photo" | "inspection" | "certificate" | "legal" | "other" | string;
  filename: string;
  cid: string;
  sha256: string;
  content_type: string;
  size_bytes: number;
  created_at: string | null;
};

export type DossierDocumentInput = {
  kind: string;
  filename: string;
  sha256: string;
  content_type?: string;
  size_bytes?: number;
  cid?: string;
};

export type AppraisalInput = {
  appraiser: string;
  value_raw: string;
  report_sha256: string;
  valid_until?: string | null;
  signature: string;
};

export type DossierCompleteness = {
  complete: boolean;
  ready_to_submit: boolean;
  missing: string[];
  steps: { key: string; label: string; ok: boolean }[];
  price_raw: string;
  foreign_only: boolean;
};

export type TermsDraft = {
  price_raw?: string;
  soft_cap_tokens?: number;
  hard_cap_tokens?: number;
  min_purchase_tokens?: number;
  tier1_max_tokens?: number;
  tier2_max_tokens?: number;
  opens_at?: string;
  closes_at?: string;
  foreign_only?: boolean;
  fee_bps?: number;
  retained_tokens?: number;
  retained_lockup_days?: number;
  max_per_investor?: number;
};

export type Dossier = {
  id: number;
  issuer_id: number;
  state: string;
  title: string;
  subtype: string;
  address: string;
  area_m2: number | null;
  description: string;
  province?: string;
  commune?: string;
  lat?: number | null;
  lng?: number | null;
  land_area_m2?: number | null;
  floor_area_m2?: number | null;
  year_built?: number | null;
  floors?: number | null;
  condition?: string;
  certificate_no: string;
  certificate_sha256: string;
  certificate_issue_no?: string;
  parcel_no?: string;
  map_sheet?: string;
  land_purpose?: string;
  land_term?: string;
  ownership_form?: string;
  owner_name?: string;
  owner_legal?: Record<string, boolean>;
  max_supply_tokens: number;
  valuation_raw: string;
  valuation_valid_until: string | null;
  legal_checklist: Record<string, ChecklistItem>;
  appraisals?: AppraisalInput[];
  ai_valuation_raw?: string;
  terms_draft?: TermsDraft;
  expected_yield_bps?: number;
  documents?: DossierDocument[];
  spv: Spv | null;
  allowed_transitions: string[];
  token_address: string | null;
  real_estate_id: number | null;
  updated_at: string | null;
  completeness?: DossierCompleteness;
  timeline?: TransitionRow[];
  offerings?: WfOffering[];
  /** Latest offering in short (list endpoint). */
  offering?: { id: number; state: string } | null;
};

export type DossierInput = {
  title: string;
  subtype?: string;
  address?: string;
  area_m2?: number | null;
  description?: string;
  certificate_no?: string;
  certificate_sha256?: string;
  max_supply_tokens?: number;
  province?: string;
  commune?: string;
  lat?: number | null;
  lng?: number | null;
  land_area_m2?: number | null;
  floor_area_m2?: number | null;
  year_built?: number | null;
  floors?: number | null;
  condition?: string;
  certificate_issue_no?: string;
  parcel_no?: string;
  map_sheet?: string;
  land_purpose?: string;
  land_term?: string;
  ownership_form?: string;
  owner_name?: string;
  owner_legal?: Record<string, boolean>;
  ai_valuation_raw?: string;
  expected_yield_bps?: number;
  terms_draft?: TermsDraft;
};

export type SpvInput = {
  name: string;
  enterprise_code?: string;
  registered_address?: string;
  charter_sha256?: string;
  wallet_address?: string | null;
  charter_capital_raw?: string;
  representative_name?: string;
  transfer_contract_sha256?: string;
  spv_certificate_sha256?: string;
};

export type LegalReviewInput = {
  legal_checklist?: Record<string, ChecklistItem>;
  valuation_raw?: string;
  valuation_valid_until?: string;
  spv_status?: "pending" | "registered";
};

export type TransitionInput = {
  to: string;
  reason?: string;
  reason_code?: string;
  attachment_sha256?: string;
  wizard?: boolean;
};

export type OfferingTermsInput = {
  price_raw?: string;
  soft_cap_tokens: number;
  hard_cap_tokens: number;
  min_purchase_tokens?: number;
  tier1_max_tokens?: number;
  tier2_max_tokens?: number;
  opens_at: string;
  closes_at: string;
  foreign_only?: boolean;
  fee_bps?: number;
  retained_tokens?: number;
  retained_lockup_days?: number;
};

export type OfferingView = {
  id: number;
  dossier_id: number;
  real_estate_id: number | null;
  token_address: string | null;
  symbol: string | null;
  title: string;
  address: string;
  subtype: string;
  area_m2: number | null;
  description: string;
  valuation_raw: string;
  max_supply_tokens: number;
  state: string;
  chain_status: string | null;
  chain_offering_id: number | null;
  price_raw: string;
  soft_cap_tokens: number;
  hard_cap_tokens: number;
  min_purchase_tokens: number;
  tier1_max_tokens: number;
  tier2_max_tokens: number;
  opens_at: string | null;
  closes_at: string | null;
  foreign_only: boolean;
  fee_bps: number;
  retained_tokens: number;
  retained_lockup_days: number;
  sold_tokens: number;
  investor_count: number;
  settled: boolean;
  progress_pct: number;
  soft_cap_reached: boolean;
  certificate_no: string;
  certificate_sha256: string;
  legal_checklist: Record<string, ChecklistItem>;
  valuation_valid_until: string | null;
  spv_name: string | null;
  eligibility?: {
    eligible: boolean;
    reasons: string[];
    tier: number;
    foreign: boolean | null;
    limit_tokens: number;
    identity_subscribed_tokens?: number;
    remaining_tokens: number;
  };
  position?: { amount_tokens: number; paid_raw: string; state: string } | null;
  positions_by_wallet?: {
    address: string;
    label: string;
    status: string;
    amount_tokens: number;
    paid_raw: string;
    state: string;
  }[];
  linked_wallets?: { address: string; label: string; status: string }[];
};

export type AuditAnchorStatus = {
  ok: boolean;
  chain_ok: boolean;
  first_bad_id: number | null;
  entries: number;
  anchored: { head: string; entries: number; anchored_at: string } | null;
  db_head_at_anchor?: string | null;
  matches: boolean | null;
  entries_since_anchor: number | null;
  history: { head: string; entries: number; tx_hash: string; created_at: string | null }[];
};

// ------------------------------------------------------------ P1-07 Asset Overview & Public Assets

export type AssetOverviewPhoto = {
  id: number;
  filename: string;
  cid: string;
  sha256: string;
  content_type: string;
  url: string;
};

export type PublicAssetItem = {
  id: number;
  symbol: string;
  title: string;
  subtype: string;
  location: string;
  province: string;
  area_m2: number | null;
  price_raw: string;
  expected_yield_bps: number;
  soft_cap_tokens: number;
  hard_cap_tokens: number;
  sold_tokens: number;
  progress_pct: number;
  display_status: string;
  foreign_only: boolean;
  closes_at: string | null;
  cover_photo: AssetOverviewPhoto | null;
};

export type AssetOverviewWarning = {
  code: string;
  severity: string;
  message: string;
};

export type AssetOverviewSignature = {
  purpose: string;
  signer_address: string;
  signer_name?: string | null;
  status: string;
  signed_via?: string;
  tx_hash?: string | null;
  digest?: string;
  document_hash?: string;
  signed_at?: number;
  created_at?: string | null;
};

export type AssetOverviewDoc = {
  id: string;
  source: string;
  category: string;
  filename: string;
  cid: string;
  sha256: string;
  size_bytes: number;
  content_type: string;
  doc_type: string;
  onchain_status: string;
  downloadable: boolean;
};

export type AssetOverviewAppraisal = {
  appraiser: string;
  appraiser_label: string | null;
  value_usdc: string;
  report_hash: string;
  report_cid: string;
  valid_until: string | null;
  status: string;
  signed: boolean;
  outside_ai_range: boolean;
  relay_tx: string | null;
};

export type AssetOverviewProposal = {
  id: number;
  proposal_id: string;
  description: string;
  state: string;
  for_votes: string;
  against_votes: string;
  abstain_votes: string;
  vote_start: number;
  vote_end: number;
  actions: { label?: string }[];
  execute_tx: string | null;
  created_at: string | null;
};

export type AssetOverview = {
  id: number;
  symbol: string;
  token_address: string | null;
  dossier_id: number | null;
  offering_id: number | null;
  foreign_only: boolean;
  header: {
    title: string;
    subtype: string;
    address: string;
    province: string;
    commune: string;
    area_m2: number | null;
    land_area_m2: number | null;
    floor_area_m2: number | null;
    year_built: number | null;
    floors: number | null;
    condition: string;
    description: string;
    display_status: string;
    dossier_state: string | null;
    offering_state: string | null;
    foreign_only: boolean;
    photos: AssetOverviewPhoto[];
  };
  action: {
    offering_id: number | null;
    offering_state: string | null;
    price_raw: string;
    min_purchase_tokens: number;
    tier1_max_tokens: number;
    tier2_max_tokens: number;
    soft_cap_tokens: number;
    hard_cap_tokens: number;
    sold_tokens: number;
    investor_count: number;
    progress_pct: number;
    soft_cap_reached: boolean;
    opens_at: string | null;
    closes_at: string | null;
    legacy_sale_open: boolean;
  };
  investment: {
    valuation_raw: string;
    offering_value_raw: string;
    max_supply_tokens: number;
    total_supply_raw: string | null;
    expected_yield_bps: number;
    fee_bps: number;
    retained_tokens: number;
    retained_pct: number;
    retained_lockup_days: number;
    token_lockup_seconds: number | null;
    foreign_cap_bps: number | null;
    max_holders: number | null;
  };
  financials: {
    basis: string;
    expected_yield_bps: number;
    annual_rent_raw: string;
    annual_expenses_raw: string;
    reserve_fund_raw: string;
    net_cashflow_raw: string;
    expense_ratio_pct: number | null;
    reserve_ratio_pct: number | null;
    actual_ledger_available: boolean;
  };
  legal: {
    certificate: {
      number_masked: string;
      issue_no_masked: string;
      sha256: string;
      parcel_no: string;
      map_sheet: string;
      land_purpose: string;
      land_term: string;
      ownership_form: string;
      legal_status_summary: string;
    };
    spv: {
      name: string;
      enterprise_code: string;
      registered_address: string;
      status: string;
      charter_capital_raw: string;
      charter_sha256: string;
      transfer_contract_sha256: string;
      spv_certificate_sha256: string;
      wallet_address?: string | null;
      representative_name?: string | null;
    } | null;
    checklist: { key: string; passed: boolean; note: string }[];
    signatures: {
      registry: string | null;
      deed_id: number | null;
      deed_cid: string | null;
      complete: boolean;
      issuer: AssetOverviewSignature | null;
      compliance: AssetOverviewSignature | null;
    };
  };
  valuation: {
    current_usdc: string;
    valid_until: string | null;
    onchain: OnchainValuation | null;
    ai: {
      estimate_usdc: string;
      low_usdc: string;
      high_usdc: string;
      model_version: string | null;
      model_hash: string | null;
      deviation_pct: number | null;
    } | null;
    reports: AssetOverviewAppraisal[];
    history: ValuationHistoryRow[];
  };
  documents: {
    items: AssetOverviewDoc[];
    onchain_verification: {
      status: string;
      metadata_cid: string;
      onchain_uri: string;
      onchain_sha256: string;
      computed_sha256: string | null;
      registry: string | null;
    };
  };
  market: {
    orderbook_enabled: boolean;
    phase: string;
    active_escrow_listings: number;
    open_orders?: number;
    trading_halted?: boolean;
    last_trade_price_raw?: string | null;
    message: string;
  };
  governance: {
    enabled: boolean;
    governor_address: string | null;
    timelock_address: string | null;
    record_address: string | null;
    open_proposals: AssetOverviewProposal[];
    executed_decisions: AssetOverviewProposal[];
  };
  risks: {
    spv_interest_notice: string;
    items: { code: string; title: string; detail: string }[];
  };
  investor?: {
    is_investor: boolean;
    role: string;
    verified: boolean;
    kyc_status: string | null;
    tier: number;
    residency_country: number | null;
    foreign: boolean | null;
    onchain_identity?: string | null;
    limit_tokens: number;
    subscribed_tokens: number;
    remaining_tokens: number;
    position: { amount_tokens: number; paid_raw: string; state: string } | null;
    balance_raw: string;
    can_subscribe: boolean;
    warnings: AssetOverviewWarning[];
  };
  rules?: AssetRules | null;
};

export type PublicAssetOverview = Omit<AssetOverview, "investor" | "rules">;

// ------------------------------------------------------------ P2-02/P2-03 Orderbook Types

export type OrderbookLevel = {
  price_raw: string;
  total_remaining_raw: string;
  order_count: number;
};

export type OrderbookLastTrade = {
  fill_id: number;
  price_raw: string;
  fill_amount_raw: string;
  cost_raw: string;
  tx_hash: string | null;
  settled_at: string | null;
};

export type OrderbookPriceBand = {
  reference_price_raw: string | null;
  band_bps: number;
  band_pct: number;
  min_price_raw: string | null;
  max_price_raw: string | null;
  oracle_error: string | null;
  skipped: boolean;
};

export type OrderbookSnapshot = {
  asset_id: number;
  symbol: string;
  title: string;
  token_address: string | null;
  bids: OrderbookLevel[];
  asks: OrderbookLevel[];
  last_trade: OrderbookLastTrade | null;
  price_band: OrderbookPriceBand | null;
  halted: boolean;
  halt_reason: string;
  fee_bps: number;
  tax_bps: number;
};

export type OrderMessage = {
  maker: string;
  assetToken: string;
  side: number | string;
  amount: string;
  pricePerToken: string;
  expiry: string;
  nonce: string;
  salt: string;
};

export type Eip712TypedData = {
  types: Record<string, { name: string; type: string }[]>;
  primaryType: string;
  domain: {
    name?: string;
    version?: string;
    chainId?: number | string;
    verifyingContract?: string;
  };
  message: Record<string, unknown>;
};

export type OrderTypedDataResponse = {
  typed_data: Eip712TypedData;
  signer: string;
  maker: string;
  asset_token: string;
  nonce: number;
  order: OrderMessage;
};

export type CancelTypedDataResponse = {
  typed_data: Eip712TypedData;
  signer: string;
};

export type OrderStatus = "open" | "partially_filled" | "filled" | "expired" | "cancelled" | "halted";

export type OrderItem = {
  id: number;
  asset_id: number;
  asset_symbol: string | null;
  asset_title: string | null;
  asset_token: string;
  maker: string;
  maker_identity: string | null;
  side: "buy" | "sell";
  amount_raw: string;
  filled_raw: string;
  remaining_raw: string;
  price_raw: string;
  expiry: number;
  nonce: number;
  salt: string;
  order_hash: string;
  status: OrderStatus | string;
  error_code: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type LeaseItem = {
  id: number;
  asset_id: number;
  tenant_name: string;
  tenant_tax_code: string | null;
  rent_raw: string;
  deposit_raw: string;
  start_date: string | null;
  end_date: string | null;
  payment_period: string;
  escalation_json: string;
  file_sha256: string;
  file_uri: string;
  status: string;
  created_by: number;
  created_at: string | null;
};

export type LeaseCreateInput = {
  tenant_name: string;
  tenant_tax_code?: string | null;
  rent_raw: string;
  deposit_raw?: string;
  start_date: string;
  end_date: string;
  payment_period: string;
  escalation_json?: string;
  file_sha256: string;
  file_uri?: string;
  status?: string;
};

export type LedgerEntryItem = {
  id: number;
  asset_id: number;
  lease_id: number | null;
  period: string;
  kind: string;
  category: string;
  amount_raw: string;
  currency_note: string;
  doc_sha256: string;
  doc_uri: string;
  note: string;
  created_by: number;
  created_by_name?: string | null;
  created_at: string | null;
  voided: boolean;
  void_reason: string;
};

export type LedgerCreateInput = {
  lease_id?: number | null;
  period: string;
  kind: string;
  category: string;
  amount_raw: string;
  currency_note?: string;
  doc_sha256: string;
  doc_uri?: string;
  note?: string;
};

export type ReservePolicyItem = {
  asset_id: number;
  vacancy_bps: number;
  maintenance_bps: number;
  updated_by: number | null;
  is_default?: boolean;
  updated_at?: string | null;
};

export type PeriodSummary = {
  asset_id: number;
  period: string;
  income_raw: string;
  expense_raw: string;
  vacancy_bps: number;
  maintenance_bps: number;
  vacancy_reserve_raw: string;
  maintenance_reserve_raw: string;
  distributable_raw: string;
  vacant: boolean;
  by_category: Record<string, { income_raw: string; expense_raw: string }>;
  entry_count: number;
};

export type IncidentItem = {
  id: number;
  asset_id: number;
  title: string;
  description: string;
  photo_sha256_json: string;
  quote_raw: string;
  status: string;
  proposal_ref: string | null;
  proposal_placeholder: string;
  created_by: number;
  created_at: string | null;
};

export type IncidentCreateInput = {
  title: string;
  description?: string;
  photo_sha256_json?: string;
  quote_raw?: string;
  status?: string;
};

export type OrderFillItem = {
  id: number;
  asset_id: number;
  buy_order_id: number;
  sell_order_id: number;
  fill_amount_raw: string;
  price_raw: string;
  cost_raw: string;
  status: string;
  tx_hash: string | null;
  fee_raw: string;
  tax_raw: string;
  error_code: string | null;
  error_message: string | null;
  created_at: string | null;
};
