"use client";

import { useEffect } from "react";

/** Service workers only run in a secure context (HTTPS or localhost). On plain http://IP it is skipped. */
export default function SWRegister() {
  useEffect(() => {
    if ("serviceWorker" in navigator && window.isSecureContext) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }, []);
  return null;
}
