"use client";

import { useEffect } from "react";

/** The admin dashboard moved to /admin/ (so the three PWAs have non-overlapping scopes). Old links keep working. */
export default function Page() {
  useEffect(() => {
    window.location.replace(`/admin/${window.location.search}${window.location.hash}`);
  }, []);
  return null;
}
