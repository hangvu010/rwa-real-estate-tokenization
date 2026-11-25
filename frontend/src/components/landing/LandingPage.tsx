"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowUpRight, ArrowRight, Check, Building2, ShieldCheck, Wallet } from "lucide-react";
import { api, API_URL, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import { LandingNavbar } from "./LandingNavbar";
import { MagneticButton } from "./MagneticButton";
import { FeatureArtifacts } from "./FeatureArtifacts";
import { ProtocolStack } from "./ProtocolStack";

gsap.registerPlugin(ScrollTrigger);

const HERO_IMAGE = "/landing/hero-villa.jpg";
const MANIFESTO_TEXTURE = "/landing/manifesto-interior.jpg";

const ROLE_PORTALS = [
  {
    key: "investor",
    badge: { vi: "NHÀ ĐẦU TƯ", en: "INVESTOR" },
    title: { vi: "Nhà đầu tư", en: "Investor" },
    italicSubtitle: { vi: "Đồng sở hữu & giao dịch", en: "Co-own & trade" },
    summary: {
      vi: "Đăng ký ví lab sẵn có hoặc dùng tài khoản thử nghiệm, hoàn tất KYC, mua cổ phần sơ cấp từ đơn vị phát hành và giao dịch P2P theo cơ chế allowance.",
      en: "Self-register with a pre-funded lab wallet or use demo accounts, complete KYC, buy primary offerings, and trade P2P via allowance settlement.",
    },
    capabilities: {
      vi: [
        "Tự đăng ký cấp ví lab #5–#9, CCCD mã hóa AES-256-GCM",
        "Mua sơ cấp & niêm yết thứ cấp bằng mUSDC (không escrow)",
        "Xác thực thanh toán 2 lớp bằng OTP 6 số + biên nhận",
        "Nhận cổ tức mUSDC tự động theo snapshot block on-chain",
      ],
      en: [
        "Self-register for funded lab wallets #5–#9 with AES-256-GCM KYC",
        "Primary sale & P2P secondary listings via mUSDC allowance",
        "2-step 6-digit payment OTP with email / lab receipts",
        "Pro-rata mUSDC dividend payouts from on-chain snapshots",
      ],
    },
    ctaLabel: { vi: "Đăng ký nhà đầu tư", en: "Register Investor" },
    ctaHref: "/register",
    featured: false,
    icon: Wallet,
  },
  {
    key: "issuer",
    badge: { vi: "ISSUER_ROLE", en: "ISSUER_ROLE" },
    title: { vi: "Đơn vị phát hành", en: "Property Issuer" },
    italicSubtitle: { vi: "Token hóa & chia cổ tức", en: "Tokenize & distribute" },
    summary: {
      vi: "Soạn bản nháp bất động sản, lưu hồ sơ pháp lý (.docx) lên Kubo local, phát hành AssetToken qua AssetFactory, cập nhật định giá và chia cổ tức mUSDC.",
      en: "Create off-chain property drafts, pin legal deeds (.docx) to local Kubo, deploy AssetTokens via AssetFactory, publish valuations, and distribute mUSDC.",
    },
    capabilities: {
      vi: [
        "Bản nháp off-chain, sinh hồ sơ .docx và xem trang A4 trực tiếp",
        "Token hóa qua AssetFactory.createAssetWithHash kèm SHA-256",
        "Mở bán sơ cấp, cập nhật định giá on-chain (chỉ ISSUER)",
        "Xem trước & phân phối cổ tức mUSDC theo snapshot số dư",
      ],
      en: [
        "Off-chain drafts, .docx deed generation & A4 in-browser preview",
        "Tokenize via AssetFactory.createAssetWithHash with SHA-256 hash",
        "Open primary sales & update on-chain valuation (ISSUER only)",
        "Preview & distribute mUSDC dividends from on-chain snapshots",
      ],
    },
    ctaLabel: { vi: "Vào cổng phát hành", en: "Open Issuer Portal" },
    ctaHref: "/login",
    featured: true,
    icon: Building2,
  },
  {
    key: "governance",
    badge: { vi: "COMPLIANCE & ADMIN", en: "COMPLIANCE & ADMIN" },
    title: { vi: "Tuân thủ & Quản trị", en: "Compliance & Governance" },
    italicSubtitle: { vi: "Tách quyền rạch ròi", en: "Separated authority" },
    summary: {
      vi: "SeparatedAccessControl tách biệt Admin và Tuân thủ: Compliance duyệt KYC, cài đặt trần 30%, đóng băng/cưỡng chế; Admin quản lý vai trò, tạm dừng và đối soát.",
      en: "SeparatedAccessControl divides Admin and Compliance: Compliance owns KYC, 30% foreign cap, freeze & forced transfer; Admin handles roles, pause & audit.",
    },
    capabilities: {
      vi: [
        "Duyệt KYC, giải mã CCCD (có audit) & gắn quốc tịch on-chain",
        "Cấu hình trần nước ngoài 30%, maxHolders và khóa sau mua",
        "Đóng băng ví / chuyển cưỡng chế (chỉ COMPLIANCE_ROLE)",
        "Đối soát Chain–DB, nhật ký kiểm toán & xuất báo cáo CSV",
      ],
      en: [
        "Approve KYC, audited ID reveal & set on-chain foreign status",
        "Configure 30% foreign cap, maxHolders and primary lockup",
        "Freeze wallets & forced transfer (COMPLIANCE_ROLE only)",
        "Chain–DB reconciliation, full audit log & CSV exports",
      ],
    },
    ctaLabel: { vi: "Đăng nhập quản trị", en: "Governance Sign In" },
    ctaHref: "/login",
    featured: false,
    icon: ShieldCheck,
  },
];

export function LandingPage() {
  const rootRef = useRef<HTMLDivElement>(null);
  const { user } = useAuth();
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const langKey = isEn ? "en" : "vi";
  const [config, setConfig] = useState<PublicConfig | null>(null);

  useEffect(() => {
    let active = true;
    api
      .config()
      .then((res) => {
        if (active) setConfig(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const ctx = gsap.context(() => {
      gsap.from(".hero-reveal", {
        y: 36,
        opacity: 0,
        duration: 1.0,
        stagger: 0.11,
        ease: "power3.out",
        delay: 0.12,
      });

      gsap.to(".manifesto-parallax-img", {
        yPercent: 18,
        ease: "none",
        scrollTrigger: {
          trigger: ".manifesto-section",
          start: "top bottom",
          end: "bottom top",
          scrub: true,
        },
      });

      gsap.from(".manifesto-word", {
        yPercent: 115,
        opacity: 0,
        duration: 0.9,
        stagger: 0.05,
        ease: "power3.out",
        scrollTrigger: {
          trigger: ".manifesto-section",
          start: "top 72%",
          once: true,
        },
      });

      gsap.from(".portal-card", {
        y: 32,
        opacity: 0,
        duration: 0.85,
        stagger: 0.12,
        ease: "power3.out",
        scrollTrigger: {
          trigger: ".portals-section",
          start: "top 78%",
          once: true,
        },
      });
    }, root);

    return () => ctx.revert();
  }, []);

  const legacyWords = isEn
    ? ["Legacy", "property", "asks:", "Who", "can", "trust", "paper?"]
    : ["Bất", "động", "sản", "cũ", "hỏi:", "Ai", "giữ", "niềm", "tin?"];
  const protocolWords = isEn ? ["We", "enforce", "it"] : ["Chúng", "tôi", "kiểm", "soát"];
  const emphasisWords = isEn ? ["inside", "the", "token."] : ["ngay", "trong", "token."];

  const chainTag = config
    ? `${config.network_name} · Chain ${config.chain_id ?? "—"}`
    : "Besu QBFT / Anvil";

  return (
    <div
      ref={rootRef}
      data-no-i18n="true"
      className="relative min-h-screen bg-[#F4F1EA] text-[#141413] font-jakarta antialiased overflow-x-clip"
    >
      <LandingNavbar />

      <section className="relative h-[100dvh] min-h-[680px] w-full overflow-hidden flex items-end">
        <img
          src={HERO_IMAGE}
          alt={isEn ? "Contemporary real estate architecture" : "Kiến trúc bất động sản hiện đại"}
          className="absolute inset-0 w-full h-full object-cover scale-[1.03]"
        />

        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-tr from-[#141413] via-[#1B2A24]/82 to-[#141413]/38"
        />
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-t from-[#141413] via-transparent to-[#141413]/45"
        />

        <div className="relative z-10 w-full max-w-7xl mx-auto px-5 sm:px-8 pb-14 sm:pb-20">
          <div className="max-w-3xl space-y-6">
            <div className="hero-reveal inline-flex flex-wrap items-center gap-2.5 rounded-full bg-[#F4F1EA]/10 backdrop-blur-md border border-[#F4F1EA]/15 px-4 py-1.5 font-mono text-[11px] uppercase tracking-[0.16em] text-[#F4F1EA]/90">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              <span>{chainTag}</span>
              <span className="text-[#F4F1EA]/35">•</span>
              <span className="text-[#D7BC8D]">
                {config?.ipfs ? "IPFS Kubo Online" : "IPFS Kubo + SHA-256"}
              </span>
            </div>

            <h1 className="hero-reveal text-[#F4F1EA]">
              <span className="block font-sans font-extrabold tracking-[-0.025em] text-4xl sm:text-5xl lg:text-[62px] leading-[1.22]">
                {isEn ? "Real Estate, made" : "Sở hữu Bất động sản,"}
              </span>
              <span className="block font-cormorant italic font-semibold tracking-[-0.015em] text-4xl sm:text-6xl lg:text-[72px] leading-[1.15] text-[#D7BC8D] mt-1.5 pb-1">
                {isEn ? "Compliant on-chain." : "Minh bạch & Tuân thủ."}
              </span>
            </h1>

            <p className="hero-reveal text-sm sm:text-base text-[#F4F1EA]/80 max-w-2xl leading-relaxed font-normal">
              {isEn
                ? "ERC-3643-style real estate tokenization on permissioned EVM (Besu QBFT / Anvil): KYC whitelist, 30% foreign ownership cap, local Kubo IPFS deeds (.docx + SHA-256), and allowance-based mUSDC settlement."
                : "Hệ thống token hóa bất động sản chuẩn ERC-3643-style trên EVM permissioned (Besu QBFT / Anvil): kiểm tra KYC whitelist, trần sở hữu nước ngoài 30%, hồ sơ pháp lý trên IPFS Kubo (SHA-256) và thanh toán mUSDC không escrow."}
            </p>

            <div className="hero-reveal flex flex-wrap items-center gap-3.5 pt-2">
              {user ? (
                <>
                  <MagneticButton href="/dashboard" variant="bronze" size="lg">
                    <span>{isEn ? "Open Dashboard" : "Vào bảng điều khiển"}</span>
                    <ArrowUpRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                  <MagneticButton href="#instruments" variant="outline-light" size="lg">
                    <span>{isEn ? "Explore Architecture" : "Xem kiến trúc"}</span>
                    <ArrowRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                </>
              ) : (
                <>
                  <MagneticButton href="/login" variant="bronze" size="lg">
                    <span>{isEn ? "Sign In & Try Lab" : "Đăng nhập / Trải nghiệm"}</span>
                    <ArrowUpRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                  <MagneticButton href="/register" variant="outline-light" size="lg">
                    <span>{isEn ? "Register Investor" : "Đăng ký nhà đầu tư"}</span>
                    <ArrowRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                </>
              )}
            </div>
          </div>

          <div className="hero-reveal hidden lg:flex items-center gap-8 absolute right-8 bottom-20 font-mono text-xs text-[#F4F1EA]/70 border-l border-[#F4F1EA]/15 pl-8">
            <div>
              <span className="block text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]">
                {isEn ? "Token Gate" : "Chuẩn kiểm soát"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                ERC-3643-style
              </span>
            </div>
            <div>
              <span className="block text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]">
                {isEn ? "Foreign Cap" : "Trần nước ngoài"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                30% On-Chain
              </span>
            </div>
            <div>
              <span className="block text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]">
                {isEn ? "Infrastructure" : "Hạ tầng"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                Besu · Kubo · mUSDC
              </span>
            </div>
          </div>
        </div>
      </section>

      <FeatureArtifacts />

      <section className="manifesto-section relative overflow-hidden bg-[#141413] text-[#F4F1EA] py-28 sm:py-36 px-5 sm:px-8 rounded-[2.75rem] sm:rounded-[3.5rem] mx-2 sm:mx-5">
        <img
          src={MANIFESTO_TEXTURE}
          alt={isEn ? "Minimalist architectural interior" : "Không gian kiến trúc tối giản"}
          className="manifesto-parallax-img pointer-events-none absolute -top-20 inset-x-0 w-full h-[130%] object-cover opacity-20 mix-blend-luminosity"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-gradient-to-b from-[#141413]/85 via-[#141413]/70 to-[#141413]/95"
        />

        <div className="relative z-10 max-w-5xl mx-auto space-y-12">
          <div className="inline-flex items-center gap-3 font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A]">
            <span className="w-8 h-px bg-[#B8844A]" />
            <span>{isEn ? "Design Decisions" : "Nguyên tắc thiết kế"}</span>
          </div>

          <div className="space-y-10">
            <p className="font-jakarta text-2xl sm:text-4xl lg:text-[42px] font-semibold tracking-tight text-[#F4F1EA]/45 leading-[1.4] flex flex-wrap gap-x-3.5 gap-y-3">
              {legacyWords.map((word, idx) => (
                <span key={`${langKey}-l-${idx}`} className="overflow-hidden inline-block py-1.5 -my-1.5">
                  <span className="manifesto-word inline-block">{word}</span>
                </span>
              ))}
            </p>

            <h2 className="leading-[1.3] flex flex-wrap items-baseline gap-x-4 gap-y-3.5">
              {protocolWords.map((word, idx) => (
                <span key={`${langKey}-p-${idx}`} className="overflow-hidden inline-block py-2 -my-2">
                  <span className="manifesto-word inline-block font-sans text-3xl sm:text-5xl lg:text-[56px] font-extrabold tracking-[-0.025em] text-[#F4F1EA]">
                    {word}
                  </span>
                </span>
              ))}
              {emphasisWords.map((word, idx) => (
                <span key={`${langKey}-e-${idx}`} className="overflow-hidden inline-block py-2 -my-2">
                  <span className="manifesto-word inline-block font-cormorant italic font-semibold text-4xl sm:text-5xl lg:text-[64px] text-[#D7BC8D]">
                    {word}
                  </span>
                </span>
              ))}
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 pt-8 border-t border-[#F4F1EA]/12 text-sm text-[#F4F1EA]/72">
            <p className="leading-relaxed">
              {isEn
                ? "Allowance settlement without escrow: tokens stay in the seller's wallet so every primary and secondary trade passes AssetToken._update KYC & freeze checks."
                : "Thanh toán theo allowance, không escrow: token ở nguyên trong ví người bán đến khi khớp lệnh, đảm bảo mọi giao dịch đều qua cổng kiểm tra KYC và đóng băng trong _update."}
            </p>
            <p className="leading-relaxed">
              {isEn
                ? "Legal deeds (.docx, PDF) live on local Kubo IPFS with SHA-256 metadataHash anchored on each AssetToken for deterministic verification."
                : "Hồ sơ pháp lý (.docx, PDF) lưu trên node Kubo local; mã băm SHA-256 và metadataURI gắn trực tiếp trên từng AssetToken để đối chiếu toàn vẹn bất kỳ lúc nào."}
            </p>
            <p className="leading-relaxed">
              {isEn
                ? "SeparatedAccessControl isolates Admin from Compliance, while PII stays off-chain encrypted with AES-256-GCM and custodial lab keys simplify onboarding."
                : "SeparatedAccessControl tách bạch Admin và Compliance; thông tin CCCD mã hóa AES-256-GCM off-chain và ví lab giúp trải nghiệm trọn vẹn không cần cài tiện ích ngoài."}
            </p>
          </div>
        </div>
      </section>

      <ProtocolStack />

      <section id="portals" className="portals-section relative py-24 sm:py-32 px-5 sm:px-8 max-w-7xl mx-auto">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
            {isEn ? "Access Portals" : "Phân hệ theo vai trò"}
          </span>
          <h2 className="font-sans text-3xl sm:text-5xl font-bold tracking-tight text-[#141413] leading-[1.3]">
            {isEn ? "Separated roles, " : "Phân quyền rạch ròi, "}
            <span className="font-cormorant italic font-semibold text-[#1B2A24] whitespace-nowrap">
              {isEn ? "unified flow." : "vận hành đồng bộ."}
            </span>
          </h2>
          <p className="text-sm text-[#141413]/65 leading-relaxed">
            {isEn
              ? "Try pre-configured lab accounts or self-register as a new investor using funded lab wallets #5–#9."
              : "Chọn nhanh các tài khoản lab sẵn có hoặc tự đăng ký tài khoản nhà đầu tư mới với ví lab #5–#9."}
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-stretch">
          {ROLE_PORTALS.map((portal) => {
            const Icon = portal.icon;
            return (
              <div
                key={portal.key}
                className={`portal-card rounded-[2.5rem] p-8 sm:p-9 flex flex-col justify-between transition-transform duration-300 ${
                  portal.featured
                    ? "bg-[#1B2A24] text-[#F4F1EA] border border-[#B8844A]/40 shadow-[0_28px_70px_-20px_rgba(27,42,36,0.55)] lg:-translate-y-4"
                    : "bg-white text-[#141413] border border-[#1B2A24]/12 shadow-[0_18px_45px_-22px_rgba(20,20,19,0.12)]"
                }`}
              >
                <div className="space-y-6">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`font-mono text-[10px] uppercase tracking-[0.18em] px-3 py-1 rounded-full font-semibold ${
                        portal.featured
                          ? "bg-[#B8844A]/20 text-[#D7BC8D] border border-[#B8844A]/35"
                          : "bg-[#F4F1EA] text-[#1B2A24] border border-[#1B2A24]/10"
                      }`}
                    >
                      {portal.badge[langKey]}
                    </span>
                    <span
                      className={`w-10 h-10 rounded-full flex items-center justify-center ${
                        portal.featured
                          ? "bg-[#F4F1EA]/10 text-[#D7BC8D]"
                          : "bg-[#F4F1EA] text-[#1B2A24]"
                      }`}
                    >
                      <Icon className="w-4 h-4" strokeWidth={1.75} />
                    </span>
                  </div>

                  <div>
                    <h3 className="font-jakarta text-2xl font-bold tracking-tight">
                      {portal.title[langKey]}
                    </h3>
                    <p
                      className={`font-cormorant italic font-semibold text-base mt-0.5 ${
                        portal.featured ? "text-[#D7BC8D]" : "text-[#B8844A]"
                      }`}
                    >
                      {portal.italicSubtitle[langKey]}
                    </p>
                    <p
                      className={`text-xs sm:text-[13px] leading-relaxed mt-3 ${
                        portal.featured ? "text-[#F4F1EA]/78" : "text-[#141413]/65"
                      }`}
                    >
                      {portal.summary[langKey]}
                    </p>
                  </div>

                  <ul
                    className={`space-y-3 pt-5 border-t text-xs ${
                      portal.featured
                        ? "border-[#F4F1EA]/12 text-[#F4F1EA]/85"
                        : "border-[#1B2A24]/10 text-[#141413]/75"
                    }`}
                  >
                    {portal.capabilities[langKey].map((cap) => (
                      <li key={cap} className="flex items-start gap-2.5">
                        <Check
                          className={`w-4 h-4 shrink-0 mt-0.5 ${
                            portal.featured ? "text-[#D7BC8D]" : "text-[#1B2A24]"
                          }`}
                          strokeWidth={2}
                        />
                        <span>{cap}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="pt-8 mt-6">
                  <MagneticButton
                    href={user ? "/dashboard" : portal.ctaHref}
                    variant={portal.featured ? "bronze" : "outline-dark"}
                    size="lg"
                    className="w-full"
                  >
                    <span>
                      {user
                        ? isEn
                          ? "Open Dashboard"
                          : "Vào bảng điều khiển"
                        : portal.ctaLabel[langKey]}
                    </span>
                    <ArrowUpRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <footer className="bg-[#141413] text-[#F4F1EA] rounded-t-[3rem] sm:rounded-t-[4rem] pt-16 sm:pt-20 pb-12 px-6 sm:px-10 mt-8">
        <div className="max-w-7xl mx-auto space-y-14">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-10 items-start">
            <div className="md:col-span-5 space-y-4">
              <div className="flex items-center gap-3">
                <span className="w-9 h-9 rounded-full bg-[#F4F1EA] text-[#141413] flex items-center justify-center font-cormorant italic font-bold text-lg">
                  R
                </span>
                <div>
                  <span className="font-jakarta font-bold text-base tracking-tight block">
                    {isEn ? "RWA Real Estate" : "Cổng Bất Động Sản RWA"}
                  </span>
                  <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A]">
                    {isEn ? "ERC-3643-Style Tokenization Lab" : "Đồ án Token hóa Tài sản Thực"}
                  </span>
                </div>
              </div>
              <p className="text-xs text-[#F4F1EA]/60 max-w-sm leading-relaxed">
                {isEn
                  ? "Academic real-estate tokenization lab on permissioned EVM (Besu QBFT / Anvil), local Kubo IPFS, and mUSDC."
                  : "Hệ thống lab token hóa bất động sản trên EVM permissioned (Besu QBFT / Anvil), lưu chứng thư trên Kubo IPFS local và thanh toán mUSDC."}
              </p>

              <div className="inline-flex items-center gap-2.5 rounded-full bg-[#1C1D1B] border border-[#F4F1EA]/10 px-4 py-2 font-mono text-[11px] text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>{chainTag}</span>
              </div>
            </div>

            <div className="md:col-span-3 space-y-3 text-xs">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A] block">
                {isEn ? "Quick Links" : "Điều hướng"}
              </span>
              <ul className="space-y-2.5 text-[#F4F1EA]/70">
                <li>
                  <Link href="/login" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Sign In / Lab Accounts" : "Đăng nhập / Tài khoản lab"}
                  </Link>
                </li>
                <li>
                  <Link href="/register" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Investor Self-Registration" : "Tự đăng ký nhà đầu tư"}
                  </Link>
                </li>
                <li>
                  <Link href="/dashboard" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Role Dashboard" : "Bảng điều khiển theo vai trò"}
                  </Link>
                </li>
                <li>
                  <a href="#instruments" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Core Architecture" : "Kiến trúc lõi"}
                  </a>
                </li>
              </ul>
            </div>

            <div className="md:col-span-4 space-y-3 text-xs">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A] block">
                {isEn ? "Technical Stack" : "Hạ tầng kỹ thuật"}
              </span>
              <ul className="space-y-2.5 text-[#F4F1EA]/70">
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Smart Contracts: Foundry · ERC-3643-style" : "Smart Contract: Foundry · ERC-3643-style"}
                  </span>
                </li>
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Network: Besu QBFT (2026) / Anvil (31337)" : "Mạng: Besu QBFT (2026) / Anvil (31337)"}
                  </span>
                </li>
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Storage: Kubo IPFS Local + SHA-256" : "Lưu trữ: Kubo IPFS Local + SHA-256"}
                  </span>
                </li>
                <li>
                  <a
                    href={`${API_URL}/docs`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 hover:text-[#D7BC8D] transition-colors font-mono text-[11px]"
                  >
                    <span>{isEn ? "FastAPI Swagger Docs" : "Tài liệu FastAPI Swagger"}</span>
                    <ArrowUpRight className="w-3.5 h-3.5" />
                  </a>
                </li>
              </ul>
            </div>
          </div>

          <div className="pt-8 border-t border-[#F4F1EA]/10 flex flex-col sm:flex-row items-center justify-between gap-3 font-mono text-[11px] text-[#F4F1EA]/45">
            <span>{isEn ? "TTCS RWA Real Estate · Academic Lab" : "TTCS RWA Bất động sản · Môi trường Lab"}</span>
            <span>ERC-3643-Style · Besu QBFT · Kubo</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
