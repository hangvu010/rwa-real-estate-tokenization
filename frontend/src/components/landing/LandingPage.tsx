"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowUpRight, ArrowRight, Check, Building2, ShieldCheck, Wallet } from "lucide-react";
import { api, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import { LandingNavbar } from "./LandingNavbar";
import { MagneticButton } from "./MagneticButton";
import { FeatureArtifacts } from "./FeatureArtifacts";
import { ProtocolStack } from "./ProtocolStack";
import { FeaturedProperties } from "./FeaturedProperties";

gsap.registerPlugin(ScrollTrigger);

const HERO_IMAGE = "/landing/hero-villa.jpg";
const MANIFESTO_TEXTURE = "/landing/manifesto-interior.jpg";

const ROLE_PORTALS = [
  {
    key: "investor",
    badge: { vi: "NHÀ ĐẦU TƯ", en: "INVESTOR" },
    title: { vi: "Nhà đầu tư", en: "Investor" },
    italicSubtitle: { vi: "Đồng sở hữu & chuyển nhượng", en: "Co-own & trade" },
    summary: {
      vi: "Đăng ký tài khoản mới hoặc dùng tài khoản dùng thử, hoàn tất xác minh danh tính, mua cổ phần bất động sản đợt mở bán lần đầu và chuyển nhượng linh hoạt trên sàn.",
      en: "Create an account or explore with demo accounts, complete KYC verification, purchase primary real estate tokens, and trade securely on the marketplace.",
    },
    capabilities: {
      vi: [
        "Mở tài khoản nhanh, thông tin CCCD được mã hóa bảo mật riêng tư",
        "Mua cổ phần mở bán lần đầu & chuyển nhượng linh hoạt bằng USD",
        "Bảo vệ thanh toán 2 lớp bằng mã xác nhận 6 số kèm biên nhận",
        "Nhận cổ tức định kỳ bằng USD tự động theo tỷ lệ sở hữu",
      ],
      en: [
        "Quick investor onboarding with encrypted private identity protection",
        "Primary sales & secondary marketplace trading settled in USDC",
        "2-step 6-digit OTP payment verification with digital receipts",
        "Automatic pro-rata USDC dividend payouts to eligible holders",
      ],
    },
    ctaLabel: { vi: "Đăng ký nhà đầu tư", en: "Register Investor" },
    ctaHref: "/register",
    featured: false,
    icon: Wallet,
  },
  {
    key: "issuer",
    badge: { vi: "ĐƠN VỊ PHÁT HÀNH", en: "PROPERTY ISSUER" },
    title: { vi: "Đơn vị phát hành", en: "Property Issuer" },
    italicSubtitle: { vi: "Niêm yết dự án & chia cổ tức", en: "Launch & distribute" },
    summary: {
      vi: "Soạn bản nháp bất động sản, tải lên và xác thực hồ sơ pháp lý, phát hành cổ phần dự án, công bố định giá minh bạch và chi trả cổ tức tới các nhà đầu tư.",
      en: "Prepare property drafts, publish verified legal deeds, issue property tokens, update transparent valuations, and distribute USDC dividends.",
    },
    capabilities: {
      vi: [
        "Lưu bản nháp, tạo bộ hồ sơ pháp lý chuẩn và xem trang A4 trực tiếp",
        "Phát hành cổ phần bất động sản kèm xác thực tính toàn vẹn hồ sơ",
        "Mở bán đợt đầu và cập nhật lịch sử định giá tài sản minh bạch",
        "Xem trước danh sách cổ đông & phân phối cổ tức tự động bằng USD",
      ],
      en: [
        "Save drafts, generate legal deeds & preview A4 documents in-browser",
        "Issue property tokens backed by verified legal documentation",
        "Launch primary sales & publish transparent valuation history",
        "Preview eligible holders & distribute pro-rata USDC dividends",
      ],
    },
    ctaLabel: { vi: "Vào cổng phát hành", en: "Open Issuer Portal" },
    ctaHref: "/login",
    featured: true,
    icon: Building2,
  },
  {
    key: "governance",
    badge: { vi: "TUÂN THỦ & QUẢN TRỊ", en: "COMPLIANCE & ADMIN" },
    title: { vi: "Tuân thủ & Quản trị", en: "Compliance & Governance" },
    italicSubtitle: { vi: "Phân quyền độc lập, rõ ràng", en: "Independent oversight" },
    summary: {
      vi: "Phân tách rạch ròi giữa Quản trị hệ thống và Bộ phận tuân thủ: Bộ phận tuân thủ duyệt hồ sơ danh tính, thiết lập quy định đầu tư và giám sát rủi ro; Quản trị viên điều phối quyền hạn và vận hành chung.",
      en: "Clear separation between Admin and Compliance: Compliance reviews KYC, sets ownership caps, and monitors risk; Admin manages platform roles, pauses, and oversight.",
    },
    capabilities: {
      vi: [
        "Thẩm định danh tính, ghi nhận quốc tịch & xem CCCD có ghi nhật ký",
        "Thiết lập hạn mức nhà đầu tư nước ngoài 30%, số cổ đông & thời gian nắm giữ",
        "Tạm khóa tài khoản, giám sát giao dịch bất thường & thu hồi bắt buộc",
        "Kiểm tra đồng bộ dữ liệu, lịch sử hoạt động đầy đủ & xuất báo cáo",
      ],
      en: [
        "Approve KYC, set nationality status & audited identity viewing",
        "Configure 30% foreign ownership cap, holder limits & lockup periods",
        "Freeze accounts, review AML risk alerts & handle forced recovery",
        "Data sync checks, complete activity log & CSV report exports",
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
    ? ["Traditional", "property", "asks:", "Who", "can", "trust", "paper?"]
    : ["Bất", "động", "sản", "truyền", "thống", "hỏi:", "Ai", "đảm", "bảo", "niềm", "tin?"];
  const protocolWords = isEn ? ["We", "enforce", "it"] : ["Chúng", "tôi", "bảo", "vệ"];
  const emphasisWords = isEn ? ["in", "every", "trade."] : ["trong", "mọi", "giao", "dịch."];

  const statusTag = config
    ? isEn
      ? "System Online"
      : "Hệ thống đang hoạt động"
    : isEn
    ? "Checking Status"
    : "Đang kết nối hệ thống";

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
              <span>{statusTag}</span>
              <span className="text-[#F4F1EA]/35">•</span>
              <span className="text-[#D7BC8D]">
                {config?.ipfs
                  ? isEn
                    ? "Verified Legal Vault Active"
                    : "Kho hồ sơ pháp lý sẵn sàng"
                  : isEn
                  ? "Verified Legal Documentation"
                  : "Xác thực hồ sơ pháp lý"}
              </span>
            </div>

            <h1 className="hero-reveal text-[#F4F1EA]">
              <span className="block font-sans font-extrabold tracking-[-0.025em] text-4xl sm:text-5xl lg:text-[62px] leading-[1.22]">
                {isEn ? "Real Estate, made" : "Sở hữu Bất động sản,"}
              </span>
              <span className="block font-cormorant italic font-semibold tracking-[-0.015em] text-4xl sm:text-6xl lg:text-[72px] leading-[1.15] text-[#D7BC8D] mt-1.5 pb-1">
                {isEn ? "Transparent & Compliant." : "Minh bạch & Tuân thủ."}
              </span>
            </h1>

            <p className="hero-reveal text-sm sm:text-base text-[#F4F1EA]/80 max-w-2xl leading-relaxed font-normal">
              {isEn
                ? "A digital real estate investment platform with built-in KYC verification, 30% foreign ownership limits, verified legal deeds, direct USDC settlement, and automated dividend payouts."
                : "Nền tảng đầu tư và đồng sở hữu bất động sản số với quy trình xác minh danh tính chặt chẽ, kiểm soát hạn mức sở hữu nước ngoài 30%, hồ sơ pháp lý đối chiếu minh bạch và chi trả cổ tức tự động bằng USD."}
            </p>

            <div className="hero-reveal flex flex-wrap items-center gap-3.5 pt-2">
              {user ? (
                <>
                  <MagneticButton href="/dashboard" variant="bronze" size="lg">
                    <span>{isEn ? "Open Dashboard" : "Vào bảng điều khiển"}</span>
                    <ArrowUpRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                  <MagneticButton href="#instruments" variant="outline-light" size="lg">
                    <span>{isEn ? "Explore Highlights" : "Xem điểm nổi bật"}</span>
                    <ArrowRight className="w-4 h-4" strokeWidth={2} />
                  </MagneticButton>
                </>
              ) : (
                <>
                  <MagneticButton href="/login" variant="bronze" size="lg">
                    <span>{isEn ? "Sign In & Explore" : "Đăng nhập / Trải nghiệm"}</span>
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
                {isEn ? "Protection" : "Kiểm soát giao dịch"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                {isEn ? "Verified KYC Only" : "100% Đã xác minh"}
              </span>
            </div>
            <div>
              <span className="block text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]">
                {isEn ? "Foreign Cap" : "Trần nước ngoài"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                {isEn ? "30% Automatic Limit" : "Tự động giới hạn 30%"}
              </span>
            </div>
            <div>
              <span className="block text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]">
                {isEn ? "Settlement" : "Thanh toán"}
              </span>
              <span className="text-sm font-semibold text-[#F4F1EA] mt-0.5 block">
                {isEn ? "Direct USDC & OTP" : "USD & Xác thực 2 lớp"}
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
            <span>{isEn ? "Operating Principles" : "Nguyên tắc vận hành"}</span>
          </div>

          <div className="space-y-10">
            <p className="font-jakarta text-2xl sm:text-4xl lg:text-[42px] font-semibold tracking-tight text-[#F4F1EA]/45 leading-[1.4] flex flex-wrap gap-x-3.5 gap-y-3">
              {legacyWords.map((word, idx) => (
                <span key={`${langKey}-l-${idx}`} className="overflow-hidden inline-block py-2.5 -my-2.5 px-1.5 -mx-1.5">
                  <span className="manifesto-word inline-block">{word}</span>
                </span>
              ))}
            </p>

            <h2 className="leading-[1.3] flex flex-wrap items-baseline gap-x-4 gap-y-3.5">
              {protocolWords.map((word, idx) => (
                <span key={`${langKey}-p-${idx}`} className="overflow-hidden inline-block py-3 -my-3 px-1.5 -mx-1.5">
                  <span className="manifesto-word inline-block font-sans text-3xl sm:text-5xl lg:text-[56px] font-extrabold tracking-[-0.025em] text-[#F4F1EA]">
                    {word}
                  </span>
                </span>
              ))}
              {emphasisWords.map((word, idx) => (
                <span key={`${langKey}-e-${idx}`} className="overflow-hidden inline-block py-3 -my-3 px-3 -mx-3">
                  <span className="manifesto-word inline-block font-cormorant italic font-semibold text-4xl sm:text-5xl lg:text-[64px] text-[#D7BC8D] pr-1">
                    {word}
                  </span>
                </span>
              ))}
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 pt-8 border-t border-[#F4F1EA]/12 text-sm text-[#F4F1EA]/72">
            <p className="leading-relaxed">
              {isEn
                ? "Direct, simultaneous settlement: tokens remain safely in the seller's account until the instant payment completes, with compliance verified on every trade."
                : "Thanh toán trực tiếp đồng thời: cổ phần luôn nằm an toàn trong tài khoản người bán cho tới đúng thời điểm khớp lệnh, đảm bảo mọi giao dịch đều được kiểm tra tuân thủ."}
            </p>
            <p className="leading-relaxed">
              {isEn
                ? "Verified legal deeds: property records are stored securely and paired with an integrity fingerprint so investors can confirm authenticity anytime."
                : "Hồ sơ pháp lý minh bạch: giấy tờ bất động sản được lưu trữ an toàn kèm mã đối chiếu toàn vẹn, giúp nhà đầu tư kiểm tra bất cứ lúc nào."}
            </p>
            <p className="leading-relaxed">
              {isEn
                ? "Independent oversight & privacy: Admin and Compliance authorities are strictly separated, while citizen IDs stay privately encrypted."
                : "Phân quyền độc lập và bảo mật: tách bạch vai trò Quản trị và Tuân thủ, thông tin cá nhân CCCD luôn được mã hóa riêng tư."}
            </p>
          </div>
        </div>
      </section>

      <ProtocolStack />

      <FeaturedProperties />

      <section id="portals" className="portals-section relative py-24 sm:py-32 px-5 sm:px-8 max-w-7xl mx-auto">
        <div className="text-center max-w-2xl mx-auto mb-16 space-y-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
            {isEn ? "Access Portals" : "Phân hệ theo vai trò"}
          </span>
          <h2 className="font-sans text-3xl sm:text-5xl font-bold tracking-tight text-[#141413] leading-[1.3]">
            {isEn ? "Separated roles, " : "Phân quyền rạch ròi, "}
            <span className="font-cormorant italic font-semibold text-[#1B2A24] whitespace-nowrap">
              {isEn ? "unified experience." : "vận hành đồng bộ."}
            </span>
          </h2>
          <p className="text-sm text-[#141413]/65 leading-relaxed">
            {isEn
              ? "Try pre-configured demo accounts by role or register a new investor account in seconds."
              : "Chọn nhanh các tài khoản dùng thử theo vai trò hoặc tự đăng ký tài khoản nhà đầu tư mới chỉ trong vài bước."}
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
                      className={`shrink-0 whitespace-nowrap font-mono text-[10px] uppercase tracking-[0.18em] px-3 py-1 rounded-full font-semibold ${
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
                  B
                </span>
                <div>
                  <span className="font-jakarta font-bold text-base tracking-tight block">
                    {isEn ? "RWA Real Estate" : "Cổng Đầu Tư BĐS"}
                  </span>
                  <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A]">
                    {isEn ? "Digital Property Investment" : "Bất Động Sản Số"}
                  </span>
                </div>
              </div>
              <p className="text-xs text-[#F4F1EA]/60 max-w-sm leading-relaxed">
                {isEn
                  ? "A transparent digital real estate platform featuring verified ownership records, built-in compliance, and automated dividend payouts."
                  : "Nền tảng đầu tư và đồng sở hữu bất động sản minh bạch với hồ sơ pháp lý được xác thực, kiểm soát tuân thủ tự động và chi trả cổ tức rõ ràng."}
              </p>

              <div className="inline-flex items-center gap-2.5 rounded-full bg-[#1C1D1B] border border-[#F4F1EA]/10 px-4 py-2 font-mono text-[11px] text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>{statusTag}</span>
              </div>
            </div>

            <div className="md:col-span-3 space-y-3 text-xs">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A] block">
                {isEn ? "Quick Links" : "Điều hướng"}
              </span>
              <ul className="space-y-2.5 text-[#F4F1EA]/70">
                <li>
                  <Link href="/login" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Sign In / Demo Accounts" : "Đăng nhập / Tài khoản dùng thử"}
                  </Link>
                </li>
                <li>
                  <Link href="/register" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Investor Registration" : "Đăng ký nhà đầu tư"}
                  </Link>
                </li>
                <li>
                  <Link href="/dashboard" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Dashboard" : "Bảng điều khiển"}
                  </Link>
                </li>
                <li>
                  <a href="#properties" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Featured Properties" : "Dự án bất động sản"}
                  </a>
                </li>
                <li>
                  <a href="#instruments" className="hover:text-[#F4F1EA] transition-colors">
                    {isEn ? "Platform Highlights" : "Điểm nổi bật"}
                  </a>
                </li>
              </ul>
            </div>

            <div className="md:col-span-4 space-y-3 text-xs">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#B8844A] block">
                {isEn ? "Investor Safeguards" : "Cam kết minh bạch"}
              </span>
              <ul className="space-y-2.5 text-[#F4F1EA]/70">
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Identity Check: 100% KYC-verified participants" : "Xác minh danh tính: 100% tài khoản được thẩm định"}
                  </span>
                </li>
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Compliance: Automated 30% foreign ownership limit" : "Quy định đầu tư: Tự động kiểm soát trần nước ngoài 30%"}
                  </span>
                </li>
                <li>
                  <span className="text-[#F4F1EA]/85">
                    {isEn ? "Legal Proof: Verifiable digital deeds for every property" : "Hồ sơ pháp lý: Đối chiếu toàn vẹn trực tiếp từng dự án"}
                  </span>
                </li>
                <li>
                  <a href="#protocol" className="inline-flex items-center gap-1 hover:text-[#D7BC8D] transition-colors text-xs">
                    <span>{isEn ? "See how investing works" : "Xem quy trình đầu tư 3 bước"}</span>
                    <ArrowUpRight className="w-3.5 h-3.5" />
                  </a>
                </li>
              </ul>
            </div>
          </div>

          <div className="pt-8 border-t border-[#F4F1EA]/10 flex flex-col sm:flex-row items-center justify-between gap-3 text-[11px] text-[#F4F1EA]/45">
            <span>
              {isEn
                ? "RWA Real Estate — Simulation environment for demonstration and educational use."
                : "Cổng Đầu Tư BĐS — Phiên bản mô phỏng, dữ liệu và tiền giao dịch chỉ phục vụ mục đích trải nghiệm."}
            </span>
            <span>{isEn ? "Transparent · Compliant · Secure" : "Minh bạch · Tuân thủ · An toàn"}</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
