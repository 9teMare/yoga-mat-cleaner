import type { Metadata } from "next";

// Installable PWA #oversea: own manifest (id/scope "/oversea/"), icons and home-screen title.
export const metadata: Metadata = {
  title: "Mat Clean",
  description: "Scan, pay and clean your yoga mat",
  manifest: "/oversea.webmanifest",
  appleWebApp: { capable: true, title: "Mat Clean", statusBarStyle: "default" },
  icons: {
    icon: [{ url: "/icons/oversea-icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/oversea-apple-touch-icon.png", sizes: "180x180" }],
  },
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
