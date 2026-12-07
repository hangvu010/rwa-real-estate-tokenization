import type { Metadata } from "next";
import { IBM_Plex_Sans, IBM_Plex_Sans_Condensed } from "next/font/google";
import { PreviewBar } from "./PreviewBar";
import "./ds.css";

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

export const metadata: Metadata = { title: "Xem trước hệ thiết kế | Sàn Địa Ốc Số" };

export default function DesignPreviewLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className={`ds-root ${plex.variable} ${plexCond.variable}`}>
      <PreviewBar />
      {children}
    </div>
  );
}
