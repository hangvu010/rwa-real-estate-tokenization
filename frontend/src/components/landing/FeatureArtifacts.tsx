"use client";

import React, { useEffect, useState } from "react";
import { ShieldCheck, FileCheck2, Building2, Terminal, CheckCircle2, Lock } from "lucide-react";
import { useLanguage } from "@/context/LanguageContext";

interface ShufflerItem {
  id: string;
  tag: { vi: string; en: string };
  title: { vi: string; en: string };
  metric: { vi: string; en: string };
  meta: { vi: string; en: string };
  status: { vi: string; en: string };
  icon: "building" | "shield" | "file";
}

const INITIAL_SHUFFLER_CARDS: ShufflerItem[] = [
  {
    id: "erc3643",
    tag: { vi: "BẢO VỆ GIAO DỊCH TỰ ĐỘNG", en: "AUTOMATED COMPLIANCE" },
    title: {
      vi: "Kiểm soát danh tính, Trần 30% & Nắm giữ",
      en: "KYC, 30% Foreign Cap & Lockup",
    },
    metric: {
      vi: "Tự động kiểm tra trước mỗi giao dịch",
      en: "Verified automatically on every transfer",
    },
    meta: {
      vi: "Ngăn giao dịch khi chưa xác minh, bị tạm khóa hoặc vượt hạn mức quy định",
      en: "Blocks unverified, frozen, paused, cap-exceeding, or locked transfers",
    },
    status: { vi: "TỰ ĐỘNG", en: "AUTOMATIC" },
    icon: "shield",
  },
  {
    id: "rbac",
    tag: { vi: "PHÂN TÁCH QUYỀN HẠN", en: "INDEPENDENT OVERSIGHT" },
    title: {
      vi: "Quản trị và Tuân thủ hoàn toàn độc lập",
      en: "Admin Cannot Freeze or Force-Transfer",
    },
    metric: {
      vi: "Chống tập trung quyền lực một đầu mối",
      en: "Strict separation between Admin & Compliance",
    },
    meta: {
      vi: "Quản trị quản lý phân quyền; Tuân thủ duyệt danh tính, tạm khóa & xử lý rủi ro",
      en: "Admin manages roles & pauses; Compliance owns KYC, freeze & recovery",
    },
    status: { vi: "ĐỘC LẬP", en: "SEPARATED" },
    icon: "building",
  },
  {
    id: "ipfs",
    tag: { vi: "CHỨNG THƯ PHÁP LÝ", en: "VERIFIED LEGAL DEEDS" },
    title: {
      vi: "Hồ sơ pháp lý lưu trữ & đối chiếu minh bạch",
      en: "Legal Deeds Verified & Ready to Inspect",
    },
    metric: {
      vi: "Gắn mã xác thực chống chỉnh sửa cho từng dự án",
      en: "Tamper-evident document integrity check",
    },
    meta: {
      vi: "Xem trực tiếp bản pháp lý khổ A4 trên trình duyệt và đối chiếu tức thì",
      en: "In-browser A4 viewer with instant authenticity verification",
    },
    status: { vi: "ĐÃ XÁC THỰC", en: "VERIFIED" },
    icon: "file",
  },
];

function AssetRegistryShuffler({ isEn }: { isEn: boolean }) {
  const [cards, setCards] = useState<ShufflerItem[]>(INITIAL_SHUFFLER_CARDS);

  const cycleCards = () => {
    setCards((prev) => {
      const next = [...prev];
      const last = next.pop();
      if (last) next.unshift(last);
      return next;
    });
  };

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = setInterval(cycleCards, 3200);
    return () => clearInterval(timer);
  }, []);

  const renderIcon = (kind: ShufflerItem["icon"]) => {
    if (kind === "building") return <Building2 className="w-4 h-4 text-[#1B2A24]" strokeWidth={1.75} />;
    if (kind === "shield") return <ShieldCheck className="w-4 h-4 text-[#1B2A24]" strokeWidth={1.75} />;
    return <FileCheck2 className="w-4 h-4 text-[#1B2A24]" strokeWidth={1.75} />;
  };

  const langKey = isEn ? "en" : "vi";

  return (
    <div
      onClick={cycleCards}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          cycleCards();
        }
      }}
      aria-label={isEn ? "Cycle compliance and proof cards" : "Chuyển đổi thẻ kiến trúc tuân thủ"}
      className="group relative rounded-[2.25rem] bg-[#EAE5DA]/75 border border-[#1B2A24]/10 p-7 flex flex-col justify-between min-h-[395px] cursor-pointer select-none shadow-[0_18px_45px_-22px_rgba(20,20,19,0.16)]"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <span className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-[#B8844A] font-semibold block">
            {isEn ? "01 / Protection & Proof" : "01 / Bảo vệ & Pháp lý"}
          </span>
          <h3 className="font-jakarta text-xl font-bold tracking-tight text-[#141413] mt-1">
            {isEn ? "Built-In Compliance" : "Kiểm Soát Tuân Thủ Tự Động"}
          </h3>
        </div>
        <span className="shrink-0 whitespace-nowrap font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full bg-white/80 text-[#1B2A24] border border-[#1B2A24]/10">
          {isEn ? "Active" : "Tự động"}
        </span>
      </div>

      <div className="relative h-[210px] mt-6">
        {cards.map((card, index) => {
          const translateY = index * 18;
          const scale = 1 - index * 0.05;
          const opacity = 1 - index * 0.22;
          const zIndex = 30 - index * 10;

          return (
            <div
              key={card.id}
              style={{
                transform: `translate3d(0, ${translateY}px, 0) scale(${scale})`,
                opacity,
                zIndex,
                transition: "transform 680ms cubic-bezier(0.34, 1.56, 0.64, 1), opacity 500ms ease",
              }}
              className="absolute inset-x-0 top-0 rounded-[1.5rem] bg-white border border-[#1B2A24]/10 p-5 shadow-[0_14px_32px_-14px_rgba(20,20,19,0.18)]"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="inline-flex items-center gap-2">
                  <span className="w-7 h-7 rounded-full bg-[#F4F1EA] flex items-center justify-center">
                    {renderIcon(card.icon)}
                  </span>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#1B2A24]/65 font-semibold">
                    {card.tag[langKey]}
                  </span>
                </div>
                <span className="shrink-0 whitespace-nowrap font-mono text-[9.5px] px-2 py-0.5 rounded-full bg-[#1B2A24]/8 text-[#1B2A24] font-semibold">
                  {card.status[langKey]}
                </span>
              </div>

              <div className="mt-3.5">
                <p className="font-jakarta text-sm font-bold text-[#141413] tracking-tight">
                  {card.title[langKey]}
                </p>
                <p className="font-mono text-xs font-semibold text-[#B8844A] mt-1 tabular-nums">
                  {card.metric[langKey]}
                </p>
                <p className="text-[11.5px] text-[#141413]/65 mt-1.5 leading-relaxed line-clamp-1">
                  {card.meta[langKey]}
                </p>
              </div>
            </div>
          );
        })}
      </div>

      <p className="text-xs text-[#141413]/65 leading-relaxed pt-2">
        {isEn
          ? "Every token transfer automatically checks KYC, freeze status, 30% foreign cap, holder limit, and lockup period."
          : "Mọi giao dịch chuyển nhượng đều tự động kiểm tra xác minh danh tính, trạng thái tài khoản, trần nước ngoài 30% và thời gian nắm giữ."}
      </p>
    </div>
  );
}

const TELEMETRY_MESSAGES = [
  {
    cmd: {
      vi: "Bộ phận tuân thủ phê duyệt hồ sơ danh tính → Mở quyền đầu tư",
      en: "Compliance approved investor KYC → Trading access enabled",
    },
    meta: {
      vi: "ĐÃ XÁC MINH DANH TÍNH · GHI NHẬN QUỐC TỊCH",
      en: "KYC VERIFIED · NATIONALITY STATUS RECORDED",
    },
  },
  {
    cmd: {
      vi: "Hoàn tất hồ sơ pháp lý & phát hành cổ phần dự án bất động sản",
      en: "Legal deed verified & property tokens issued for offering",
    },
    meta: {
      vi: "HỒ SƠ KHỚP 100% · CÔNG BỐ ĐỊNH GIÁ MINH BẠCH",
      en: "LEGAL PROOF MATCHED · VALUATION PUBLISHED",
    },
  },
  {
    cmd: {
      vi: "Khớp lệnh mua cổ phần đợt đầu / sàn chuyển nhượng bằng USD",
      en: "Primary sale / Marketplace purchase settled directly in USDC",
    },
    meta: {
      vi: "XÁC THỰC MÃ 6 SỐ · CHUYỂN TIỀN & CỔ PHẦN ĐỒNG THỜI",
      en: "6-DIGIT OTP VERIFIED · INSTANT SIMULTANEOUS SETTLEMENT",
    },
  },
  {
    cmd: {
      vi: "Chi trả cổ tức định kỳ bằng USD → Tự động gửi tới cổ đông hợp lệ",
      en: "Periodic USDC dividend payout → Distributed to eligible holders",
    },
    meta: {
      vi: "XUẤT BIÊN NHẬN & LỊCH SỬ HOẠT ĐỘNG · DỮ LIỆU ĐỒNG BỘ",
      en: "RECEIPTS & ACTIVITY LOGGED · RECORDS IN SYNC",
    },
  },
];

function TelemetryTypewriter({ isEn }: { isEn: boolean }) {
  const [msgIdx, setMsgIdx] = useState(0);
  const [charCount, setCharCount] = useState(0);
  const [phase, setPhase] = useState<"typing" | "holding" | "clearing">("typing");

  const langKey = isEn ? "en" : "vi";
  const activeCmd = TELEMETRY_MESSAGES[msgIdx].cmd[langKey];
  const activeMeta = TELEMETRY_MESSAGES[msgIdx].meta[langKey];

  useEffect(() => {
    setCharCount(0);
    setPhase("typing");
  }, [langKey]);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setCharCount(activeCmd.length);
      return;
    }

    let timeout: ReturnType<typeof setTimeout>;

    if (phase === "typing") {
      if (charCount < activeCmd.length) {
        timeout = setTimeout(() => setCharCount((c) => c + 1), 30);
      } else {
        timeout = setTimeout(() => setPhase("holding"), 1900);
      }
    } else if (phase === "holding") {
      timeout = setTimeout(() => setPhase("clearing"), 350);
    } else {
      timeout = setTimeout(() => {
        setCharCount(0);
        setMsgIdx((idx) => (idx + 1) % TELEMETRY_MESSAGES.length);
        setPhase("typing");
      }, 240);
    }

    return () => clearTimeout(timeout);
  }, [charCount, phase, msgIdx, activeCmd.length]);

  const previousMsgs = [
    TELEMETRY_MESSAGES[(msgIdx + TELEMETRY_MESSAGES.length - 1) % TELEMETRY_MESSAGES.length],
    TELEMETRY_MESSAGES[(msgIdx + TELEMETRY_MESSAGES.length - 2) % TELEMETRY_MESSAGES.length],
  ];

  return (
    <div className="rounded-[2.25rem] bg-[#141413] text-[#F4F1EA] border border-[#F4F1EA]/10 p-7 flex flex-col justify-between min-h-[395px] shadow-[0_22px_50px_-20px_rgba(20,20,19,0.45)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <span className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-[#B8844A] font-semibold block">
            {isEn ? "02 / Live Activity" : "02 / Giao dịch & Minh bạch"}
          </span>
          <h3 className="font-jakarta text-xl font-bold tracking-tight text-[#F4F1EA] mt-1">
            {isEn ? "Real-Time Activity Feed" : "Nhật Ký Hoạt Động Trực Tiếp"}
          </h3>
        </div>
        <span className="shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-400/25">
          <span className="w-1.5 h-1.5 shrink-0 rounded-full bg-emerald-400 animate-pulse" />
          {isEn ? "Live" : "Trực tiếp"}
        </span>
      </div>

      <div className="mt-6 rounded-[1.5rem] bg-[#1C1D1B] border border-[#F4F1EA]/10 p-5 font-mono space-y-4">
        <div className="flex items-center justify-between text-[10px] text-[#F4F1EA]/45 border-b border-[#F4F1EA]/10 pb-2.5">
          <span className="inline-flex items-center gap-1.5">
            <Terminal className="w-3.5 h-3.5 text-[#B8844A]" />
            <span>{isEn ? "activity.ledger" : "nhat_ky_giao_dich"}</span>
          </span>
          <span>{isEn ? "DIRECT" : "TRỰC TIẾP"}</span>
        </div>

        <div className="min-h-[64px]">
          <div className="text-xs sm:text-[13px] text-[#F4F1EA] leading-relaxed break-words">
            <span className="text-[#B8844A] mr-1.5">&gt;</span>
            <span>{activeCmd.slice(0, charCount)}</span>
            <span className="inline-block w-2 h-3.5 ml-0.5 align-middle bg-[#B8844A] animate-pulse" />
          </div>
          <div className="text-[10px] text-emerald-300/80 mt-2 tracking-wider uppercase">
            {charCount >= activeCmd.length
              ? activeMeta
              : isEn
              ? "VERIFYING TRANSACTION..."
              : "ĐANG XÁC NHẬN GIAO DỊCH..."}
          </div>
        </div>

        <div className="space-y-2 pt-3 border-t border-[#F4F1EA]/10 text-[10.5px] text-[#F4F1EA]/50">
          {previousMsgs.map((item, i) => (
            <div key={i} className="flex items-center justify-between gap-2 truncate">
              <span className="truncate">{item.cmd[langKey]}</span>
              <CheckCircle2 className="w-3 h-3 text-emerald-400/75 shrink-0" />
            </div>
          ))}
        </div>
      </div>

      <p className="text-xs text-[#F4F1EA]/65 leading-relaxed pt-2">
        {isEn
          ? "Tokens stay in the seller's wallet until the exact moment payment settles in USDC—fast, direct, and verifiable."
          : "Cổ phần giữ nguyên trong tài khoản người bán đến đúng lúc khớp lệnh thanh toán USD — nhanh gọn, an toàn và minh bạch."}
      </p>
    </div>
  );
}

const PIPELINE_STAGES = [
  { key: "KYC", vi: "XÁC MINH", en: "KYC" },
  { key: "MINT", vi: "PHÁT HÀNH", en: "ISSUE" },
  { key: "SALE", vi: "MỞ BÁN", en: "SALE" },
  { key: "MARKET", vi: "CHUYỂN NHƯỢNG", en: "MARKET" },
  { key: "YIELD", vi: "CỔ TỨC", en: "YIELD" },
];

type CursorPhase = "enter" | "hover-stage" | "click-stage" | "hover-save" | "click-save" | "fade";

function GovernanceCursorScheduler({ isEn }: { isEn: boolean }) {
  const [targetIdx, setTargetIdx] = useState(0);
  const [activeStages, setActiveStages] = useState<number[]>([0, 1]);
  const [phase, setPhase] = useState<CursorPhase>("enter");
  const [savedToast, setSavedToast] = useState(false);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    let cancelled = false;
    const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

    const runLoop = async () => {
      let stepIndex = 2;
      while (!cancelled) {
        setTargetIdx(stepIndex);
        setSavedToast(false);
        setPhase("enter");
        await wait(500);
        if (cancelled) break;

        setPhase("hover-stage");
        await wait(650);
        if (cancelled) break;

        setPhase("click-stage");
        setActiveStages((prev) => (prev.includes(stepIndex) ? prev : [...prev, stepIndex]));
        await wait(420);
        if (cancelled) break;

        setPhase("hover-save");
        await wait(680);
        if (cancelled) break;

        setPhase("click-save");
        setSavedToast(true);
        await wait(750);
        if (cancelled) break;

        setPhase("fade");
        await wait(950);
        if (cancelled) break;

        stepIndex = (stepIndex + 1) % PIPELINE_STAGES.length;
        if (stepIndex === 0) {
          setActiveStages([0]);
        }
      }
    };

    void runLoop();
    return () => {
      cancelled = true;
    };
  }, []);

  const cursorPosition = (() => {
    if (phase === "enter") return { left: "14%", top: "18%", opacity: 0, scale: 1 };
    if (phase === "hover-stage") return { left: `${11 + targetIdx * 19}%`, top: "38%", opacity: 1, scale: 1 };
    if (phase === "click-stage") return { left: `${11 + targetIdx * 19}%`, top: "38%", opacity: 1, scale: 0.88 };
    if (phase === "hover-save") return { left: "72%", top: "77%", opacity: 1, scale: 1 };
    if (phase === "click-save") return { left: "72%", top: "77%", opacity: 1, scale: 0.9 };
    return { left: "72%", top: "77%", opacity: 0, scale: 1 };
  })();

  return (
    <div className="rounded-[2.25rem] bg-white border border-[#1B2A24]/12 p-7 flex flex-col justify-between min-h-[395px] shadow-[0_18px_45px_-22px_rgba(20,20,19,0.12)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <span className="font-mono text-[10.5px] uppercase tracking-[0.2em] text-[#B8844A] font-semibold block">
            {isEn ? "03 / Full Journey" : "03 / Hành trình đầu tư"}
          </span>
          <h3 className="font-jakarta text-xl font-bold tracking-tight text-[#141413] mt-1">
            {isEn ? "End-to-End Lifecycle" : "Quy Trình Khép Kín"}
          </h3>
        </div>
        <span className="shrink-0 whitespace-nowrap font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full bg-[#1B2A24] text-[#F4F1EA]">
          {isEn ? "Synced" : "Đồng bộ"}
        </span>
      </div>

      <div className="relative mt-6 rounded-[1.5rem] bg-[#F4F1EA]/85 border border-[#1B2A24]/10 p-5 overflow-hidden select-none">
        <div className="flex items-center justify-between text-[10px] font-mono text-[#141413]/55 mb-3">
          <span className="inline-flex items-center gap-1.5">
            <Lock className="w-3 h-3 text-[#B8844A]" />
            <span>{isEn ? "INVESTMENT FLOW" : "LUỒNG VẬN HÀNH"}</span>
          </span>
          <span>{savedToast ? (isEn ? "VERIFIED" : "ĐÃ ĐỐI SOÁT") : isEn ? "READY" : "SẴN SÀNG"}</span>
        </div>

        <div className="grid grid-cols-5 gap-1.5 py-2">
          {PIPELINE_STAGES.map((stage, idx) => {
            const active = activeStages.includes(idx);
            const isClicked = phase === "click-stage" && targetIdx === idx;
            return (
              <div
                key={stage.key}
                className={`rounded-xl py-2 px-1 flex items-center justify-center text-center font-mono text-[9.5px] leading-tight font-semibold border transition-all duration-300 ${
                  active
                    ? "bg-[#1B2A24] text-[#F4F1EA] border-[#1B2A24] shadow-xs"
                    : "bg-white text-[#141413]/65 border-[#1B2A24]/12"
                } ${isClicked ? "scale-95 ring-2 ring-[#B8844A]/50" : ""}`}
              >
                {isEn ? stage.en : stage.vi}
              </div>
            );
          })}
        </div>

        <div className="mt-4 pt-3 border-t border-[#1B2A24]/10 flex items-center justify-between gap-2">
          <span className="text-[11px] font-mono text-[#141413]/60 truncate">
            {savedToast
              ? isEn
                ? "All records verified & synced"
                : "Dữ liệu sở hữu đã khớp"
              : isEn
              ? "Waiting next step"
              : "Chờ bước tiếp theo"}
          </span>
          <span
            className={`shrink-0 whitespace-nowrap px-3 py-1.5 rounded-full font-mono text-[10px] font-semibold transition-transform duration-200 ${
              phase === "click-save"
                ? "scale-95 bg-[#B8844A] text-[#F4F1EA]"
                : "bg-[#1B2A24] text-[#F4F1EA]"
            }`}
          >
            {isEn ? "Verify Sync" : "Kiểm tra"}
          </span>
        </div>

        <svg
          aria-hidden="true"
          viewBox="0 0 24 24"
          className="pointer-events-none absolute w-5 h-5 drop-shadow-md transition-all duration-500 ease-[cubic-bezier(0.22,1,0.36,1)]"
          style={{
            left: cursorPosition.left,
            top: cursorPosition.top,
            opacity: cursorPosition.opacity,
            transform: `scale(${cursorPosition.scale})`,
          }}
        >
          <path
            d="M4 3L19 11L11.8 13.4L9.2 20.5L4 3Z"
            fill="#B8844A"
            stroke="#141413"
            strokeWidth="1.5"
            strokeLinejoin="round"
          />
        </svg>
      </div>

      <p className="text-xs text-[#141413]/65 leading-relaxed pt-2">
        {isEn
          ? "Complete flow from property draft and legal deed verification to primary sale, secondary trading, USDC dividends, and sync checks."
          : "Khép kín từ lập hồ sơ dự án, thẩm định pháp lý, phát hành cổ phần đến mở bán lần đầu, chuyển nhượng, chia cổ tức USD và kiểm tra đồng bộ."}
      </p>
    </div>
  );
}

export function FeatureArtifacts() {
  const { lang } = useLanguage();
  const isEn = lang === "en";

  return (
    <section
      id="instruments"
      data-no-i18n="true"
      className="relative py-24 sm:py-32 px-5 sm:px-8 max-w-7xl mx-auto"
    >
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 mb-14">
        <div className="max-w-2xl space-y-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
            {isEn ? "Core Platform Highlights" : "Điểm nổi bật của nền tảng"}
          </span>
          <h2 className="font-sans text-3xl sm:text-5xl font-bold tracking-tight text-[#141413] leading-[1.3]">
            {isEn ? "Built-in compliance, " : "An toàn trong từng giao dịch, "}
            <span className="font-cormorant italic font-semibold text-[#B8844A]">
              {isEn ? "verified legal proof." : "pháp lý minh bạch."}
            </span>
          </h2>
        </div>
        <p className="text-sm text-[#141413]/65 max-w-sm leading-relaxed">
          {isEn
            ? "Automated compliance checks, clearly separated governance, verifiable property deeds, and direct USDC settlement."
            : "Tự động kiểm tra điều kiện giao dịch, phân tách quyền hạn chặt chẽ, xác thực hồ sơ pháp lý trực tiếp và thanh toán USD thuận tiện."}
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <AssetRegistryShuffler isEn={isEn} />
        <TelemetryTypewriter isEn={isEn} />
        <GovernanceCursorScheduler isEn={isEn} />
      </div>
    </section>
  );
}
