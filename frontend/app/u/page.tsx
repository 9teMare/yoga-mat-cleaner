"use client";

import { useEffect } from "react";

/** Legacy path: machine stickers printed with /u/?d=... keep working -> /cn/?d=... */
export default function Page() {
  useEffect(() => {
    window.location.replace(`/cn/${window.location.search}`);
  }, []);
  return null;
}
