// Types mirror backend/app/models/schemas.py

export type Status = "IDLE" | "PREPARING" | "RUNNING" | "PAUSED" | "COMPLETED" | "STOPPED" | "ERROR";
export type Mode = "QUICK" | "STANDARD" | "DEEP_CLEAN";
export type Action = "START" | "STOP" | "PAUSE" | "RESUME" | "SET_MODE" | "GET_STATUS";

export interface DeviceState {
  status: Status;
  mode: Mode | null;
  progress: number;
  remaining_time: number;
  error_code: number;
  error_message?: string;
  simulated: boolean;
  timestamp: number;
}

export interface Telemetry {
  sensors: Record<string, number | boolean | string>;
  simulated_sensors: string[];
  received_at?: number;
}

export interface DeviceSnapshot {
  device_id: string;
  online: boolean;
  last_seen: number | null;
  state: DeviceState | null;
  telemetry: Telemetry | null;
}

export interface Session {
  id: number;
  mode: string | null;
  started_at: number;
  ended_at: number | null;
  result: string | null;
  final_progress: number | null;
  error_code: number | null;
}

export interface DeviceEvent {
  id: number;
  event: string;
  message: string;
  received_at: number;
}

export interface CommandResult {
  command_id: string;
  result: "ACCEPTED" | "REJECTED" | "FAILED" | "TIMEOUT";
  message: string;
}

export const ALLOWED: Record<Status, Action[]> = {
  IDLE: ["START", "STOP", "SET_MODE", "GET_STATUS"],
  PREPARING: ["STOP", "GET_STATUS"],
  RUNNING: ["STOP", "PAUSE", "GET_STATUS"],
  PAUSED: ["STOP", "RESUME", "GET_STATUS"],
  COMPLETED: ["START", "STOP", "SET_MODE", "GET_STATUS"],
  STOPPED: ["START", "STOP", "SET_MODE", "GET_STATUS"],
  ERROR: ["STOP", "GET_STATUS"],
};

// Empty = same origin (production: FastAPI serves the exported dashboard).
const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export function wsUrl(): string {
  const base = API_BASE || window.location.origin;
  return base.replace(/^http/, "ws") + "/ws";
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API_BASE + path, { ...init, headers: { "Content-Type": "application/json" } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    throw new Error(`${r.status}: ${detail}`);
  }
  return body as T;
}

export const api = {
  devices: () => req<DeviceSnapshot[]>("/api/devices"),
  device: (id: string) => req<DeviceSnapshot>(`/api/devices/${id}`),
  history: (id: string, limit = 20) => req<Session[]>(`/api/devices/${id}/history?limit=${limit}`),
  events: (id: string, limit = 20) => req<DeviceEvent[]>(`/api/devices/${id}/events?limit=${limit}`),
  command: (id: string, action: Action, parameters: Record<string, unknown> = {}) =>
    req<CommandResult>(`/api/devices/${id}/commands`, { method: "POST", body: JSON.stringify({ action, parameters }) }),
};

// ---------------- voice assistant ----------------
export interface VoiceAction {
  tool: string;
  args: Record<string, unknown>;
  is_error: boolean;
  result: any;
}
export interface VoiceReply {
  transcript: string;
  reply: string;
  actions: VoiceAction[];
  audio: { mime: string; data: string } | null;
  tts_error?: string | null;
  timings: Record<string, number>;
}

export const voiceApi = {
  status: () => req<{ enabled: boolean; voice: string; chat_model: string }>("/api/voice/status"),
  chat: async (input: { audio?: Blob; text?: string; history: { role: string; content: string }[]; deviceId?: string }): Promise<VoiceReply> => {
    const fd = new FormData();
    if (input.audio) fd.append("audio", input.audio, "speech.wav");
    if (input.text) fd.append("text", input.text);
    fd.append("history", JSON.stringify(input.history));
    if (input.deviceId) fd.append("device_id", input.deviceId);
    const r = await fetch(API_BASE + "/api/voice/chat", { method: "POST", body: fd });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`);
    return body as VoiceReply;
  },
};

export type VoiceEvent =
  | { type: "transcript"; text: string }
  | { type: "reply_delta"; text: string }
  | { type: "reply"; text: string; actions: VoiceAction[] }
  | { type: "audio"; data: string }
  | { type: "tts_error"; message: string }
  | { type: "error"; stage: string; message: string }
  | { type: "done"; timings: Record<string, number> };

/** Streams /api/voice/stream (NDJSON): onEvent fires for each stage as soon as the server finishes it. */
export async function voiceStream(
  input: { audio?: Blob; text?: string; history: { role: string; content: string }[]; deviceId?: string },
  onEvent: (e: VoiceEvent) => void,
): Promise<void> {
  const fd = new FormData();
  if (input.audio) fd.append("audio", input.audio, "speech.wav");
  if (input.text) fd.append("text", input.text);
  fd.append("history", JSON.stringify(input.history));
  if (input.deviceId) fd.append("device_id", input.deviceId);
  const r = await fetch(API_BASE + "/api/voice/stream", { method: "POST", body: fd });
  if (!r.ok || !r.body) {
    const body = await r.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) onEvent(JSON.parse(line) as VoiceEvent);
    }
  }
  if (buf.trim()) onEvent(JSON.parse(buf) as VoiceEvent);
}

export interface BizStats {
  revenue_cents: number; // CNY
  revenue_by_currency: Record<string, number>;
  studio_cleans: number;
  passes_sold: number;
  studio_fee_by_currency: Record<string, number>;
  paid_orders: number;
  refunds: number;
  cleanings: number;
  completed: number;
  cleaning_seconds: number;
}
export const statsApi = {
  get: () => req<{ payment_mode: string; today: BizStats; week: BizStats; total: BizStats }>("/api/stats"),
};
