"use client";

import { useEffect, useState } from "react";
import { statsApi, type BizStats, type DeviceSnapshot } from "@/lib/api";
import { DEVICE_NAME, STATUS_LABEL, fmtSpan, isActive } from "@/lib/labels";
import DeviceArt from "./DeviceArt";

function statusLine(d: DeviceSnapshot): { text: string; tone: string } {
  if (!d.online) return { text: "离线", tone: "muted" };
  const s = d.state;
  if (!s) return { text: "在线", tone: "muted" };
  if (s.status === "ERROR") return { text: s.error_message || "设备故障", tone: "danger" };
  if (isActive(s.status)) return { text: `${STATUS_LABEL[s.status]} ${s.progress}%`, tone: "accent" };
  return { text: STATUS_LABEL[s.status], tone: "muted" };
}

const RANGES = [
  { key: "today", label: "今日" },
  { key: "week", label: "近 7 天" },
  { key: "total", label: "累计" },
] as const;

function StatsCard({ tick }: { tick: number }) {
  const [data, setData] = useState<{ payment_mode: string; today: BizStats; week: BizStats; total: BizStats } | null>(null);
  const [range, setRange] = useState<(typeof RANGES)[number]["key"]>("today");
  useEffect(() => {
    statsApi.get().then(setData).catch(() => {});
  }, [tick]);
  const s = data?.[range];
  return (
    <div className="card biz">
      <div className="biz-head">
        <span className="card-title" style={{ margin: 0 }}>经营统计</span>
        <div className="seg small">
          {RANGES.map((r) => (
            <button key={r.key} className={range === r.key ? "on" : ""} onClick={() => setRange(r.key)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>
      <div className="biz-main">
        <div className="biz-revenue">
          <span className="biz-label">收入{data?.payment_mode === "mock" && <em>模拟</em>}</span>
          <b>¥{s ? (s.revenue_cents / 100).toFixed(2) : "--"}</b>
          {s && Object.entries(s.revenue_by_currency ?? {})
            .filter(([c, v]) => c !== "CNY" && v > 0)
            .map(([c, v]) => (
              <span key={c} className="biz-fx">+ {c} {(v / 100).toFixed(2)}</span>
            ))}
        </div>
        <div className="biz-time">
          <span className="biz-label">清洁时长</span>
          <b>{s ? fmtSpan(s.cleaning_seconds) : "--"}</b>
        </div>
      </div>
      <div className="biz-grid four">
        <div><b>{s?.paid_orders ?? "-"}</b><span>付费订单</span></div>
        <div><b>{s?.studio_cleans ?? "-"}</b><span>门店买单</span></div>
        <div><b>{s?.completed ?? "-"}</b><span>完成清洁</span></div>
        <div><b>{s?.refunds ?? "-"}</b><span>退款</span></div>
      </div>
      {s && s.passes_sold > 0 && <div className="biz-note">含次卡 / 包月售出 {s.passes_sold} 份</div>}
      {s && s.studio_cleans > 0 && (
        <div className="biz-note">
          公用垫清洁 {s.studio_cleans} 次，按次应向门店收取 ¥{((s.studio_fee_by_currency?.CNY ?? 0) / 100).toFixed(2)}
          {Object.entries(s.studio_fee_by_currency ?? {}).filter(([c]) => c !== "CNY").map(([c, v]) => ` + ${c} ${(v / 100).toFixed(2)}`)}
        </div>
      )}
    </div>
  );
}

export default function HomePage({
  devices,
  order,
  loaded,
  loadError,
  wsOk,
  tick,
  onOpen,
}: {
  devices: Record<string, DeviceSnapshot>;
  order: string[];
  loaded: boolean;
  loadError: string | null;
  wsOk: boolean;
  tick: number;
  onOpen: (id: string) => void;
}) {
  const online = order.filter((id) => devices[id]?.online).length;
  const running = order.filter((id) => isActive(devices[id]?.state?.status)).length;

  return (
    <div className="page home">
      <header className="home-header">
        <div className="home-title">我的瑜伽馆</div>
        <div className="home-sub">
          {order.length} 台设备 · {online} 台在线{running ? ` · ${running} 台工作中` : ""}
        </div>
      </header>

      <StatsCard tick={tick} />

      {loadError && <div className="banner danger">无法连接服务器：{loadError}</div>}
      {!wsOk && loaded && !loadError && <div className="banner">实时连接已断开，正在重连…</div>}

      <div className="device-grid">
        {order.map((id) => {
          const d = devices[id];
          const line = statusLine(d);
          return (
            <button key={id} className={`device-tile ${d.online ? "" : "offline"}`} onClick={() => onOpen(id)}>
              <div className="tile-art">
                <DeviceArt size={96} active={d.online && d.state?.status === "RUNNING"} dim={!d.online} />
              </div>
              <div className="tile-name">{DEVICE_NAME}</div>
              <div className={`tile-status ${line.tone}`}>
                <span className={`dot ${d.online ? (line.tone === "danger" ? "danger" : "on") : ""}`} />
                {line.text}
              </div>
              <div className="tile-id">{id}</div>
            </button>
          );
        })}
      </div>

      {loaded && order.length === 0 && !loadError && <div className="empty">暂无设备，请检查后端 DEVICE_IDS 配置</div>}
      {!loaded && <div className="empty">加载中…</div>}
    </div>
  );
}
