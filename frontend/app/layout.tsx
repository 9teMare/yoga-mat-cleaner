import type { Metadata, Viewport } from "next";
import SWRegister from "./sw-register";
import "./globals.css";

// Shared defaults. Each installable app (/admin, /cn, /oversea) sets its own manifest, icons and title in its layout.
export const metadata: Metadata = {
  title: "瑜伽垫清洁",
  description: "瑜伽垫清洁机",
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f4f5f7" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        {children}
        <SWRegister />
      </body>
    </html>
  );
}
