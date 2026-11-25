"use client";

import React, { useEffect, useRef } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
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
      vi: "IdentityRegistry · SeparatedAccessControl · AES-256-GCM",
      en: "IdentityRegistry · SeparatedAccessControl · AES-256-GCM",
    },
    title: { vi: "Định danh & Trần sở hữu", en: "Identity & Foreign" },
    italicWord: { vi: "Tuân thủ.", en: "Cap Gate." },
    description: {
      vi: "Thông tin CCCD được mã hóa AES-256-GCM off-chain, không bao giờ đưa lên blockchain. Khi Compliance duyệt, ví được whitelist kèm quốc tịch để _update tự động kiểm soát trần nước ngoài 30%, số người nắm giữ tối đa và khóa sau mua sơ cấp.",
      en: "Citizen IDs stay off-chain encrypted with AES-256-GCM. Once approved by COMPLIANCE_ROLE, wallets enter IdentityRegistry with nationality flags so _update enforces the 30% foreign cap, maxHolders, freeze, pause and primary lockup.",
    },
    specs: {
      vi: [
        "Phân tách quyền: Admin không thể đóng băng hay chuyển cưỡng chế",
        "Trần sở hữu nước ngoài 30% (3000 bps) kiểm tra ngay khi chuyển token",
        "Tự đăng ký cấp sẵn ví lab #5–#9, giải mã CCCD có ghi nhật ký kiểm toán",
      ],
      en: [
        "SeparatedAccessControl: Admin cannot freeze or force-transfer tokens",
        "30% foreign ownership cap (3000 bps) enforced atomically on transfer",
        "Self-registration assigns funded lab wallets #5–#9 with audited ID reveal",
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
      vi: "AssetFactory · AssetToken · Local Kubo IPFS · SHA-256",
      en: "AssetFactory · AssetToken · Local Kubo IPFS · SHA-256",
    },
    title: { vi: "Số hóa BĐS &", en: "Tokenization &" },
    italicWord: { vi: "Chứng thư Kubo.", en: "Kubo Proof." },
    description: {
      vi: "Đơn vị phát hành tạo bản nháp off-chain, đính kèm hồ sơ pháp lý (.docx, PDF, ảnh) lên node Kubo local rồi gọi AssetFactory.createAssetWithHash để ghi metadataURI và mã băm SHA-256 lên AssetToken, kèm định giá on-chain.",
      en: "Issuers prepare off-chain drafts, upload legal deeds (.docx, PDF, images) to local Kubo IPFS, and deploy an AssetToken via AssetFactory.createAssetWithHash with on-chain SHA-256 metadataHash and issuer valuation updates.",
    },
    specs: {
      vi: [
        "Xem trực tiếp hồ sơ .docx dạng trang A4 và kiểm tra khớp SHA-256",
        "Hỗ trợ cập nhật định giá on-chain (chỉ ISSUER_ROLE) kèm lịch sử biến động",
        "Chạy linh hoạt trên Anvil (31337) hoặc Besu QBFT 4 validator (2026)",
      ],
      en: [
        "In-browser A4 .docx viewer with live SHA-256 integrity verification",
        "On-chain valuation updates (ISSUER_ROLE only) with full price history",
        "Runs seamlessly on Anvil (31337) or 4-validator Besu QBFT (chainId 2026)",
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
      vi: "PrimarySale · Marketplace (Allowance) · Snapshot Cổ tức mUSDC",
      en: "PrimarySale · Allowance Marketplace · Snapshot mUSDC Yield",
    },
    title: { vi: "Thanh khoản Allowance &", en: "Allowance Market &" },
    italicWord: { vi: "Cổ tức mUSDC.", en: "mUSDC Yield." },
    description: {
      vi: "PrimarySale và Marketplace dùng cơ chế allowance (không escrow) để mọi giao dịch vẫn chịu kiểm tra KYC/freeze của _update. Thanh toán bằng mUSDC được bảo vệ bởi OTP 6 số, kèm chia cổ tức theo snapshot on-chain.",
      en: "PrimarySale and Marketplace use allowance-based settlement without escrow so every buy goes through _update compliance checks. Purchases require 6-digit email OTP, and dividends distribute mUSDC pro-rata from on-chain snapshots.",
    },
    specs: {
      vi: [
        "Mua sơ cấp & niêm yết thứ cấp P2P khớp lệnh từng phần atomic",
        "Xác thực OTP thanh toán (SMTP hoặc lab mode) và xuất biên nhận + CSV",
        "Chia cổ tức theo snapshot block, tự động loại ví đóng băng hoặc mất KYC",
      ],
      en: [
        "Atomic primary purchases & partial-fill P2P listings without escrow",
        "2-step payment OTP (SMTP or lab mode) with receipts & CSV exports",
        "Pro-rata mUSDC dividends at snapshot block excluding frozen/unverified",
      ],
    },
    bg: "bg-[#141413]",
    text: "text-[#F4F1EA]",
    accent: "text-[#B8844A]",
    artifact: "waveform",
  },
];

function CryptographicSealArtifact({ isEn }: { isEn: boolean }) {
  return (
    <div className="relative w-full max-w-[330px] aspect-square mx-auto flex items-center justify-center">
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
      <span className="absolute bottom-2 font-mono text-[10px] uppercase tracking-[0.2em] text-[#1B2A24]/60">
        {isEn ? "KYC · 30% CAP · SEPARATED RBAC" : "KYC · TRẦN 30% · TÁCH QUYỀN"}
      </span>
    </div>
  );
}

function ScanningParcelGridArtifact({ isEn }: { isEn: boolean }) {
  const cells = Array.from({ length: 25 });
  const highlighted = new Set([6, 7, 8, 11, 12, 13, 16, 17, 18]);

  return (
    <div className="relative w-full max-w-[330px] aspect-square mx-auto rounded-[2rem] bg-[#131F1A] border border-[#F4F1EA]/12 p-6 overflow-hidden flex flex-col justify-between">
      <div className="flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[#D7BC8D]/85">
        <span>{isEn ? "SHA-256 PROOF" : "BĂM SHA-256"}</span>
        <span>KUBO IPFS</span>
      </div>

      <div className="relative my-auto py-3">
        <div className="grid grid-cols-5 gap-2.5">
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
        <span>{isEn ? "A4 .DOCX VERIFIED" : "HỒ SƠ .DOCX KHỚP"}</span>
        <span className="text-emerald-300">ON-CHAIN</span>
      </div>
    </div>
  );
}

function LiquidityWaveformArtifact({ isEn }: { isEn: boolean }) {
  return (
    <div className="relative w-full max-w-[350px] aspect-square mx-auto rounded-[2rem] bg-[#1C1D1B] border border-[#F4F1EA]/10 p-6 flex flex-col justify-between overflow-hidden">
      <div className="flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[#B8844A]">
        <span>{isEn ? "SETTLEMENT & YIELD" : "THANH TOÁN & CỔ TỨC"}</span>
        <span className="inline-flex items-center gap-1.5 text-emerald-300">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
          mUSDC
        </span>
      </div>

      <svg viewBox="0 0 320 140" className="w-full h-36 overflow-visible">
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
            {isEn ? "Market Model" : "Cơ chế sàn"}
          </span>
          <span className="text-sm font-semibold text-[#F4F1EA] tabular-nums">Allowance</span>
        </div>
        <div className="text-right">
          <span className="block text-[9.5px] uppercase text-[#F4F1EA]/45">
            {isEn ? "2FA Protection" : "Bảo mật thanh toán"}
          </span>
          <span className="text-sm font-semibold text-[#D7BC8D] tabular-nums">OTP 6-Digit</span>
        </div>
      </div>
    </div>
  );
}

export function ProtocolStack() {
  const sectionRef = useRef<HTMLElement>(null);
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const langKey = isEn ? "en" : "vi";

  useEffect(() => {
    const el = sectionRef.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const ctx = gsap.context(() => {
      const cards = gsap.utils.toArray<HTMLElement>(".protocol-stack-card");
      cards.forEach((card, i) => {
        const nextCard = cards[i + 1];
        if (!nextCard) return;

        gsap.to(card, {
          scale: 0.9,
          opacity: 0.5,
          filter: "blur(20px)",
          ease: "none",
          scrollTrigger: {
            trigger: nextCard,
            start: "top bottom-=80",
            end: "top top+=100",
            scrub: true,
          },
        });
      });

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
        y: 185,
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
  }, []);

  return (
    <section
      id="protocol"
      ref={sectionRef}
      data-no-i18n="true"
      className="relative py-24 sm:py-32 px-4 sm:px-8 max-w-6xl mx-auto"
    >
      <div className="max-w-2xl mb-16 space-y-3 px-1">
        <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
          {isEn ? "End-to-End Architecture" : "Quy trình 3 lớp khép kín"}
        </span>
        <h2 className="font-sans text-3xl sm:text-5xl font-bold tracking-tight text-[#141413] leading-[1.3]">
          {isEn ? "Three layers of " : "Ba tầng bảo chứng "}
          <span className="font-cormorant italic font-semibold text-[#1B2A24]">
            {isEn ? "protocol certainty." : "tài sản thực."}
          </span>
        </h2>
      </div>

      <div className="space-y-8">
        {PROTOCOL_STEPS.map((step) => (
          <div
            key={step.number}
            className={`protocol-stack-card sticky top-20 rounded-[2.5rem] sm:rounded-[3rem] border border-[#1B2A24]/15 ${step.bg} ${step.text} p-7 sm:p-12 shadow-[0_28px_70px_-24px_rgba(20,20,19,0.28)] min-h-[540px] flex flex-col justify-between gap-10`}
          >
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-current/10 pb-5">
              <div className="flex items-center gap-3">
                <span className="font-mono text-xs font-bold px-3 py-1 rounded-full border border-current/20">
                  {step.number}
                </span>
                <span className="font-mono text-[11px] uppercase tracking-[0.18em] opacity-70">
                  {step.contract[langKey]}
                </span>
              </div>
              <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-[#B8844A]">
                {isEn ? "PROTOCOL LAYER" : "TẦNG GIAO THỨC"}
              </span>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
              <div className="lg:col-span-7 space-y-5">
                <h3 className="font-sans text-3xl sm:text-4xl lg:text-[42px] font-bold tracking-tight leading-[1.25]">
                  <span className="block">{step.title[langKey]}</span>
                  <span className={`block mt-1.5 font-cormorant italic font-semibold ${step.accent}`}>
                    {step.italicWord[langKey]}
                  </span>
                </h3>
                <p className="text-sm sm:text-base opacity-80 leading-relaxed max-w-xl">
                  {step.description[langKey]}
                </p>
                <ul className="space-y-2.5 pt-2">
                  {step.specs[langKey].map((spec) => (
                    <li key={spec} className="flex items-center gap-3 text-xs sm:text-[13px] opacity-85">
                      <span className="w-1.5 h-1.5 rounded-full bg-[#B8844A] shrink-0" />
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

            <div className="flex items-center justify-between text-[11px] font-mono uppercase tracking-[0.18em] opacity-55 pt-4 border-t border-current/10">
              <span>FOUNDRY + FASTAPI + NEXT.JS</span>
              <span>BESU QBFT · ANVIL · KUBO</span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
