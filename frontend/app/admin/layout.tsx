import type { Metadata } from "next";

// Installable PWA #admin: own manifest (id/scope "/admin/"), icons and home-screen title.
export const metadata: Metadata = {
  title: "瑜伽馆管理",
  description: "瑜伽垫清洁机 管理端",
  manifest: "/admin.webmanifest",
  appleWebApp: { capable: true, title: "瑜伽馆管理", statusBarStyle: "default" },
  icons: {
    icon: [{ url: "/icons/admin-icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/admin-apple-touch-icon.png", sizes: "180x180" }],
  },
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
