"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import DeviceArt from "@/components/DeviceArt";
import { Card, Ring, Sheet, Toast } from "@/components/ui";
import { FINAL, ORDER_LABEL, money, userApi, type Machine, type Order } from "@/lib/userApi";
import { RatePanel, VenueView, VenuesView } from "./Venues";

const fmt = (s: number) => `${String(Math.floor(Math.max(0, s) / 60)).padStart(2, "0")}:${String(Math.max(0, s) % 60).padStart(2, "0")}`;

type View =
  | { name: "venues" }
  | { name: "venue"; id: string }
  | { name: "machine"; deviceId: string }
  | { name: "order"; id: string }
  | { name: "orders" };
type Pos = { lat: number; lng: number } | null;

/** Stack navigation wired to browser history (back gesture / WeChat back button work). */
function useStack(initial: View[]) {
  const [stack, setStack] = useState<View[]>(initial);
  useEffect(() => {
    // Entering via the machine QR starts 2 levels deep (nearby list underneath the machine page):
    // add the matching history entries so "back" returns to the list instead of leaving the page.
    for (let i = 1; i < initial.length; i++) window.history.pushState({}, "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    const onPop = () => setStack((s) => (s.length > 1 ? s.slice(0, -1) : s));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const push = useCallback((v: View) => {
    window.history.pushState({}, "");
    setStack((s) => [...s, v]);
  }, []);
  const back = useCallback(() => window.history.back(), []);
  return { view: stack[stack.length - 1], push, back, depth: stack.length };
}

export default function UserApp() {
  const [init, setInit] = useState<View[] | null>(null);
  const [logged, setLogged] = useState<boolean | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const say = useCallback((t: string) => {
    setToast(t);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(null), 2600);
  }, []);

  useEffect(() => {
    // QR on a machine -> /u/?d=yoga-001 opens that machine; plain /u/ opens the nearby list
    const d = new URLSearchParams(window.location.search).get("d");
    setInit(d ? [{ name: "venues" }, { name: "machine", deviceId: d }] : [{ name: "venues" }]);
    setLogged(userApi.loggedIn());
  }, []);

  if (logged === null || !init) return null;
  return <Shell init={init} logged={logged} setLogged={setLogged} say={say} toast={toast} />;
}

function Shell({ init, logged, setLogged, say, toast }: { init: View[]; logged: boolean; setLogged: (b: boolean) => void; say: (t: string) => void; toast: string | null }) {
  const { view, push, back, depth } = useStack(init);
  const [pos, setPos] = useState<Pos | undefined>(undefined); // undefined = not asked yet
  const needsLogin = view.name === "machine" || view.name === "order" || view.name === "orders";

  let page: React.ReactNode;
  if (needsLogin && !logged) {
    page = <LoginView onDone={() => setLogged(true)} onError={say} onNearby={depth > 1 ? back : () => push({ name: "venues" })} />;
  } else if (view.name === "venues") {
    page = <VenuesView pos={pos} setPos={setPos} openVenue={(id) => push({ name: "venue", id })} />;
  } else if (view.name === "venue") {
    page = <VenueView id={view.id} pos={pos} back={back} openMachine={(deviceId) => push({ name: "machine", deviceId })} />;
  } else if (view.name === "machine") {
    page = (
      <MachineView
        deviceId={view.deviceId}
        say={say}
        canBack={depth > 1}
        back={back}
        openOrder={(id) => push({ name: "order", id })}
        openOrders={() => push({ name: "orders" })}
        openVenue={(id) => push({ name: "venue", id })}
        openNearby={() => push({ name: "venues" })}
      />
    );
  } else if (view.name === "order") {
    page = <OrderView id={view.id} back={back} />;
  } else {
    page = <OrdersView back={back} open={(id) => push({ name: "order", id })} />;
  }

  return (
    <main className="app u-app">
      <div key={`${depth}-${view.name}`} className={depth > 1 ? "slide-in" : "fade-in"}>
        {page}
      </div>
      <Toast text={toast} />
    </main>
  );
}

function LoginView({ onDone, onError, onNearby }: { onDone: () => void; onError: (e: string) => void; onNearby: () => void }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="page u-login">
      <DeviceArt size={180} />
      <div className="u-title">瑜伽垫自助清洁</div>
      <div className="muted">扫码 · 支付 · 自动清洁，只需 10–30 秒</div>
      <button
        className="u-wechat"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await userApi.login();
            onDone();
          } catch (e) {
            onError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "登录中…" : "微信一键登录"}
      </button>
      <div className="u-note">演示版：模拟登录。正式版在微信小程序内使用微信登录。</div>
      <button className="u-inline" style={{ marginTop: 24 }} onClick={onNearby}>
        先看看附近门店和清洁评分 ›
      </button>
    </div>
  );
}

function MachineView({
  deviceId, say, canBack, back, openOrder, openOrders, openVenue, openNearby,
}: {
  deviceId: string; say: (t: string) => void; canBack: boolean; back: () => void;
  openOrder: (id: string) => void; openOrders: () => void; openVenue: (id: string) => void; openNearby: () => void;
}) {
  const [m, setM] = useState<Machine | null>(null);
  const [err, setErr] = useState("");
  const [mode, setMode] = useState<string>("STANDARD");
  const [order, setOrder] = useState<Order | null>(null); // pending payment
  const [paying, setPaying] = useState(false);

  const load = useCallback(async () => {
    try {
      setM(await userApi.machine(deviceId));
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
  }, [deviceId]);

  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);

  if (err && !m) return <div className="page"><div className="empty">{err}</div></div>;
  if (!m) return <div className="page"><div className="empty">加载中…</div></div>;

  const sel = m.modes.find((x) => x.mode === mode) ?? m.modes[1];
  const busyMachine = m.online && (m.status === "RUNNING" || m.status === "PREPARING" || m.status === "PAUSED");
  const active = m.my_order && m.my_order.status !== "CREATED" ? m.my_order : null;

  const start = async () => {
    setPaying(true);
    try {
      setOrder(await userApi.createOrder(deviceId, sel.mode));
    } catch (e) {
      say((e as Error).message);
      load();
    } finally {
      setPaying(false);
    }
  };

  const confirmPay = async () => {
    if (!order) return;
    setPaying(true);
    try {
      const paid = await userApi.pay(order.id);
      setOrder(null);
      openOrder(paid.id);
    } catch (e) {
      say((e as Error).message);
    } finally {
      setPaying(false);
    }
  };

  return (
    <div className="page u-machine">
      {canBack && (
        <div className="navbar">
          <div className="navbar-side">
            <button className="icon-btn" onClick={back} aria-label="返回">‹</button>
          </div>
          <div className="navbar-title">清洁机</div>
          <div className="navbar-side" />
        </div>
      )}
      {m.venue && (
        <div className="u-venue-card">
          <button className="u-venue-info" onClick={() => openVenue(m.venue!.id)}>
            <div className="u-venue-name">📍 {m.venue.name}</div>
            <div className="u-venue-score">
              <b>{m.venue.stars != null ? m.venue.stars.toFixed(1) : "--"}</b>
              <span className="u-venue-stars">{"★★★★★".slice(0, Math.round(m.venue.stars ?? 0))}<i>{"★★★★★".slice(Math.round(m.venue.stars ?? 0))}</i></span>
              <span>清洁评分 · {m.venue.grade} ›</span>
            </div>
          </button>
          <button className="u-nearby-btn" onClick={openNearby}>
            附近门店
            <span>{m.venue.venue_count} 家 ›</span>
          </button>
        </div>
      )}
      <section className="hero">
        <DeviceArt size={170} active={m.status === "RUNNING"} dim={!m.online} />
        <div className="hero-status" style={{ marginTop: 8 }}>瑜伽垫清洁机</div>
        <div className="hero-sub">
          编号 {deviceId} ·{" "}
          <span className={m.available ? "u-ok" : "u-bad"}>{!m.online ? "离线" : m.available ? "空闲可用" : busyMachine ? `使用中，剩余约 ${fmt(m.remaining_time)}` : m.reason}</span>
        </div>
      </section>

      {active && (
        <button className="banner u-banner" onClick={() => openOrder(active.id)}>
          你有一笔{ORDER_LABEL[active.status] ?? ""}的订单，点击查看进度 ›
        </button>
      )}

      <Card>
        <div className="card-title">选择清洁模式</div>
        <div className="mode-grid">
          {m.modes.map((x) => (
            <button key={x.mode} className={`mode ${mode === x.mode ? "selected" : ""}`} onClick={() => setMode(x.mode)}>
              <span className="mode-label">{x.label}</span>
              <span className="mode-desc">约 {x.seconds} 秒</span>
              <span className="u-price">{money(x.price_cents)}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card className="u-tips">
        <div>1. 将瑜伽垫平整放入进口，确认舱门关闭</div>
        <div>2. 支付成功后机器自动开始清洁</div>
        <div>3. 紧急情况请按机身红色急停按钮</div>
      </Card>

      <div className="u-links">
        <button className="u-link" onClick={openOrders}>我的订单 ›</button>
        <button className="u-link" onClick={openNearby}>附近门店 ›</button>
      </div>

      <div className="u-bar">
        <div className="u-total">
          <span className="muted">合计 </span>
          <b>{money(sel.price_cents)}</b>
        </div>
        <button className="u-pay" disabled={!m.available || paying} onClick={start}>
          {m.available ? "支付并开始" : m.reason || "暂不可用"}
        </button>
      </div>

      <Sheet open={!!order} onClose={() => setOrder(null)}>
        {order && (
          <div className="u-paysheet">
            <div className="u-paytitle">微信支付</div>
            <div className="muted">瑜伽垫自助清洁 · {m.modes.find((x) => x.mode === order.mode)?.label}模式</div>
            <div className="u-amount">{money(order.amount_cents)}</div>
            <button className="u-paybtn" disabled={paying} onClick={confirmPay}>
              {paying ? "支付中…" : "确认支付"}
            </button>
            <div className="u-note">演示环境：模拟支付，不会真实扣款</div>
          </div>
        )}
      </Sheet>
    </div>
  );
}

function OrderView({ id, back }: { id: string; back: () => void }) {
  const [o, setO] = useState<(Order & { machine: Machine }) | null>(null);

  useEffect(() => {
    let stop = false;
    let t: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const r = await userApi.order(id);
        if (stop) return;
        setO(r);
        if (FINAL.includes(r.status)) return;
      } catch {}
      t = setTimeout(tick, 2000);
    };
    tick();
    return () => {
      stop = true;
      clearTimeout(t);
    };
  }, [id]);

  if (!o) return <div className="page"><div className="empty">加载中…</div></div>;
  const done = FINAL.includes(o.status);
  const ok = o.status === "COMPLETED";
  const pct = ok ? 100 : o.status === "RUNNING" ? o.machine.progress : 0;
  const label = o.status === "RUNNING" && o.machine.status === "PREPARING" ? "准备中" : ORDER_LABEL[o.status] ?? o.status;

  return (
    <div className={`page device ${ok ? "tone-active" : ""}`}>
      <div className="navbar">
        <div className="navbar-side">
          <button className="icon-btn" onClick={back} aria-label="返回">‹</button>
        </div>
        <div className="navbar-title">清洁进度</div>
        <div className="navbar-side" />
      </div>
      <section className="hero">
        <Ring percent={pct}>
          {!done ? (
            <div className="ring-text">
              <div className="ring-num">{pct}<span>%</span></div>
              <div className="ring-label">剩余约 {fmt(o.machine.remaining_time)}</div>
            </div>
          ) : (
            <div className={`u-done ${ok ? "ok" : ""}`}>{ok ? "✓" : "!"}</div>
          )}
        </Ring>
        <div className="hero-status" style={{ marginTop: 16 }}>{label}</div>
        <div className="hero-sub">{done ? o.message : "清洁过程中请勿打开舱门"}</div>
      </section>
      <Card className="list">
        <Row k="订单号" v={o.id} />
        <Row k="机器" v={o.device_id} />
        <Row k="模式" v={o.machine.modes.find((x) => x.mode === o.mode)?.label ?? o.mode} />
        <Row k="金额" v={`${money(o.amount_cents)}（模拟支付）`} />
      </Card>
      {ok && o.summary && <DoneCard o={o} />}
      {done && (o.status === "COMPLETED" || o.status === "STOPPED" || o.status === "INTERRUPTED") && (
        <RatePanel orderId={o.id} initial={o.rating} />
      )}
      {done && (
        <button className="u-pay u-full" onClick={back}>{ok ? "完成" : "返回"}</button>
      )}
    </div>
  );
}

function OrdersView({ back, open }: { back: () => void; open: (id: string) => void }) {
  const [list, setList] = useState<Order[] | null>(null);
  useEffect(() => {
    userApi.orders().then(setList).catch(() => setList([]));
  }, []);
  return (
    <div className="page">
      <div className="navbar">
        <div className="navbar-side">
          <button className="icon-btn" onClick={back} aria-label="返回">‹</button>
        </div>
        <div className="navbar-title">我的订单</div>
        <div className="navbar-side" />
      </div>
      {list && list.length === 0 && <div className="empty">还没有订单</div>}
      <Card className="list">
        {list?.map((o) => (
          <button key={o.id} className="list-row" onClick={() => open(o.id)}>
            <span className="list-title">
              {o.device_id} · {new Date(o.created_at * 1000).toLocaleString("zh-CN", { hour12: false, month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}
            </span>
            <span className="list-value">{money(o.amount_cents)} · {ORDER_LABEL[o.status] ?? o.status}</span>
          </button>
        ))}
      </Card>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="list-row">
      <span className="list-title muted">{k}</span>
      <span className="list-value" style={{ color: "var(--text)" }}>{v}</span>
    </div>
  );
}


// Positive, factual copy only — no health/disease claims (see docs/清洁功效宣传调研.md).
const CHEERS = [
  "瑜伽垫已焕然一新，带着清爽开始练习吧",
  "干净的垫子，专注的呼吸，享受今天的练习",
  "清爽到位，愿你今天的每个体式都更舒展",
  "焕新完成，给认真练习的自己一个好环境",
];

// Neutral facts about shared exercise surfaces, shown without citations — so no specific statistics here
// (Advertising Law Art. 11: quoted data must state its source). Sources are kept in docs/清洁功效宣传调研.md.
// They describe surfaces in general — never claim our machine achieves any study's result.
const FACTS = [
  "运动垫在训练后，来自皮肤的细菌占比会明显升高",
  "健身器材表面的细菌大多来自人体皮肤，而且中午比早晨更容易检出",
  "共用运动器材建议每次使用后清洁，并晾干后再用",
];

function DoneCard({ o }: { o: Order }) {
  const sm = o.summary!;
  const h = o.id.split("").reduce((a, ch) => a + ch.charCodeAt(0), 0);
  const cheer = CHEERS[h % CHEERS.length];
  const fact = FACTS[h % FACTS.length];
  const modeLabel = o.mode === "QUICK" ? "快速" : o.mode === "DEEP_CLEAN" ? "深度" : "标准";
  return (
    <div className="card done-card">
      <div className="done-title">✨ {cheer}</div>
      <div className="done-grid">
        <div>
          <b>{sm.duration_seconds}<small> 秒</small></b>
          <span>{modeLabel}清洁用时</span>
        </div>
        <div>
          <b>{sm.my_completed}<small> 次</small></b>
          <span>你已累计焕新</span>
        </div>
        <div>
          <b>第 {sm.venue_rank_today}<small> 位</small></b>
          <span>今天在{sm.venue_name ?? "本馆"}</span>
        </div>
      </div>
      {sm.claim ? (
        <div className="done-claim">
          {sm.claim.text}
          <span>检测依据：{sm.claim.source}</span>
        </div>
      ) : (
        <div className="done-tip">小知识：{fact}</div>
      )}
    </div>
  );
}
