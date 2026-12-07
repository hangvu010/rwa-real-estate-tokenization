"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import { MagneticButton } from "./MagneticButton";
import { APP_NAME } from "@/lib/brand";

export function LandingNavbar() {
  const { user } = useAuth();
  const { lang, setLang } = useLanguage();
  const [scrolled, setScrolled] = useState(false);

  const isEn = lang === "en";

  useEffect(() => {
    const onScroll = () => {
      setScrolled(window.scrollY > 56);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header className="fixed top-5 inset-x-0 z-40 px-4 pointer-events-none" data-no-i18n="true">
      <nav
        aria-label={isEn ? "Primary Landing Navigation" : "Điều hướng chính"}
        className={`pointer-events-auto mx-auto max-w-5xl rounded-full px-4 sm:px-6 py-2.5 flex items-center justify-between gap-3 transition-all duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          scrolled
            ? "bg-[#EEF1F4]/88 backdrop-blur-xl text-[#142030] border border-[#142030]/15 shadow-[0_14px_40px_-14px_rgba(20, 32, 48,0.22)]"
            : "bg-[#142030]/35 backdrop-blur-md text-[#EEF1F4] border border-[#EEF1F4]/15"
        }`}
      >
        <Link href="/" className="flex items-center gap-2.5 group shrink-0">
          <span
            className={`w-8 h-8 rounded-full flex items-center justify-center font-cormorant font-bold text-base transition-colors ${
              scrolled
                ? "bg-[#142030] text-[#EEF1F4]"
                : "bg-[#EEF1F4] text-[#142030]"
            }`}
          >
            R
          </span>
          <div className="leading-none">
            <span className="font-jakarta font-bold text-sm tracking-tight block">
              {APP_NAME}
            </span>
            <span
              className={` text-[9.5px] block mt-0.5 ${
                scrolled ? "text-[#142030]/60" : "text-[#EEF1F4]/65"
              }`}
            >
              ERC-3643-Style · EVM
            </span>
          </div>
        </Link>

        <div className="hidden md:flex items-center gap-6 text-xs font-jakarta font-medium tracking-wide">
          <a
            href="#instruments"
            className={`transition-colors ${
              scrolled ? "text-[#142030]/80 hover:text-[#142030]" : "text-[#EEF1F4]/80 hover:text-white"
            }`}
          >
            {isEn ? "Architecture" : "Kiến trúc lõi"}
          </a>
          <a
            href="#protocol"
            className={`transition-colors ${
              scrolled ? "text-[#142030]/80 hover:text-[#142030]" : "text-[#EEF1F4]/80 hover:text-white"
            }`}
          >
            {isEn ? "Compliance" : "Quy trình tuân thủ"}
          </a>
          <a
            href="#portals"
            className={`transition-colors ${
              scrolled ? "text-[#142030]/80 hover:text-[#142030]" : "text-[#EEF1F4]/80 hover:text-white"
            }`}
          >
            {isEn ? "Roles" : "Vai trò"}
          </a>
          <Link
            href="/register"
            className={`transition-colors ${
              scrolled ? "text-[#142030]/80 hover:text-[#142030]" : "text-[#EEF1F4]/80 hover:text-white"
            }`}
          >
            {isEn ? "Register" : "Đăng ký NĐT"}
          </Link>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          <div
            className={`inline-flex items-center rounded-full p-0.5 text-[10.5px] font-mono font-semibold border transition-colors ${
              scrolled
                ? "bg-[#142030]/8 border-[#142030]/15"
                : "bg-[#EEF1F4]/12 border-[#EEF1F4]/20"
            }`}
          >
            <button
              type="button"
              onClick={() => setLang("vi")}
              className={`px-2 py-1 rounded-full transition-colors cursor-pointer ${
                lang === "vi"
                  ? scrolled
                    ? "bg-[#142030] text-[#EEF1F4]"
                    : "bg-[#EEF1F4] text-[#142030]"
                  : scrolled
                  ? "text-[#142030]/65 hover:text-[#142030]"
                  : "text-[#EEF1F4]/70 hover:text-white"
              }`}
            >
              VI
            </button>
            <button
              type="button"
              onClick={() => setLang("en")}
              className={`px-2 py-1 rounded-full transition-colors cursor-pointer ${
                lang === "en"
                  ? scrolled
                    ? "bg-[#142030] text-[#EEF1F4]"
                    : "bg-[#EEF1F4] text-[#142030]"
                  : scrolled
                  ? "text-[#142030]/65 hover:text-[#142030]"
                  : "text-[#EEF1F4]/70 hover:text-white"
              }`}
            >
              EN
            </button>
          </div>

          <MagneticButton
            href={user ? "/dashboard" : "/login"}
            variant={scrolled ? "estate" : "bronze"}
            size="sm"
          >
            <span>
              {user
                ? isEn
                  ? "Open Dashboard"
                  : "Vào bảng điều khiển"
                : isEn
                ? "Sign In"
                : "Đăng nhập"}
            </span>
            <ArrowUpRight className="w-3.5 h-3.5" strokeWidth={2} />
          </MagneticButton>
        </div>
      </nav>
    </header>
  );
}
