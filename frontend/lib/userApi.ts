"use client";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export type Region = "cn" | "oversea";

export interface Mode {
  mode: "QUICK" | "STANDARD" | "DEEP_CLEAN";
  label: string;
  label_en: string;
  seconds: number;
  price_cents: number;
  your_price_cents: number;
  currency: string;
}
export interface Order {
  id: string;
  device_id: string;
  mode: Mode["mode"];
  amount_cents: number;
  list_amount_cents: number;
  currency: string;
  region: Region | null;
  status: string;
  message: string | null;
  created_at: number;
  paid_at: number | null;
  rating?: number | null;
  billed_to?: "user" | "venue" | "pass";
  pay_channel?: string | null;
  mat_tag?: string | null;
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
  reason_code: "" | "offline" | "in_use" | "fault" | "working";
  my_order: Order | null;
  modes: Mode[];
  currency: string;
  is_member: boolean;
  wallet: Wallet;
  products: PassProduct[];
  venue?: {
    id: string; name: string; name_en: string; address: string; score: number | null; stars: number | null;
    grade: string; grade_key: string; venue_count: number;
  } | null;
}
export interface Wallet {
  credits_left: number;
  monthly_until: number | null;
}
export interface PassProduct {
  product: "pack5" | "pack10" | "monthly";
  credits: number | null;
  days: number | null;
  price_cents: number;
  per_clean_cents: number | null;
  currency: string;
}
export interface SessionUser {
  id: number;
  provider: string;
  nickname: string;
  is_member: boolean;
}

// Each region (/cn, /oversea) keeps its own session: signing in on one must not sign you in on the other
// (in production they would be separate deployments/domains anyway).
let REGION: Region = "cn";
const k = (name: string) => `yoga_${REGION}_${name}`;
let TOKEN = k("token");
let USER = k("user");

function setRegion(region: Region) {
  REGION = region;
  TOKEN = k("token");
  USER = k("user");
  // one-time migration: sessions saved before per-region storage belong to /cn
  if (region === "cn" && !localStorage.getItem(TOKEN)) {
    for (const [oldKey, name] of [["yoga_user_token", "token"], ["yoga_user", "user"], ["yoga_client_id", "client_id"]]) {
      const v = localStorage.getItem(oldKey);
      if (v) localStorage.setItem(k(name), v);
      localStorage.removeItem(oldKey);
    }
  }
}

function clientId(): string {
  let id = localStorage.getItem(k("client_id"));
  if (!id) {
    id = `h5-${REGION}-` + Array.from(crypto.getRandomValues(new Uint8Array(10)), (b) => b.toString(16).padStart(2, "0")).join("");
    localStorage.setItem(k("client_id"), id);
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

function save(r: { token: string; user: SessionUser }) {
  localStorage.setItem(TOKEN, r.token);
  localStorage.setItem(USER, JSON.stringify(r.user));
}

export const userApi = {
  setRegion,
  user(): SessionUser | null {
    try {
      return JSON.parse(localStorage.getItem(USER) || "null");
    } catch {
      return null;
    }
  },
  /** No sign-in screen: an anonymous guest session is created on first use (pays list price). */
  async ensureSession(): Promise<SessionUser> {
    const u = userApi.user();
    if (localStorage.getItem(TOKEN) && u) return u;
    const r = await raw<{ token: string; user: SessionUser }>("/api/u/login/guest", { method: "POST", body: JSON.stringify({ client_id: clientId() }) });
    save(r);
    return r.user;
  },
  /** Simulated member sign-in; the guest's orders on this phone are merged into the member account. */
  async memberLogin(provider: "wechat" | "apple" | "google" | "email", nickname?: string, email?: string): Promise<{ user: SessionUser; merged_orders: number }> {
    const r = await raw<{ token: string; user: SessionUser; merged_orders: number }>(
      "/api/u/login/mock",
      { method: "POST", body: JSON.stringify({ client_id: clientId(), provider, nickname: nickname?.slice(0, 32), email }) },
      localStorage.getItem(TOKEN),
    );
    save(r);
    return r;
  },
  async logout(): Promise<void> {
    localStorage.removeItem(TOKEN);
    localStorage.removeItem(USER);
    await userApi.ensureSession();
  },
  async call<T>(path: string, init: RequestInit = {}): Promise<T> {
    await userApi.ensureSession();
    try {
      return await raw<T>(path, init, localStorage.getItem(TOKEN));
    } catch (e) {
      if ((e as { status?: number }).status === 401) {
        localStorage.removeItem(TOKEN); // expired -> new guest session
        await userApi.ensureSession();
        return raw<T>(path, init, localStorage.getItem(TOKEN));
      }
      throw e;
    }
  },
  machine: (id: string, region: Region) => userApi.call<Machine>(`/api/u/machines/${id}?region=${region}`),
  createOrder: (device_id: string, mode: string, region: Region) =>
    userApi.call<Order>("/api/u/orders", { method: "POST", body: JSON.stringify({ device_id, mode, region }) }),
  pay: (id: string) => userApi.call<Order>(`/api/u/orders/${id}/mock-pay`, { method: "POST" }),
  cancel: (id: string) => userApi.call<Order>(`/api/u/orders/${id}/cancel`, { method: "POST" }),
  order: (id: string) => userApi.call<Order & { machine: Machine }>(`/api/u/orders/${id}`),
  orders: () => userApi.call<Order[]>("/api/u/orders"),
};

export function money(cents: number, currency = "CNY"): string {
  const v = cents / 100;
  if (currency === "CNY") return `¥${v.toFixed(2)}`;
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(v);
  } catch {
    return `${currency} ${v.toFixed(2)}`;
  }
}
export const FINAL = ["COMPLETED", "STOPPED", "INTERRUPTED", "START_FAILED", "REFUNDED", "EXPIRED", "CANCELLED"];

// ---------------- venues ----------------
export interface VenueSummary {
  id: string;
  name: string;
  name_en: string;
  type: string;
  type_en: string;
  address: string;
  address_en: string;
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
  grade_key: string;
}
export interface VenueDetail extends VenueSummary {
  studio_mats?: { count: number; cleaned_today: number; last_cleaned_at: number | null };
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


// ---------------- NFC studio mats ----------------
export interface MatDetection {
  tag: string | null;
  kind: "studio" | "foreign" | "personal";
  label: string | null;
  venue_name: string | null;
  venue_name_en: string | null;
  at: number;
  expires_in?: number;
}
export const matApi = {
  current: (deviceId: string) =>
    raw<{ detection: MatDetection | null; simulate: boolean; studio_mats?: { tag: string; label: string }[] }>(`/api/u/machines/${deviceId}/mat`),
  simulate: (deviceId: string, tag: string | null) =>
    raw<MatDetection>(`/api/u/machines/${deviceId}/simulate-mat`, { method: "POST", body: JSON.stringify({ tag }) }),
};

// ---------------- prepaid passes ----------------
export const passApi = {
  get: (region: Region) => userApi.call<{ products: PassProduct[]; wallet: Wallet; is_member: boolean }>(`/api/u/passes?region=${region}`),
  buy: (product: PassProduct["product"], region: Region) =>
    userApi.call<{ wallet: Wallet }>("/api/u/passes", { method: "POST", body: JSON.stringify({ product, region }) }),
};
