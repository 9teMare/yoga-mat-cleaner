"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, wsUrl, type DeviceSnapshot } from "./api";

/** All devices + live WebSocket updates. `tick` bumps whenever history/events may have changed. */
export function useDevices() {
  const [devices, setDevices] = useState<Record<string, DeviceSnapshot>>({});
  const [order, setOrder] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [wsOk, setWsOk] = useState(false);
  const [tick, setTick] = useState(0);
  const reloading = useRef(false);
  const lastStatus = useRef<Record<string, string | undefined>>({});

  const reload = useCallback(async () => {
    if (reloading.current) return;
    reloading.current = true;
    try {
      const list = await api.devices();
      setDevices(Object.fromEntries(list.map((d) => [d.device_id, d])));
      setOrder(list.map((d) => d.device_id));
      setLoadError(null);
      setTick((t) => t + 1);
    } catch (e) {
      setLoadError((e as Error).message);
    } finally {
      reloading.current = false;
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  // Phones suspend background tabs: refresh whenever the app comes back to the foreground.
  useEffect(() => {
    const onVisible = () => document.visibilityState === "visible" && reload();
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [reload]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(wsUrl());
      ws.onopen = () => {
        setWsOk(true);
        reload();
      };
      ws.onclose = () => {
        setWsOk(false);
        if (!closed) timer = setTimeout(connect, 2000);
      };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as { type: string; device_id: string; data: any };
        let unknown = false;
        setDevices((prev) => {
          const d = prev[msg.device_id];
          if (!d) {
            unknown = true;
            return prev;
          }
          switch (msg.type) {
            case "state":
              return { ...prev, [msg.device_id]: { ...d, state: msg.data, online: true } };
            case "telemetry":
              return { ...prev, [msg.device_id]: { ...d, telemetry: msg.data, online: true } };
            case "availability":
              return { ...prev, [msg.device_id]: { ...d, online: msg.data.online, last_seen: Date.now() / 1000 } };
            default:
              return prev;
          }
        });
        if (unknown) reload();
        // refresh history/stats only when something changed (devices may heartbeat the same state every 2 s)
        let statusChanged = false;
        if (msg.type === "state") {
          statusChanged = lastStatus.current[msg.device_id] !== msg.data?.status;
          lastStatus.current[msg.device_id] = msg.data?.status;
        }
        if (msg.type === "event" || msg.type === "order" || (statusChanged && ["PREPARING", "RUNNING", "COMPLETED", "STOPPED", "ERROR", "IDLE"].includes(msg.data?.status))) {
          setTick((t) => t + 1);
        }
      };
    };
    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [reload]);

  return { devices, order, loaded, loadError, wsOk, tick, reload };
}

export type Route =
  | { name: "home" }
  | { name: "device"; id: string }
  | { name: "history"; id: string }
  | { name: "events"; id: string }
  | { name: "info"; id: string }
  | { name: "orders"; id: string }
  | { name: "mats"; id: string };

/** Tiny stack router wired to the browser history, so the Android back gesture works. */
export function useStackRouter() {
  const [stack, setStack] = useState<Route[]>([{ name: "home" }]);

  useEffect(() => {
    const onPop = () => setStack((s) => (s.length > 1 ? s.slice(0, -1) : s));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const push = useCallback((r: Route) => {
    window.history.pushState({ r }, "");
    setStack((s) => [...s, r]);
  }, []);

  const back = useCallback(() => window.history.back(), []);

  return { route: stack[stack.length - 1], depth: stack.length, push, back };
}
