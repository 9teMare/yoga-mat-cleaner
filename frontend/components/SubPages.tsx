"use client";

import { useEffect, useState } from "react";
import { api, type DeviceEvent, type DeviceSnapshot, type Session } from "@/lib/api";
import { DEVICE_NAME, EVENT_LABEL, MODE_LABEL, RESULT_LABEL, fmtAgo, fmtClock, fmtDate } from "@/lib/labels";
import { Card, ListRow, NavBar } from "./ui";

function groupByDate<T>(items: T[], ts: (x: T) => number) {
  const groups: { date: string; items: T[] }[] = [];
  for (const it of items) {
    const date = fmtDate(ts(it));
    const g = groups[groups.length - 1];
    if (g && g.date === date) g.items.push(it);
    else groups.push({ date, items: [it] });
  }
  return groups;
}

export function HistoryPage({ id, tick, onBack }: { id: string; tick: number; onBack: () => void }) {
  const [items, setItems] = useState<Session[] | null>(null);
  useEffect(() => {
    api.history(id, 100).then(setItems).catch(() => setItems([]));
  }, [id, tick]);

  const done = items?.filter((s) => s.result === "COMPLETED").length ?? 0;
  const minutes = Math.round((items ?? []).reduce((a, s) => a + ((s.ended_at ?? s.started_at) - s.started_at), 0) / 60);

  return (
    <div className="page">
      <NavBar title="清洁记录" onBack={onBack} />
      <div className="stats">
        <div>
          <b>{items?.length ?? "-"}</b>
          <span>累计次数</span>
        </div>
        <div>
          <b>{done}</b>
          <span>完成次数</span>
        </div>
        <div>
          <b>{minutes}</b>
          <span>累计分钟</span>
        </div>
      </div>
      {items && items.length === 0 && <div className="empty">还没有清洁记录</div>}
      {items &&
        groupByDate(items, (s) => s.started_at).map((g) => (
          <div key={g.date}>
            <div className="group-title">{g.date}</div>
            <Card className="list">
              {g.items.map((s) => {
                const dur = s.ended_at ? Math.max(1, Math.round((s.ended_at - s.started_at) / 60)) : null;
                const tone = s.result === "COMPLETED" ? "ok" : s.result ? "warn" : "accent";
                return (
                  <div className="record" key={s.id}>
                    <span className={`record-dot ${tone}`} />
                    <div className="record-main">
                      <div className="record-title">
                        {MODE_LABEL[s.mode ?? ""] ?? "清洁"}
                        <span className={`pill ${tone}`}>{s.result ? RESULT_LABEL[s.result] ?? s.result : "进行中"}</span>
                      </div>
                      <div className="record-sub">
                        {fmtClock(s.started_at)} - {s.ended_at ? fmtClock(s.ended_at) : "现在"}
                        {dur ? ` · ${dur} 分钟` : ""}
                      </div>
                    </div>
                    <div className="record-right">{s.final_progress != null ? `${s.final_progress}%` : ""}</div>
                  </div>
                );
              })}
            </Card>
          </div>
        ))}
    </div>
  );
}

export function EventsPage({ id, tick, onBack }: { id: string; tick: number; onBack: () => void }) {
  const [items, setItems] = useState<DeviceEvent[] | null>(null);
  useEffect(() => {
    api.events(id, 100).then(setItems).catch(() => setItems([]));
  }, [id, tick]);

  return (
    <div className="page">
      <NavBar title="设备日志" onBack={onBack} />
      {items && items.length === 0 && <div className="empty">暂无日志</div>}
      {items &&
        groupByDate(items, (e) => e.received_at).map((g) => (
          <div key={g.date}>
            <div className="group-title">{g.date}</div>
            <Card className="list">
              {g.items.map((e) => {
                const tone = e.event === "ERROR" || e.event === "EMERGENCY_STOP" ? "danger" : e.event === "WARNING" ? "warn" : "ok";
                return (
                  <div className="record" key={e.id}>
                    <span className={`record-dot ${tone}`} />
                    <div className="record-main">
                      <div className="record-title">{EVENT_LABEL[e.event] ?? e.event}</div>
                      {e.message && <div className="record-sub">{e.message}</div>}
                    </div>
                    <div className="record-right muted">{fmtClock(e.received_at)}</div>
                  </div>
                );
              })}
            </Card>
          </div>
        ))}
    </div>
  );
}

export function InfoPage({ device, wsOk, onBack }: { device: DeviceSnapshot; wsOk: boolean; onBack: () => void }) {
  const s = device.state;
  return (
    <div className="page">
      <NavBar title="设备信息" onBack={onBack} />
      <Card className="list">
        <ListRow title="设备名称" value={DEVICE_NAME} />
        <ListRow title="设备 ID" value={device.device_id} />
        <ListRow title="网络状态" value={device.online ? "在线" : "离线"} />
        <ListRow title="最后通信" value={fmtAgo(device.last_seen)} />
      </Card>
      <Card className="list">
        <ListRow title="进度数据" value={s ? (s.simulated ? "模拟（演示）" : "设备真实数据") : "--"} />
        <ListRow
          title="模拟传感器"
          value={device.telemetry?.simulated_sensors?.length ? device.telemetry.simulated_sensors.join("、") : "无"}
        />
        <ListRow title="协议版本" value="MQTT 1.0" />
        <ListRow title="实时连接" value={wsOk ? "正常" : "已断开"} />
      </Card>
    </div>
  );
}
