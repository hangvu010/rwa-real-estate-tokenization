import type { Metadata } from "next";
import { IBM_Plex_Sans, IBM_Plex_Sans_Condensed, JetBrains_Mono } from "next/font/google";
import { AuthProvider } from "@/lib/auth";
import { LanguageProvider } from "@/context/LanguageContext";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import "./globals.css";

const plex = IBM_Plex_Sans({
  subsets: ["latin", "vietnamese"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-ds-sans",
  display: "swap",
});

const plexCond = IBM_Plex_Sans_Condensed({
  subsets: ["latin", "vietnamese"],
  weight: ["500", "600", "700"],
  variable: "--font-ds-cond",
  display: "swap",
});

// Hashes, addresses and tx ids only.
const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin", "vietnamese"],
  weight: ["400", "500", "600"],
  variable: "--font-mono-code",
  display: "swap",
});

export const metadata: Metadata = {
  title: `${APP_NAME}, ${APP_TAGLINE.toLowerCase()}`,
  description:
    "Token hóa bất động sản trên mạng EVM có phép: hồ sơ pháp lý được thẩm định, chào bán có ký quỹ, danh tính ONCHAINID, cổ tức mUSDC.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="vi" suppressHydrationWarning className={`${plex.variable} ${plexCond.variable} ${jetbrainsMono.variable}`}>
      <body className="ds-root antialiased min-h-screen">
        <LanguageProvider>
          <AuthProvider>{children}</AuthProvider>
        </LanguageProvider>
      </body>
    </html>
  );
}
