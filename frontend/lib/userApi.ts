"use client";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export interface Mode {
  mode: "QUICK" | "STANDARD" | "DEEP_CLEAN";
  label: string;
  seconds: number;
  price_cents: number;
}
export interface Order {
  id: string;
  device_id: string;
  mode: Mode["mode"];
  amount_cents: number;
  status: string;
  message: string | null;
  created_at: number;
  paid_at: number | null;
  rating?: number | null;
  summary?: {
    duration_seconds: number;
    my_completed: number;
    venue_name: string | null;
    venue_rank_today: number;
    claim: { text: string; source: string } | null;
  };
}
export interface Machine {
  device_id: string;
  online: boolean;
  status: string | null;
  progress: number;
  remaining_time: number;
  available: boolean;
  reason: string;
  my_order: Order | null;
  modes: Mode[];
  venue?: { id: string; name: string; address: string; score: number | null; stars: number | null; grade: string; venue_count: number } | null;
}

const TOKEN = "yoga_user_token";

function clientId(): string {
  let id = localStorage.getItem("yoga_client_id");
  if (!id) {
    id = "h5-" + Array.from(crypto.getRandomValues(new Uint8Array(10)), (b) => b.toString(16).padStart(2, "0")).join("");
    localStorage.setItem("yoga_client_id", id);
  }
  return id;
}

async function raw<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const r = await fetch(API_BASE + path, { ...init, headers });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`), { status: r.status });
  return body as T;
}

export const userApi = {
  loggedIn: () => !!localStorage.getItem(TOKEN),
  logout: () => localStorage.removeItem(TOKEN),
  async login(): Promise<void> {
    // H5 has no wx.login; the mini program uses real WeChat login. Here: simulated, stable per browser.
    const r = await raw<{ token: string }>("/api/u/login/mock", { method: "POST", body: JSON.stringify({ client_id: clientId() }) });
    localStorage.setItem(TOKEN, r.token);
  },
  async call<T>(path: string, init: RequestInit = {}): Promise<T> {
    try {
      return await raw<T>(path, init, localStorage.getItem(TOKEN));
    } catch (e) {
      if ((e as { status?: number }).status === 401 && localStorage.getItem(TOKEN)) {
        await userApi.login();
        return raw<T>(path, init, localStorage.getItem(TOKEN));
      }
      throw e;
    }
  },
  machine: (id: string) => userApi.call<Machine>(`/api/u/machines/${id}`),
  createOrder: (device_id: string, mode: string) => userApi.call<Order>("/api/u/orders", { method: "POST", body: JSON.stringify({ device_id, mode }) }),
  pay: (id: string) => userApi.call<Order>(`/api/u/orders/${id}/mock-pay`, { method: "POST" }),
  cancel: (id: string) => userApi.call<Order>(`/api/u/orders/${id}/cancel`, { method: "POST" }),
  order: (id: string) => userApi.call<Order & { machine: Machine }>(`/api/u/orders/${id}`),
  orders: () => userApi.call<Order[]>("/api/u/orders"),
};

export const money = (c: number) => `¥${(c / 100).toFixed(2)}`;
export const ORDER_LABEL: Record<string, string> = {
  CREATED: "待支付", PAID: "已支付，启动中", RUNNING: "清洁中", COMPLETED: "已完成", STOPPED: "已停止",
  INTERRUPTED: "已中断", START_FAILED: "启动失败", REFUNDED: "已退款", EXPIRED: "已超时", CANCELLED: "已取消",
};
export const FINAL = ["COMPLETED", "STOPPED", "INTERRUPTED", "START_FAILED", "REFUNDED", "EXPIRED", "CANCELLED"];

// ---------------- venues ----------------
export interface VenueSummary {
  id: string;
  name: string;
  type: string;
  address: string;
  lat: number;
  lng: number;
  hours: string;
  demo: boolean;
  distance_km: number | null;
  machines: number;
  online: number;
  available: number;
  last_cleaned_at: number | null;
  rating_avg: number | null;
  rating_count: number;
  completed_7d: number;
  score: number | null;
  stars: number | null;
  grade: string;
}
export interface VenueDetail extends VenueSummary {
  score_breakdown: { key: string; label: string; weight: number; value: number | null }[];
  completion_rate: number | null;
  devices?: { device_id: string; online: boolean; status: string | null; remaining_time: number; available: boolean }[];
}

const qs = (p?: { lat: number; lng: number } | null) => (p ? `?lat=${p.lat.toFixed(6)}&lng=${p.lng.toFixed(6)}` : "");

export const venueApi = {
  nearby: (p?: { lat: number; lng: number } | null) =>
    raw<{ located: boolean; center: { lat: number; lng: number }; venues: VenueSummary[] }>(`/api/u/venues${qs(p)}`),
  detail: (id: string, p?: { lat: number; lng: number } | null) => raw<VenueDetail>(`/api/u/venues/${id}${qs(p)}`),
  rate: (orderId: string, stars: number, comment?: string) =>
    userApi.call<Order>(`/api/u/orders/${orderId}/rating`, { method: "POST", body: JSON.stringify({ stars, comment }) }),
};

export function ago(ts: number | null): string {
  if (!ts) return "暂无记录";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return `${Math.floor(s / 86400)} 天前`;
}
