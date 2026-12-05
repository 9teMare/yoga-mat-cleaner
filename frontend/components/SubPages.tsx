"use client";

import { useEffect, useState } from "react";
import { api, type DeviceEvent, type DeviceSnapshot, type Session } from "@/lib/api";
import { DEVICE_NAME, EVENT_LABEL, MODE_LABEL, RESULT_LABEL, fmtAgo, fmtClock, fmtDate, fmtSpan } from "@/lib/labels";
import { Card, ListRow, NavBar, Sheet } from "./ui";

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
  const totalSec = Math.round((items ?? []).reduce((a, s) => a + ((s.ended_at ?? s.started_at) - s.started_at), 0));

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
          <b>{totalSec < 600 ? totalSec : Math.round(totalSec / 60)}</b>
          <span>{totalSec < 600 ? "累计秒数" : "累计分钟"}</span>
        </div>
      </div>
      {items && items.length === 0 && <div className="empty">还没有清洁记录</div>}
      {items &&
        groupByDate(items, (s) => s.started_at).map((g) => (
          <div key={g.date}>
            <div className="group-title">{g.date}</div>
            <Card className="list">
              {g.items.map((s) => {
                const dur = s.ended_at ? s.ended_at - s.started_at : null;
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
                        {dur != null ? ` · 用时 ${fmtSpan(dur)}` : ""}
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

function WxaCode({ id }: { id: string }) {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <div className="qr-missing">未配置小程序 AppID/Secret</div>
  ) : (
    <img src={`/api/devices/${id}/wxacode.png`} alt="小程序码" onError={() => setFailed(true)} />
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
      <div className="group-title">机身二维码（打印贴在机器上）</div>
      <Card>
        <div className="qr-grid">
          <a className="qr" href={`/api/devices/${device.device_id}/qrcode.svg`} target="_blank" rel="noreferrer">
            <img src={`/api/devices/${device.device_id}/qrcode.svg`} alt="国内版二维码" />
            国内版 /cn（微信/相机扫码）
          </a>
          <a className="qr" href={`/api/devices/${device.device_id}/qrcode.svg?region=oversea`} target="_blank" rel="noreferrer">
            <img src={`/api/devices/${device.device_id}/qrcode.svg?region=oversea`} alt="Oversea QR" />
            海外版 /oversea（英文）
          </a>
          <a className="qr" href={`/api/devices/${device.device_id}/wxacode.png`} target="_blank" rel="noreferrer">
            <WxaCode id={device.device_id} />
            微信小程序码
          </a>
        </div>
      </Card>
    </div>
  );
}

const ORDER_LABEL: Record<string, string> = {
  CREATED: "待支付", PAID: "已支付", RUNNING: "清洁中", COMPLETED: "已完成", STOPPED: "已停止", INTERRUPTED: "已中断",
  START_FAILED: "启动失败", REFUNDED: "已退款", EXPIRED: "已超时", CANCELLED: "已取消",
};

export function OrdersPage({ id, tick, onBack }: { id: string; tick: number; onBack: () => void }) {
  const [items, setItems] = useState<any[] | null>(null);
  useEffect(() => {
    fetch(`${process.env.NEXT_PUBLIC_API_BASE ?? ""}/api/orders?device_id=${id}&limit=100`)
      .then((r) => r.json())
      .then(setItems)
      .catch(() => setItems([]));
  }, [id, tick]);
  const paid = (items ?? []).filter((o) => o.paid_at && o.status !== "REFUNDED" && o.status !== "START_FAILED");
  const revenue = paid.filter((o) => (o.currency ?? "CNY") === "CNY").reduce((a, o) => a + o.amount_cents, 0); // never mix currencies
  return (
    <div className="page">
      <NavBar title="用户订单" onBack={onBack} />
      <div className="stats">
        <div><b>{items?.length ?? "-"}</b><span>订单数</span></div>
        <div><b>{paid.length}</b><span>已支付</span></div>
        <div><b>{(revenue / 100).toFixed(0)}</b><span>人民币收入(模拟)</span></div>
      </div>
      {items && items.length === 0 && <div className="empty">还没有用户订单</div>}
      {items &&
        groupByDate(items, (o) => o.created_at).map((g) => (
          <div key={g.date}>
            <div className="group-title">{g.date}</div>
            <Card className="list">
              {g.items.map((o) => {
                const tone = o.status === "COMPLETED" ? "ok" : ["RUNNING", "PAID", "CREATED"].includes(o.status) ? "accent" : "warn";
                return (
                  <div className="record" key={o.id}>
                    <span className={`record-dot ${tone}`} />
                    <div className="record-main">
                      <div className="record-title">
                        {MODE_LABEL[o.mode] ?? o.mode}
                        <span className={`pill ${tone}`}>{ORDER_LABEL[o.status] ?? o.status}</span>
                      </div>
                      <div className="record-sub">
                        {fmtClock(o.created_at)} · {o.region === "oversea" ? "海外" : "国内"} · {o.user.provider === "guest" ? "访客" : `会员 #${o.user.id}`}
                      </div>
                    </div>
                    <div className="record-right">
                      {o.billed_to === "venue" ? "门店买单" : o.billed_to === "pass" ? (o.pay_channel === "monthly" ? "包月" : "次卡") : `${(o.currency ?? "CNY") === "CNY" ? "¥" : `${o.currency} `}${(o.amount_cents / 100).toFixed(2)}`}
                    </div>
                  </div>
                );
              })}
            </Card>
          </div>
        ))}
    </div>
  );
}

/** Studio-owned mats with NFC tags: each mat's own cleaning log. "New mat" simulates writing a fresh tag. */
export function MatsPage({ id, tick, onBack }: { id: string; tick: number; onBack: () => void }) {
  const base = process.env.NEXT_PUBLIC_API_BASE ?? "";
  const [venue, setVenue] = useState<{ id: string; name: string } | null>(null);
  const [mats, setMats] = useState<any[] | null>(null);
  // simulated NFC tag writing: wait for tag -> writing -> done
  const [writer, setWriter] = useState<null | { step: "wait" | "write" | "done"; progress: number; mat?: any }>(null);

  const load = async (vid: string) => setMats(await (await fetch(`${base}/api/venues/${vid}/mats`)).json());

  const startWrite = () => {
    if (!venue) return;
    setWriter({ step: "wait", progress: 0 });
    // 1) "tag detected" after a moment, 2) progress bar while "writing", 3) register on the server
    setTimeout(() => {
      setWriter({ step: "write", progress: 0 });
      let p = 0;
      const id = setInterval(async () => {
        p += 8;
        if (p < 100) return setWriter((w) => (w ? { ...w, progress: p } : w));
        clearInterval(id);
        try {
          const mat = await (await fetch(`${base}/api/venues/${venue.id}/mats`, { method: "POST" })).json();
          setWriter({ step: "done", progress: 100, mat });
          load(venue.id);
        } catch {
          setWriter(null);
        }
      }, 90);
    }, 1600);
  };

  useEffect(() => {
    fetch(`${base}/api/u/machines/${id}`)
      .then((r) => r.json())
      .then((m) => {
        if (m.venue) {
          setVenue(m.venue);
          load(m.venue.id);
        } else setMats([]);
      })
      .catch(() => setMats([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, tick]);

  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const cleanedToday = (mats ?? []).filter((m) => m.last_cleaned_at && m.last_cleaned_at * 1000 >= today.getTime()).length;
  const total = (mats ?? []).reduce((a, m) => a + m.clean_count, 0);

  return (
    <div className="page">
      <NavBar title="公用垫（NFC 标签）" onBack={onBack} />
      <div className="stats">
        <div><b>{mats?.length ?? "-"}</b><span>公用垫</span></div>
        <div><b>{cleanedToday}</b><span>今日已清洁</span></div>
        <div><b>{total}</b><span>累计清洁</span></div>
      </div>
      <p className="footnote" style={{ textAlign: "left", margin: "12px 4px 0" }}>
        贴有{venue?.name ?? "本店"} NFC 标签的垫子，学员清洁免费，按次记入门店账单；没有标签的按自带垫向学员收费。
      </p>
      {mats && mats.length === 0 && <div className="empty">还没有登记公用垫</div>}
      <Card className="list">
        {mats?.map((m) => {
          const fresh = m.last_cleaned_at && Date.now() / 1000 - m.last_cleaned_at < 3 * 3600;
          return (
            <div className="record" key={m.tag}>
              <span className={`record-dot ${fresh ? "ok" : m.last_cleaned_at ? "warn" : ""}`} />
              <div className="record-main">
                <div className="record-title">{m.label}</div>
                <div className="record-sub mono">{m.tag}</div>
              </div>
              <div className="record-right">
                {m.clean_count} 次
                <div className="record-sub">{m.last_cleaned_at ? fmtAgo(m.last_cleaned_at) : "未清洁"}</div>
              </div>
            </div>
          );
        })}
      </Card>
      {venue && (
        <button className="btn" style={{ width: "100%", marginTop: 16 }} onClick={startWrite}>
          ＋ 新增公用垫（模拟写入 NFC 标签）
        </button>
      )}

      <Sheet open={!!writer} onClose={() => writer?.step !== "write" && setWriter(null)}>
        {writer && (
          <div className="nfc-writer">
            <div className={`nfc-anim ${writer.step}`}>
              <div className="nfc-reader">
                <span className="nfc-wave w1" />
                <span className="nfc-wave w2" />
                <span className="nfc-wave w3" />
                <span className="nfc-logo">NFC</span>
              </div>
              <div className="nfc-tag">{writer.step === "done" ? "✓" : "🏷"}</div>
            </div>
            {writer.step === "wait" && (
              <>
                <div className="sheet-title">请把新的 NFC 标签贴近读写器</div>
                <p className="sheet-text">正在搜索标签…（模拟）</p>
              </>
            )}
            {writer.step === "write" && (
              <>
                <div className="sheet-title">检测到标签，正在写入门店信息</div>
                <div className="nfc-bar"><div style={{ width: `${writer.progress}%` }} /></div>
                <p className="sheet-text">请保持标签不动 · {writer.progress}%</p>
              </>
            )}
            {writer.step === "done" && writer.mat && (
              <>
                <div className="sheet-title">写入成功：{writer.mat.label}</div>
                <p className="sheet-text">
                  标签 UID <span className="mono">{writer.mat.tag}</span>
                  <br />
                  已绑定 {venue?.name}，把标签贴在垫子一角即可
                </p>
                <button className="btn" style={{ width: "100%" }} onClick={() => setWriter(null)}>完成</button>
              </>
            )}
          </div>
        )}
      </Sheet>
    </div>
  );
}
