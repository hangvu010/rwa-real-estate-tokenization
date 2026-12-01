"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ChevronDown, ChevronUp } from "lucide-react";
import { useLanguage } from "@/context/LanguageContext";

gsap.registerPlugin(ScrollTrigger);

interface ProtocolStep {
  number: string;
  contract: { vi: string; en: string };
  title: { vi: string; en: string };
  italicWord: { vi: string; en: string };
  description: { vi: string; en: string };
  specs: { vi: string[]; en: string[] };
  bg: string;
  text: string;
  accent: string;
  artifact: "seal" | "laser" | "waveform";
}

const PROTOCOL_STEPS: ProtocolStep[] = [
  {
    number: "01",
    contract: {
      vi: "Xác minh danh tính · Phân quyền độc lập · Bảo mật CCCD",
      en: "KYC Verification · Separated Roles · Encrypted Identity",
    },
    title: { vi: "Định danh & Bảo vệ", en: "Identity & Ownership" },
    italicWord: { vi: "Quyền lợi.", en: "Safeguards." },
    description: {
      vi: "Thông tin CCCD được mã hóa riêng tư và không công khai. Sau khi Bộ phận tuân thủ phê duyệt, tài khoản được cấp quyền giao dịch kèm quốc tịch để hệ thống tự động giữ hạn mức nước ngoài 30%, số cổ đông tối đa và thời gian nắm giữ.",
      en: "Personal ID records remain privately encrypted. Once Compliance approves KYC, the account is verified with nationality status so every trade respects the 30% foreign cap, holder limit, and lockup period.",
    },
    specs: {
      vi: [
        "Phân tách quyền hạn: Quản trị viên không thể tự ý khóa hay thu hồi cổ phần",
        "Tự động giữ trần sở hữu nhà đầu tư nước ngoài ở mức tối đa 30%",
        "Hỗ trợ quét giấy tờ tự động khi nộp hồ sơ và ghi nhật ký mọi lượt xem CCCD",
      ],
      en: [
        "Separated authority: Admin cannot freeze accounts or force-transfer tokens",
        "30% foreign ownership limit enforced automatically on every trade",
        "Auto-fill from ID documents during onboarding with audited ID viewing",
      ],
    },
    bg: "bg-[#F4F1EA]",
    text: "text-[#141413]",
    accent: "text-[#B8844A]",
    artifact: "seal",
  },
  {
    number: "02",
    contract: {
      vi: "Hồ sơ pháp lý · Định giá minh bạch · Ký xác nhận điện tử",
      en: "Legal Deeds · Transparent Valuation · Digital Confirmation",
    },
    title: { vi: "Số hóa BĐS &", en: "Property Issuance &" },
    italicWord: { vi: "Chứng thư Pháp lý.", en: "Verified Deeds." },
    description: {
      vi: "Đơn vị phát hành tạo bản nháp dự án, đính kèm bộ hồ sơ pháp lý và hoàn tất ký xác nhận cùng Bộ phận tuân thủ trước khi mở bán. Mỗi bất động sản đều có mã đối chiếu toàn vẹn và lịch sử định giá rõ ràng.",
      en: "Issuers prepare property drafts, attach legal deeds, and collect dual confirmation from Issuer and Compliance before opening a sale. Each property carries an integrity proof and clear valuation history.",
    },
    specs: {
      vi: [
        "Xem trực tiếp hồ sơ pháp lý khổ A4 trên trình duyệt và đối chiếu tính nguyên vẹn",
        "Cập nhật định giá bất động sản minh bạch kèm lịch sử thay đổi theo thời gian",
        "Yêu cầu cả Đơn vị phát hành và Bộ phận tuân thủ xác nhận trước khi mở bán",
      ],
      en: [
        "In-browser A4 legal document viewer with instant integrity verification",
        "Transparent property valuation updates with complete price history",
        "Dual confirmation from Issuer and Compliance required prior to opening sales",
      ],
    },
    bg: "bg-[#1B2A24]",
    text: "text-[#F4F1EA]",
    accent: "text-[#D7BC8D]",
    artifact: "laser",
  },
  {
    number: "03",
    contract: {
      vi: "Mở bán lần đầu · Sàn chuyển nhượng · Cổ tức định kỳ USD",
      en: "Primary Sale · Secondary Marketplace · Automated USDC Dividends",
    },
    title: { vi: "Giao dịch Linh hoạt &", en: "Direct Trading &" },
    italicWord: { vi: "Cổ tức USD.", en: "USDC Dividends." },
    description: {
      vi: "Cổ phần giữ nguyên trong tài khoản người bán cho tới lúc khớp lệnh thanh toán bằng USD — tiền và cổ phần trao đổi đồng thời, bảo vệ bằng mã xác nhận 6 số và chi trả cổ tức tự động theo tỷ lệ sở hữu.",
      en: "Tokens stay safely in the seller's wallet until the exact moment USDC payment completes. Purchases are protected by 6-digit OTP verification, and dividends pay out pro-rata to verified holders.",
    },
    specs: {
      vi: [
        "Mua cổ phần mở bán lần đầu hoặc chuyển nhượng linh hoạt từng phần trên sàn",
        "Xác thực thanh toán 2 lớp bằng mã 6 số kèm biên nhận và xuất báo cáo",
        "Chia cổ tức tự động theo số cổ phần nắm giữ, loại trừ tài khoản đang bị tạm khóa",
      ],
      en: [
        "Instant primary purchases & flexible partial-fill marketplace trades",
        "2-step 6-digit payment OTP with receipts and CSV report exports",
        "Pro-rata USDC dividend payouts automatically excluding frozen accounts",
      ],
    },
    bg: "bg-[#141413]",
    text: "text-[#F4F1EA]",
    accent: "text-[#B8844A]",
    artifact: "waveform",
  },
];

const STEP_COUNT = PROTOCOL_STEPS.length;
const LOCK_MS = 480;
const SCROLL_DURATION_MS = 380;

function CryptographicSealArtifact({ isEn }: { isEn: boolean }) {
  return (
    <div className="relative w-full max-w-[260px] xl:max-w-[305px] aspect-square mx-auto flex items-center justify-center">
      <svg viewBox="0 0 280 280" className="w-full h-full">
        <g className="protocol-spin-slow origin-center">
          <circle
            cx="140"
            cy="140"
            r="118"
            fill="none"
            stroke="#1B2A24"
            strokeOpacity="0.22"
            strokeWidth="1.2"
            strokeDasharray="6 8"
          />
          <circle cx="140" cy="22" r="4" fill="#B8844A" />
          <circle cx="140" cy="258" r="4" fill="#1B2A24" />
        </g>

        <g className="protocol-spin-reverse origin-center">
          <polygon
            points="140,48 205,75 232,140 205,205 140,232 75,205 48,140 75,75"
            fill="none"
            stroke="#B8844A"
            strokeOpacity="0.65"
            strokeWidth="1.5"
          />
          <circle
            cx="140"
            cy="140"
            r="74"
            fill="none"
            stroke="#1B2A24"
            strokeOpacity="0.18"
            strokeWidth="1"
            strokeDasharray="3 5"
          />
        </g>

        <circle cx="140" cy="140" r="46" fill="#1B2A24" />
        <circle cx="140" cy="140" r="38" fill="none" stroke="#B8844A" strokeWidth="1" strokeOpacity="0.6" />
        <path
          d="M127 140.5L136 149.5L154 131.5"
          fill="none"
          stroke="#F4F1EA"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <span className="absolute bottom-1 font-mono text-[10px] uppercase tracking-[0.2em] text-[#1B2A24]/60">
        {isEn ? "KYC · 30% CAP · SEPARATED ROLES" : "XÁC MINH · TRẦN 30% · TÁCH QUYỀN"}
      </span>
    </div>
  );
}

function ScanningParcelGridArtifact({ isEn }: { isEn: boolean }) {
  const cells = Array.from({ length: 25 });
  const highlighted = new Set([6, 7, 8, 11, 12, 13, 16, 17, 18]);

  return (
    <div className="relative w-full max-w-[260px] xl:max-w-[305px] aspect-square mx-auto rounded-[2rem] bg-[#131F1A] border border-[#F4F1EA]/12 p-5 xl:p-6 overflow-hidden flex flex-col justify-between">
      <div className="flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[#D7BC8D]/85">
        <span>{isEn ? "INTEGRITY CHECK" : "ĐỐI CHIẾU TOÀN VẸN"}</span>
        <span>{isEn ? "LEGAL VAULT" : "KHO PHÁP LÝ"}</span>
      </div>

      <div className="relative my-auto py-2">
        <div className="grid grid-cols-5 gap-2">
          {cells.map((_, idx) => (
            <div
              key={idx}
              className={`aspect-square rounded-lg border transition-colors ${
                highlighted.has(idx)
                  ? "bg-[#B8844A]/25 border-[#D7BC8D]/60"
                  : "bg-[#F4F1EA]/[0.04] border-[#F4F1EA]/10"
              }`}
            />
          ))}
        </div>

        <div
          aria-hidden="true"
          className="protocol-laser-beam pointer-events-none absolute inset-x-0 top-2 h-0.5 bg-gradient-to-r from-transparent via-[#D7BC8D] to-transparent shadow-[0_0_18px_4px_rgba(184,132,74,0.65)]"
        />
      </div>

      <div className="flex items-center justify-between font-mono text-[10px] text-[#F4F1EA]/60">
        <span>{isEn ? "A4 DEED VERIFIED" : "HỒ SƠ A4 ĐÃ KHỚP"}</span>
        <span className="text-emerald-300">{isEn ? "AUTHENTIC" : "NGUYÊN VẸN"}</span>
      </div>
    </div>
  );
}

function LiquidityWaveformArtifact({ isEn }: { isEn: boolean }) {
  return (
    <div className="relative w-full max-w-[280px] xl:max-w-[325px] aspect-square mx-auto rounded-[2rem] bg-[#1C1D1B] border border-[#F4F1EA]/10 p-5 xl:p-6 flex flex-col justify-between overflow-hidden">
      <div className="flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[#B8844A]">
        <span>{isEn ? "SETTLEMENT & YIELD" : "THANH TOÁN & CỔ TỨC"}</span>
        <span className="inline-flex items-center gap-1.5 text-emerald-300">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
          {isEn ? "USDC" : "USD"}
        </span>
      </div>

      <svg viewBox="0 0 320 140" className="w-full h-32 xl:h-36 overflow-visible">
        <defs>
          <linearGradient id="waveGrad" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#B8844A" stopOpacity="0.25" />
            <stop offset="50%" stopColor="#D7BC8D" stopOpacity="1" />
            <stop offset="100%" stopColor="#4EB883" stopOpacity="0.9" />
          </linearGradient>
        </defs>

        <line x1="0" y1="35" x2="320" y2="35" stroke="#F4F1EA" strokeOpacity="0.06" strokeDasharray="3 5" />
        <line x1="0" y1="70" x2="320" y2="70" stroke="#F4F1EA" strokeOpacity="0.1" />
        <line x1="0" y1="105" x2="320" y2="105" stroke="#F4F1EA" strokeOpacity="0.06" strokeDasharray="3 5" />

        <path
          d="M 0 78 L 48 78 L 68 78 L 84 42 L 102 102 L 122 22 L 142 94 L 160 66 L 195 66 L 214 48 L 234 86 L 254 34 L 272 78 L 320 78"
          fill="none"
          stroke="#F4F1EA"
          strokeOpacity="0.12"
          strokeWidth="2"
        />

        <path
          className="protocol-wave-path"
          d="M 0 78 L 48 78 L 68 78 L 84 42 L 102 102 L 122 22 L 142 94 L 160 66 L 195 66 L 214 48 L 234 86 L 254 34 L 272 78 L 320 78"
          fill="none"
          stroke="url(#waveGrad)"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeDasharray="520"
          strokeDashoffset="520"
        />
      </svg>

      <div className="grid grid-cols-2 gap-3 pt-3 border-t border-[#F4F1EA]/10 font-mono">
        <div>
          <span className="block text-[9.5px] uppercase text-[#F4F1EA]/45">
            {isEn ? "Settlement" : "Thanh toán"}
          </span>
          <span className="text-sm font-semibold text-[#F4F1EA] tabular-nums">
            {isEn ? "Direct & Instant" : "Trực tiếp"}
          </span>
        </div>
        <div className="text-right">
          <span className="block text-[9.5px] uppercase text-[#F4F1EA]/45">
            {isEn ? "2FA Protection" : "Bảo mật thanh toán"}
          </span>
          <span className="text-sm font-semibold text-[#D7BC8D] tabular-nums">
            {isEn ? "6-Digit OTP" : "Mã xác thực 6 số"}
          </span>
        </div>
      </div>
    </div>
  );
}

function StepCardBody({
  step,
  isEn,
  langKey,
}: {
  step: ProtocolStep;
  isEn: boolean;
  langKey: "vi" | "en";
}) {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-current/10 pb-4">
        <div className="flex items-center gap-3">
          <span className="font-mono text-xs font-bold px-3 py-1 rounded-full border border-current/20">
            {step.number}
          </span>
          <span className="font-mono text-[11px] uppercase tracking-[0.18em] opacity-70">
            {step.contract[langKey]}
          </span>
        </div>
        <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-[#B8844A]">
          {isEn ? `STEP ${step.number}` : `BƯỚC ${step.number}`}
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 xl:gap-8 items-center my-auto">
        <div className="lg:col-span-7 space-y-4">
          <h3 className="font-sans text-2xl sm:text-4xl xl:text-[42px] font-bold tracking-tight leading-[1.22]">
            <span className="block">{step.title[langKey]}</span>
            <span className={`block mt-1 font-cormorant italic font-semibold ${step.accent}`}>
              {step.italicWord[langKey]}
            </span>
          </h3>
          <p className="text-sm sm:text-[15px] opacity-85 leading-relaxed max-w-xl">
            {step.description[langKey]}
          </p>
          <ul className="space-y-2 pt-1">
            {step.specs[langKey].map((spec) => (
              <li key={spec} className="flex items-start gap-3 text-xs sm:text-[13px] opacity-90">
                <span className="w-1.5 h-1.5 rounded-full bg-[#B8844A] shrink-0 mt-1.5" />
                <span>{spec}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="lg:col-span-5">
          {step.artifact === "seal" && <CryptographicSealArtifact isEn={isEn} />}
          {step.artifact === "laser" && <ScanningParcelGridArtifact isEn={isEn} />}
          {step.artifact === "waveform" && <LiquidityWaveformArtifact isEn={isEn} />}
        </div>
      </div>

      <div className="flex items-center justify-between text-[11px] font-mono uppercase tracking-[0.18em] opacity-55 pt-3.5 border-t border-current/10">
        <span>{isEn ? "TRANSPARENT · COMPLIANT" : "MINH BẠCH · TUÂN THỦ"}</span>
        <span>{isEn ? "DIGITAL REAL ESTATE" : "BẤT ĐỘNG SẢN SỐ"}</span>
      </div>
    </>
  );
}

export function ProtocolStack() {
  const sectionRef = useRef<HTMLElement>(null);
  const mobileCardRefs = useRef<Array<HTMLDivElement | null>>([]);
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const langKey = isEn ? "en" : "vi";

  const [isPinnedMode, setIsPinnedMode] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);

  const activeIdxRef = useRef(0);
  const lockUntilRef = useRef(0);
  const animRafRef = useRef<number | null>(null);
  const isAnimatingScrollRef = useRef(false);
  const lastWheelTimeRef = useRef(0);
  const lastWheelDeltaRef = useRef(0);
  const lastWheelDirRef = useRef(0);
  const inertiaLockDirRef = useRef(0);

  // Sync ref whenever state changes
  useEffect(() => {
    activeIdxRef.current = activeIdx;
  }, [activeIdx]);

  // Detect desktop viewport (>= 1024px wide and >= 680px tall) and reduced-motion preference
  useEffect(() => {
    const motionMq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const updateMode = () => {
      const reduced = motionMq.matches;
      setReducedMotion(reduced);
      setIsPinnedMode(!reduced && window.innerWidth >= 1024 && window.innerHeight >= 680);
    };
    updateMode();
    window.addEventListener("resize", updateMode);
    motionMq.addEventListener("change", updateMode);
    return () => {
      window.removeEventListener("resize", updateMode);
      motionMq.removeEventListener("change", updateMode);
    };
  }, []);

  // Keep downstream ScrollTriggers (e.g. Role Portals reveal in LandingPage) aligned when section height changes
  useEffect(() => {
    const raf = requestAnimationFrame(() => {
      ScrollTrigger.refresh();
    });
    return () => cancelAnimationFrame(raf);
  }, [isPinnedMode]);

  // Ambient SVG animations inside the 3 artifacts (re-run safely when mode switches)
  useEffect(() => {
    const el = sectionRef.current;
    if (!el || reducedMotion) return;

    const ctx = gsap.context(() => {
      gsap.to(".protocol-spin-slow", {
        rotation: 360,
        duration: 24,
        repeat: -1,
        ease: "none",
        transformOrigin: "50% 50%",
      });
      gsap.to(".protocol-spin-reverse", {
        rotation: -360,
        duration: 18,
        repeat: -1,
        ease: "none",
        transformOrigin: "50% 50%",
      });
      gsap.to(".protocol-laser-beam", {
        y: 155,
        duration: 2.6,
        repeat: -1,
        yoyo: true,
        ease: "sine.inOut",
      });
      gsap.to(".protocol-wave-path", {
        strokeDashoffset: 0,
        duration: 2.4,
        repeat: -1,
        repeatDelay: 0.4,
        ease: "power2.inOut",
      });
    }, el);

    return () => ctx.revert();
  }, [isPinnedMode, reducedMotion]);

  const getTrackMetrics = useCallback(() => {
    const el = sectionRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const top = rect.top + window.scrollY;
    const span = Math.max(el.offsetHeight - window.innerHeight, 1);
    return { rect, top, span };
  }, []);

  const animateScrollTo = useCallback((targetY: number) => {
    if (animRafRef.current !== null) {
      cancelAnimationFrame(animRafRef.current);
      animRafRef.current = null;
    }
    const startY = window.scrollY;
    const diff = targetY - startY;
    if (Math.abs(diff) < 2) {
      window.scrollTo(0, targetY);
      isAnimatingScrollRef.current = false;
      return;
    }
    isAnimatingScrollRef.current = true;
    const startTime = performance.now();

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / SCROLL_DURATION_MS);
      // Cubic ease-out for crisp architectural feel
      const eased = 1 - Math.pow(1 - t, 3);
      window.scrollTo(0, Math.round(startY + diff * eased));
      if (t < 1) {
        animRafRef.current = requestAnimationFrame(tick);
      } else {
        animRafRef.current = null;
        isAnimatingScrollRef.current = false;
      }
    };
    animRafRef.current = requestAnimationFrame(tick);
  }, []);

  const goToStep = useCallback(
    (nextIndex: number, fromWheelDir = 0) => {
      const clamped = Math.max(0, Math.min(STEP_COUNT - 1, nextIndex));
      activeIdxRef.current = clamped;
      setActiveIdx(clamped);

      if (!isPinnedMode) {
        const card = mobileCardRefs.current[clamped];
        if (card) {
          card.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
        }
        return;
      }

      const m = getTrackMetrics();
      if (!m) return;
      const progress = clamped / (STEP_COUNT - 1);
      const targetY = Math.round(m.top + progress * m.span);
      lockUntilRef.current = performance.now() + LOCK_MS;
      inertiaLockDirRef.current = fromWheelDir;
      animateScrollTo(targetY);
    },
    [animateScrollTo, getTrackMetrics, isPinnedMode, reducedMotion]
  );

  // Desktop pinned scroll-step controller + scrollbar sync + keyboard navigation
  useEffect(() => {
    if (!isPinnedMode) return;

    const onScroll = () => {
      if (isAnimatingScrollRef.current) return;
      const m = getTrackMetrics();
      if (!m) return;
      const raw = (window.scrollY - m.top) / m.span;
      const clamped = Math.max(0, Math.min(1, raw));
      const nearest = Math.round(clamped * (STEP_COUNT - 1));
      if (nearest !== activeIdxRef.current) {
        activeIdxRef.current = nearest;
        setActiveIdx(nearest);
      }
    };

    const onWheel = (e: WheelEvent) => {
      const absDelta = Math.abs(e.deltaY);
      if (absDelta < 4) return;
      // Ignore horizontal trackpad gestures
      if (Math.abs(e.deltaX) > absDelta * 1.2) return;

      const m = getTrackMetrics();
      if (!m) return;

      const dir = e.deltaY > 0 ? 1 : -1;
      const now = performance.now();
      const gap = now - lastWheelTimeRef.current;
      const prevDelta = lastWheelDeltaRef.current;
      const prevDir = lastWheelDirRef.current;
      lastWheelTimeRef.current = now;
      lastWheelDeltaRef.current = absDelta;
      lastWheelDirRef.current = dir;

      const { rect } = m;
      // Is the sticky viewport currently pinned (section top <= 2px and section bottom >= vh - 2px)?
      const isPinned = rect.top <= 4 && rect.bottom >= window.innerHeight - 4;

      // Also catch clean entry from just above or just below so a single flick lands squarely on Step 01 / Step 03
      const enteringFromTop = dir > 0 && rect.top > 4 && rect.top <= 140;
      const enteringFromBottom =
        dir < 0 && rect.bottom < window.innerHeight - 4 && rect.bottom >= window.innerHeight - 140;

      if (!isPinned && !enteringFromTop && !enteringFromBottom) {
        inertiaLockDirRef.current = 0;
        return;
      }

      // Guard against trackpad momentum tail after a recent step transition
      const inCooldown = now < lockUntilRef.current;
      const isMomentumTail =
        inertiaLockDirRef.current === dir &&
        prevDir === dir &&
        gap < 95 &&
        absDelta <= Math.max(prevDelta * 1.15, 22);

      if (inCooldown || isMomentumTail) {
        // Consume stray inertia events inside the pinned section so we never overshoot or leave accidentally
        if (isPinned || enteringFromTop || enteringFromBottom) {
          e.preventDefault();
        }
        return;
      }

      // Fresh gesture detected — clear previous inertia guard
      inertiaLockDirRef.current = 0;

      if (enteringFromTop) {
        e.preventDefault();
        goToStep(0, dir);
        return;
      }

      if (enteringFromBottom) {
        e.preventDefault();
        goToStep(STEP_COUNT - 1, dir);
        return;
      }

      // Inside pinned section: step 1 slide at a time; release cleanly at ends
      const cur = activeIdxRef.current;
      if (dir > 0 && cur < STEP_COUNT - 1) {
        e.preventDefault();
        goToStep(cur + 1, dir);
      } else if (dir < 0 && cur > 0) {
        e.preventDefault();
        goToStep(cur - 1, dir);
      }
      // At cur === 0 & dir < 0, or cur === STEP_COUNT - 1 & dir > 0: do NOT preventDefault -> exits section smoothly!
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
        return;
      }
      const m = getTrackMetrics();
      if (!m) return;
      const isPinned = m.rect.top <= 12 && m.rect.bottom >= window.innerHeight - 12;
      if (!isPinned) return;

      const cur = activeIdxRef.current;
      if ((e.key === "ArrowDown" || e.key === "ArrowRight" || e.key === "PageDown") && cur < STEP_COUNT - 1) {
        e.preventDefault();
        goToStep(cur + 1);
      } else if ((e.key === "ArrowUp" || e.key === "ArrowLeft" || e.key === "PageUp") && cur > 0) {
        e.preventDefault();
        goToStep(cur - 1);
      }
    };

    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKeyDown);
      if (animRafRef.current !== null) {
        cancelAnimationFrame(animRafRef.current);
        animRafRef.current = null;
      }
      isAnimatingScrollRef.current = false;
    };
  }, [getTrackMetrics, goToStep, isPinnedMode]);

  const headerControls = (
    <div className="flex items-center gap-2.5 shrink-0">
      <div
        role="tablist"
        aria-label={isEn ? "Process steps" : "Các bước quy trình"}
        className="inline-flex items-center gap-1 rounded-full bg-[#EAE5DA]/85 border border-[#1B2A24]/12 p-1"
      >
        {PROTOCOL_STEPS.map((step, idx) => {
          const isActive = idx === activeIdx;
          return (
            <button
              key={step.number}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-current={isActive ? "step" : undefined}
              onClick={() => goToStep(idx)}
              className={`px-3 py-1.5 rounded-full font-mono text-xs font-semibold transition-colors duration-150 cursor-pointer ${
                isActive
                  ? "bg-[#1B2A24] text-[#F4F1EA] shadow-xs"
                  : "bg-transparent text-[#141413]/65 hover:text-[#141413] hover:bg-[#F4F1EA]/70"
              }`}
            >
              {step.number}
            </button>
          );
        })}
      </div>

      <div className="inline-flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => goToStep(activeIdx - 1)}
          disabled={activeIdx === 0}
          aria-label={isEn ? "Previous step" : "Bước trước"}
          className="w-9 h-9 rounded-full border border-[#1B2A24]/15 bg-[#FAF8F4] text-[#141413] inline-flex items-center justify-center transition-colors hover:border-[#B8844A] hover:bg-white disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
        >
          <ChevronUp className="w-4 h-4" strokeWidth={2} />
        </button>
        <button
          type="button"
          onClick={() => goToStep(activeIdx + 1)}
          disabled={activeIdx === STEP_COUNT - 1}
          aria-label={isEn ? "Next step" : "Bước tiếp theo"}
          className="w-9 h-9 rounded-full border border-[#1B2A24]/15 bg-[#FAF8F4] text-[#141413] inline-flex items-center justify-center transition-colors hover:border-[#B8844A] hover:bg-white disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
        >
          <ChevronDown className="w-4 h-4" strokeWidth={2} />
        </button>
      </div>
    </div>
  );

  const sectionHeader = (
    <div className="flex flex-col md:flex-row md:items-end justify-between gap-5 px-1">
      <div className="max-w-2xl space-y-2">
        <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
          {isEn ? "How Investing Works" : "Quy trình 3 bước khép kín"}
        </span>
        <h2 className="font-sans text-3xl sm:text-4xl lg:text-[44px] font-bold tracking-tight text-[#141413] leading-[1.22]">
          {isEn ? "Three layers of " : "Ba tầng bảo vệ "}
          <span className="font-cormorant italic font-semibold text-[#1B2A24]">
            {isEn ? "investor confidence." : "quyền sở hữu."}
          </span>
        </h2>
      </div>
      {headerControls}
    </div>
  );

  // Desktop pinned slide-per-scroll layout
  if (isPinnedMode) {
    return (
      <section
        id="protocol"
        ref={sectionRef}
        data-no-i18n="true"
        className="relative"
        style={{ height: `${STEP_COUNT * 100}dvh` }}
      >
        <div className="sticky top-0 h-[100dvh] flex flex-col max-w-6xl mx-auto px-4 sm:px-8 pt-24 pb-7">
          <div className="mb-5 shrink-0">{sectionHeader}</div>

          <div className="relative flex-1 min-h-0 w-full max-h-[560px] my-auto rounded-[2.5rem] sm:rounded-[3rem] shadow-[0_28px_70px_-24px_rgba(20,20,19,0.28)] overflow-hidden">
            {PROTOCOL_STEPS.map((step, idx) => {
              const isActive = idx === activeIdx;
              const isPast = idx < activeIdx;
              const transform = isActive
                ? "translate3d(0, 0%, 0) scale(1)"
                : isPast
                ? "translate3d(0, 0%, 0) scale(0.98)"
                : "translate3d(0, 102%, 0) scale(1)";

              return (
                <div
                  key={step.number}
                  aria-hidden={!isActive}
                  style={{
                    zIndex: idx + 1,
                    transform,
                    opacity: 1,
                    transition: "transform 380ms cubic-bezier(0.22, 1, 0.36, 1)",
                  }}
                  className={`absolute inset-0 rounded-[2.5rem] sm:rounded-[3rem] border border-[#1B2A24]/15 ${step.bg} ${step.text} p-7 xl:p-11 flex flex-col justify-between gap-5 will-change-transform ${
                    isActive ? "pointer-events-auto" : "pointer-events-none"
                  }`}
                >
                  <StepCardBody step={step} isEn={isEn} langKey={langKey} />
                </div>
              );
            })}
          </div>
        </div>
      </section>
    );
  }

  // Mobile / short-screen / reduced-motion fallback: crisp vertical stack with zero blur
  return (
    <section
      id="protocol"
      ref={sectionRef}
      data-no-i18n="true"
      className="relative py-20 sm:py-28 px-4 sm:px-8 max-w-6xl mx-auto"
    >
      <div className="mb-10">{sectionHeader}</div>

      <div className="space-y-6">
        {PROTOCOL_STEPS.map((step, idx) => (
          <div
            key={step.number}
            ref={(node) => {
              mobileCardRefs.current[idx] = node;
            }}
            className={`scroll-mt-24 rounded-[2.25rem] sm:rounded-[2.75rem] border border-[#1B2A24]/15 ${step.bg} ${step.text} p-6 sm:p-10 shadow-[0_22px_55px_-22px_rgba(20,20,19,0.24)] flex flex-col justify-between gap-8`}
          >
            <StepCardBody step={step} isEn={isEn} langKey={langKey} />
          </div>
        ))}
      </div>
    </section>
  );
}
