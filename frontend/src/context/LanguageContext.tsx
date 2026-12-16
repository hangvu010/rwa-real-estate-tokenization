"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { AppLang, UI_STRINGS } from "@/i18n/translations";
import { APP_NAME } from "@/lib/brand";

export const LANG_STORAGE_KEY = "rwa_platform_lang";

export function getStoredLang(): AppLang {
  if (typeof window === "undefined") return "vi";
  try {
    return window.localStorage.getItem(LANG_STORAGE_KEY) === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

export type TranslateParams = Record<string, string | number>;

interface LanguageContextType {
  lang: AppLang;
  setLang: (next: AppLang) => void;
  toggleLang: () => void;
  t: (
    key: string,
    paramsOrFallback?: string | TranslateParams,
    fallback?: string
  ) => string;
}

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  // Always start with "vi" during SSR & initial hydration to avoid hydration mismatches,
  // then sync with localStorage on mount.
  const [lang, setLangState] = useState<AppLang>("vi");

  useEffect(() => {
    const saved = getStoredLang();
    if (saved !== "vi") {
      setLangState(saved);
    }
  }, []);

  const setLang = useCallback((next: AppLang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  }, []);

  const toggleLang = useCallback(() => {
    setLang(lang === "vi" ? "en" : "vi");
  }, [lang, setLang]);

  const t = useCallback(
    (
      key: string,
      paramsOrFallback?: string | TranslateParams,
      fallback?: string
    ): string => {
      const entry = UI_STRINGS[key];
      const isParams = typeof paramsOrFallback === "object" && paramsOrFallback !== null;
      const fb = isParams ? fallback : paramsOrFallback;
      let text = entry ? entry[lang] : (fb ?? key);
      if (isParams) {
        for (const [paramKey, paramValue] of Object.entries(paramsOrFallback)) {
          text = text.replace(new RegExp(`\\{${paramKey}\\}`, "g"), String(paramValue));
        }
      }
      return text;
    },
    [lang]
  );

  // Keep <html lang> and document.title in sync; all UI copy uses explicit t(key) lookups
  // (legacy MutationObserver DOM rewriter removed to prevent double-translation/stale text).
  useEffect(() => {
    if (typeof document === "undefined") return;
    document.documentElement.lang = lang;
    document.title =
      lang === "en"
        ? `${APP_NAME} — Real Estate Tokenization`
        : `${APP_NAME} — Token hóa Bất động sản`;
  }, [lang]);

  return (
    <LanguageContext.Provider value={{ lang, setLang, toggleLang, t }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage() {
  const ctx = useContext(LanguageContext);
  if (!ctx) {
    throw new Error("useLanguage must be used within a LanguageProvider");
  }
  return ctx;
}
