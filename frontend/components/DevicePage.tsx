"use client";

import { useEffect, useState } from "react";
import { ALLOWED, api, type Action, type DeviceSnapshot, type Mode, type Status } from "@/lib/api";
import { ACK_LABEL, ACTION_LABEL, DEVICE_NAME, MODES, MODE_LABEL, STATUS_LABEL, fmtAgo, fmtDuration, isActive } from "@/lib/labels";
import DeviceArt from "./DeviceArt";
import {
  IconAlert,
  IconBolt,
  IconClock,
  IconDrop,
  IconFan,
  IconInfo,
  IconLeaf,
  IconList,
  IconMore,
  IconPause,
  IconPlay,
  IconRefresh,
  IconSparkle,
  IconStop,
  IconThermo,
  IconWifi,
  IconWrench,
} from "./icons";
import { Card, ListRow, NavBar, Ring, Sheet } from "./ui";

const MODE_ICON: Record<Mode, React.ReactNode> = {
  QUICK: <IconBolt />,
  STANDARD: <IconLeaf />,
  DEEP_CLEAN: <IconSparkle />,
};

const SUBTITLE: Partial<Record<Status, string>> = {
  IDLE: "选择模式后开始清洁",
  PREPARING: "正在预喷水，即将开始",
  COMPLETED: "瑜伽垫已清洁完毕",
  STOPPED: "清洁已中止",
};

export default function DevicePage({
  device,
  onBack,
  onOpen,
  toast,
}: {
  device: DeviceSnapshot;
  onBack: () => void;
  onOpen: (page: "history" | "events" | "info" | "orders" | "mats") => void;
  toast: (text: string) => void;
}) {
  const state = device.state;
  const status: Status = state?.status ?? "IDLE";
  const online = device.online;
  const active = isActive(status);
  const [mode, setMode] = useState<Mode>(state?.mode ?? "STANDARD");
  const [busy, setBusy] = useState<Action | null>(null);
  const [confirmStop, setConfirmStop] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);

  // follow the device's mode while it is running
  useEffect(() => {
    if (state?.mode && active) setMode(state.mode);
  }, [state?.mode, active]);

  const can = (a: Action) => online && !busy && (!state || ALLOWED[status].includes(a));

  const send = async (action: Action, parameters: Record<string, unknown> = {}) => {
    setBusy(action);
    try {
      const r = await api.command(device.device_id, action, parameters);
      if (r.result !== "ACCEPTED") toast(`${ACTION_LABEL[action]}：${ACK_LABEL[r.result] ?? r.result}${r.message ? `（${r.message}）` : ""}`);
      else if (action === "GET_STATUS") toast("状态已刷新");
    } catch (e) {
      const msg = (e as Error).message.replace(/^\d+: /, "");
      toast(`${ACTION_LABEL[action]}失败：${msg}`);
    } finally {
      setBusy(null);
    }
  };

  // primary button depends on state
  let primary: { label: string; icon: React.ReactNode; action: Action; params?: Record<string, unknown> } | null = null;
  if (status === "RUNNING") primary = { label: "暂停", icon: <IconPause size={26} />, action: "PAUSE" };
  else if (status === "PAUSED") primary = { label: "继续", icon: <IconPlay size={26} />, action: "RESUME" };
  else if (status === "ERROR") primary = { label: "清除故障", icon: <IconWrench size={26} />, action: "STOP" };
  else if (status !== "PREPARING") primary = { label: "开始", icon: <IconPlay size={26} />, action: "START", params: { mode } };

  const tone = !online ? "offline" : status === "ERROR" ? "error" : active ? "active" : status === "COMPLETED" ? "done" : "idle";
  const sensors = device.telemetry?.sensors ?? {};
  const simSensors = new Set(device.telemetry?.simulated_sensors ?? []);

  const sensorTiles: { key: string; icon: React.ReactNode; label: string; value: string }[] = [];
  if (typeof sensors.water_level === "number") sensorTiles.push({ key: "water_level", icon: <IconDrop />, label: "水位", value: `${sensors.water_level}%` });
  if (typeof sensors.temperature === "number") sensorTiles.push({ key: "temperature", icon: <IconThermo />, label: "温度", value: `${sensors.temperature}°C` });
  if (typeof sensors.motor_running === "boolean") sensorTiles.push({ key: "motor_running", icon: <IconFan />, label: "电机", value: sensors.motor_running ? "运行" : "停止" });
  if (typeof sensors.rssi === "number") sensorTiles.push({ key: "rssi", icon: <IconWifi />, label: "信号", value: `${sensors.rssi}dBm` });

  return (
    <div className={`page device tone-${tone}`}>
      <NavBar
        title={DEVICE_NAME}
        onBack={onBack}
        right={
          <button className="icon-btn" onClick={() => setMoreOpen(true)} aria-label="更多">
            <IconMore />
          </button>
        }
      />

      {/* ---------- hero ---------- */}
      <section className="hero">
        <div className="hero-status">
          {!online ? "设备离线" : STATUS_LABEL[status]}
          {online && state?.simulated && <span className="tag">演示数据</span>}
        </div>
        <div className="hero-sub">
          {!online
            ? `最后在线 ${fmtAgo(device.last_seen)}`
            : status === "ERROR"
              ? state?.error_message || "请检查设备"
              : active
                ? `${MODE_LABEL[state?.mode ?? mode]} · 剩余 ${fmtDuration(state?.remaining_time ?? 0)}`
                : SUBTITLE[status] ?? ""}
        </div>

        <Ring percent={online ? (status === "COMPLETED" ? 100 : active ? state?.progress ?? 0 : 0) : 0}>
          {online && active ? (
            <div className="ring-text">
              <div className="ring-num">
                {state?.progress ?? 0}
                <span>%</span>
              </div>
              <div className="ring-label">{status === "PAUSED" ? "已暂停" : status === "PREPARING" ? "准备中" : "清洁进度"}</div>
            </div>
          ) : (
            <DeviceArt size={150} active={false} dim={!online} tight />
          )}
        </Ring>
      </section>

      {online && status === "ERROR" && (
        <div className="banner danger">
          <IconAlert size={18} /> 故障码 {state?.error_code}：{state?.error_message}。排除故障后点击“清除故障”。
        </div>
      )}

      {/* ---------- controls ---------- */}
      <Card className="controls">
        <div className="ctrl-grid">
          <button
            className={`ctrl ${primary && can(primary.action) ? "on" : ""}`}
            disabled={!primary || !can(primary.action)}
            onClick={() => primary && send(primary.action, primary.params)}
          >
            <span className="ctrl-icon">{busy && primary && busy === primary.action ? <span className="spinner" /> : primary?.icon ?? <IconPlay size={26} />}</span>
            <span className="ctrl-label">{primary?.label ?? "准备中"}</span>
          </button>
          <button className="ctrl" disabled={!active || !can("STOP")} onClick={() => setConfirmStop(true)}>
            <span className="ctrl-icon">{busy === "STOP" ? <span className="spinner" /> : <IconStop size={24} />}</span>
            <span className="ctrl-label">停止</span>
          </button>
          <button className="ctrl" disabled={!can("GET_STATUS")} onClick={() => send("GET_STATUS")}>
            <span className="ctrl-icon">{busy === "GET_STATUS" ? <span className="spinner" /> : <IconRefresh size={24} />}</span>
            <span className="ctrl-label">刷新</span>
          </button>
        </div>
      </Card>

      {/* ---------- modes ---------- */}
      <Card>
        <div className="card-title">清洁模式</div>
        <div className="mode-grid">
          {MODES.map((m) => {
            const selected = mode === m.key;
            const locked = active || !online || status === "ERROR";
            return (
              <button key={m.key} className={`mode ${selected ? "selected" : ""}`} disabled={locked && !selected} onClick={() => !locked && setMode(m.key)}>
                <span className="mode-icon">{MODE_ICON[m.key]}</span>
                <span className="mode-label">{m.label}</span>
                <span className="mode-desc">{m.desc}</span>
              </button>
            );
          })}
        </div>
      </Card>

      {/* ---------- sensors ---------- */}
      {sensorTiles.length > 0 && (
        <Card>
          <div className="card-title">
            设备状态
            {sensorTiles.some((t) => simSensors.has(t.key)) && <span className="tag sub">含模拟数据</span>}
          </div>
          <div className="sensor-grid">
            {sensorTiles.map((t) => (
              <div className="sensor" key={t.key}>
                <span className="sensor-icon">{t.icon}</span>
                <span className="sensor-value">{online ? t.value : "--"}</span>
                <span className="sensor-label">
                  {t.label}
                  {simSensors.has(t.key) && <em>模拟</em>}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* ---------- more ---------- */}
      <Card className="list">
        <ListRow icon={<IconClock />} title="清洁记录" onClick={() => onOpen("history")} />
        <ListRow icon={<IconList />} title="设备日志" onClick={() => onOpen("events")} />
        <ListRow icon={<IconSparkle />} title="用户订单" onClick={() => onOpen("orders")} />
        <ListRow icon={<IconList />} title="公用垫（NFC 标签）" onClick={() => onOpen("mats")} />
        <ListRow icon={<IconInfo />} title="设备信息" value={device.device_id} onClick={() => onOpen("info")} />
      </Card>

      <p className="footnote">急停请按机身上的物理急停按钮，不依赖网络</p>

      <Sheet open={confirmStop} onClose={() => setConfirmStop(false)} title="确定停止清洁吗？">
        <p className="sheet-text">当前进度 {state?.progress ?? 0}%，停止后需重新开始。</p>
        <div className="sheet-actions">
          <button className="btn" onClick={() => setConfirmStop(false)}>
            取消
          </button>
          <button
            className="btn danger"
            onClick={() => {
              setConfirmStop(false);
              send("STOP");
            }}
          >
            停止
          </button>
        </div>
      </Sheet>

      <Sheet open={moreOpen} onClose={() => setMoreOpen(false)}>
        <div className="sheet-menu">
          {(["history", "events", "info"] as const).map((p) => (
            <button
              key={p}
              onClick={() => {
                setMoreOpen(false);
                onOpen(p);
              }}
            >
              {{ history: "清洁记录", events: "设备日志", info: "设备信息 / 二维码" }[p]}
            </button>
          ))}
          <button className="cancel" onClick={() => setMoreOpen(false)}>
            取消
          </button>
        </div>
      </Sheet>
    </div>
  );
}
