"use client";

import type { DeviceSnapshot } from "@/lib/api";
import { DEVICE_NAME, STATUS_LABEL, isActive } from "@/lib/labels";
import DeviceArt from "./DeviceArt";

function statusLine(d: DeviceSnapshot): { text: string; tone: string } {
  if (!d.online) return { text: "离线", tone: "muted" };
  const s = d.state;
  if (!s) return { text: "在线", tone: "muted" };
  if (s.status === "ERROR") return { text: s.error_message || "设备故障", tone: "danger" };
  if (isActive(s.status)) return { text: `${STATUS_LABEL[s.status]} ${s.progress}%`, tone: "accent" };
  return { text: STATUS_LABEL[s.status], tone: "muted" };
}

export default function HomePage({
  devices,
  order,
  loaded,
  loadError,
  wsOk,
  onOpen,
}: {
  devices: Record<string, DeviceSnapshot>;
  order: string[];
  loaded: boolean;
  loadError: string | null;
  wsOk: boolean;
  onOpen: (id: string) => void;
}) {
  const online = order.filter((id) => devices[id]?.online).length;
  const running = order.filter((id) => isActive(devices[id]?.state?.status)).length;

  return (
    <div className="page home">
      <header className="home-header">
        <div className="home-title">我的家</div>
        <div className="home-sub">
          {order.length} 台设备 · {online} 台在线{running ? ` · ${running} 台工作中` : ""}
        </div>
      </header>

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
