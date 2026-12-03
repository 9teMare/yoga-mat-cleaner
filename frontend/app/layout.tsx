import type { Metadata, Viewport } from "next";
import SWRegister from "./sw-register";
import "./globals.css";

export const metadata: Metadata = {
  title: "瑜伽垫清洁",
  description: "瑜伽垫清洁机 远程控制",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "瑜伽垫清洁", statusBarStyle: "default" },
  icons: {
    icon: [{ url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }],
  },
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
