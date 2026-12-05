import type { Metadata } from "next";

// Installable PWA #cn: own manifest (id/scope "/cn/"), icons and home-screen title.
export const metadata: Metadata = {
  title: "瑜伽垫自助清洁",
  description: "扫码使用瑜伽垫清洁机",
  manifest: "/cn.webmanifest",
  appleWebApp: { capable: true, title: "瑜伽垫清洁", statusBarStyle: "default" },
  icons: {
    icon: [{ url: "/icons/cn-icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/cn-apple-touch-icon.png", sizes: "180x180" }],
  },
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
