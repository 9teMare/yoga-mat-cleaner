import type { Mode, Status } from "./api";

export const DEVICE_NAME = "瑜伽垫清洁机";

export const STATUS_LABEL: Record<Status, string> = {
  IDLE: "待机中",
  PREPARING: "准备中",
  RUNNING: "清洁中",
  PAUSED: "已暂停",
  COMPLETED: "清洁完成",
  STOPPED: "已停止",
  ERROR: "设备故障",
};

export const MODES: { key: Mode; label: string; desc: string }[] = [
  { key: "QUICK", label: "快速", desc: "约 10 秒" },
  { key: "STANDARD", label: "标准", desc: "约 20 秒" },
  { key: "DEEP_CLEAN", label: "深度", desc: "约 30 秒" },
];
export const MODE_LABEL: Record<string, string> = { QUICK: "快速模式", STANDARD: "标准模式", DEEP_CLEAN: "深度清洁" };

export const RESULT_LABEL: Record<string, string> = {
  COMPLETED: "已完成",
  STOPPED: "手动停止",
  ERROR: "故障中断",
  INTERRUPTED: "异常中断",
};

export const EVENT_LABEL: Record<string, string> = {
  BOOT: "设备启动",
  CLEANING_STARTED: "开始清洁",
  CLEANING_COMPLETED: "清洁完成",
  CLEANING_STOPPED: "清洁停止",
  EMERGENCY_STOP: "急停按下",
  ERROR: "设备故障",
  WARNING: "警告",
};

export const ACTION_LABEL: Record<string, string> = {
  START: "开始清洁",
  STOP: "停止",
  PAUSE: "暂停",
  RESUME: "继续",
  SET_MODE: "设置模式",
  GET_STATUS: "刷新状态",
};

export const ACK_LABEL: Record<string, string> = {
  ACCEPTED: "已执行",
  REJECTED: "设备拒绝",
  FAILED: "执行失败",
  TIMEOUT: "设备无响应",
};

export const isActive = (s?: Status) => s === "PREPARING" || s === "RUNNING" || s === "PAUSED";

export const fmtDuration = (sec: number) => {
  const s = Math.max(0, Math.round(sec));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};

/** short durations: "25 秒" / "3 分 05 秒" */
export const fmtSpan = (sec: number) => {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s} 秒`;
  if (s < 3600) return `${Math.floor(s / 60)} 分 ${String(s % 60).padStart(2, "0")} 秒`;
  return `${Math.floor(s / 3600)} 小时 ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")} 分`;
};

export const fmtClock = (ts: number | null | undefined) =>
  ts ? new Date(ts * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false }) : "--";

export const fmtDate = (ts: number) => {
  const d = new Date(ts * 1000);
  const today = new Date();
  const y = new Date();
  y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "今天";
  if (d.toDateString() === y.toDateString()) return "昨天";
  return `${d.getMonth() + 1}月${d.getDate()}日`;
};

export const fmtAgo = (ts: number | null | undefined) => {
  if (!ts) return "未知";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return `${fmtDate(ts)} ${fmtClock(ts)}`;
};
