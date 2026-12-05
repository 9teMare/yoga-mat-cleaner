"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DeviceArt from "@/components/DeviceArt";
import { Card, Ring, Sheet, Toast } from "@/components/ui";
import { LocaleCtx, makeLocale, useL } from "@/lib/i18n";
import { FINAL, matApi, money, passApi, userApi, type MatDetection, type Machine, type Order, type PassProduct, type Region, type SessionUser, type Wallet } from "@/lib/userApi";
import { AppleLogo, BrandIcon, GoogleLogo } from "./BrandIcons";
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

/** Account state shared by all pages. Everyone pays the same single price; signed-in users can buy packs/passes. */
export interface Session {
  user: SessionUser | null;
  openLogin: () => void;
  loginOpen: boolean;
  logout: () => Promise<void>;
}

export default function UserApp({ region }: { region: Region }) {
  const locale = useMemo(() => makeLocale(region), [region]);
  const [init, setInit] = useState<View[] | null>(null);
  const [user, setUser] = useState<SessionUser | null>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const say = useCallback((t: string) => {
    setToast(t);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(null), 2600);
  }, []);

  useEffect(() => {
    userApi.setRegion(region); // separate session per region
    document.title = locale.t.appTitle;
    document.documentElement.lang = locale.t.locale;
    // QR on a machine -> /cn/?d=yoga-001 opens that machine; plain /cn/ opens the nearby list
    const d = new URLSearchParams(window.location.search).get("d");
    setInit(d ? [{ name: "venues" }, { name: "machine", deviceId: d }] : [{ name: "venues" }]);
    userApi.ensureSession().then(setUser).catch((e) => say((e as Error).message)); // guest session, no sign-in screen
  }, [locale, region, say]);

  if (!init) return null;
  const session: Session = {
    user,
    openLogin: () => setLoginOpen(true),
    loginOpen,
    logout: async () => {
      await userApi.logout(); // back to a fresh guest session
      setUser(userApi.user());
    },
  };

  return (
    <LocaleCtx.Provider value={locale}>
      <Shell init={init} say={say} toast={toast} session={session} />
      <LoginSheet
        open={loginOpen}
        onClose={() => setLoginOpen(false)}
        onDone={(u, merged) => {
          setUser(u);
          setLoginOpen(false);
          say(locale.t.loggedIn(merged));
        }}
        onError={say}
      />
    </LocaleCtx.Provider>
  );
}

type Provider = "wechat" | "apple" | "google" | "email";
type Step = "choose" | Provider | "code";

/** Simulated sign-in that walks through each provider's real-looking screens (no real auth). */
function LoginSheet({ open, onClose, onDone, onError }: {
  open: boolean; onClose: () => void;
  onDone: (u: SessionUser, merged: number) => void; onError: (e: string) => void;
}) {
  const L = useL();
  const { t } = L;
  const [step, setStep] = useState<Step>("choose");
  const [busy, setBusy] = useState(false);
  const [hideEmail, setHideEmail] = useState(true);
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const appName = t.appTitle;

  useEffect(() => {
    if (open) {
      setStep(L.region === "cn" ? "wechat" : "choose"); // cn: WeChat is the only method
      setCode("");
    }
  }, [open, L.region]);

  const finish = async (provider: Provider, nickname?: string, mail?: string) => {
    setBusy(true);
    try {
      const r = await userApi.memberLogin(provider, nickname, mail);
      onDone(r.user, r.merged_orders);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  let body: React.ReactNode;
  if (step === "choose") {
    body = (
      <>
        <div className="u-paytitle">{t.loginTitle}</div>
        <div className="muted">{t.loginSub}</div>
        <div className="u-login-btns">
          {t.loginButtons.map((b) => (
            <button key={b.provider} className={`u-login-btn ${b.cls}`} onClick={() => setStep(b.provider)}>
              <BrandIcon kind={b.cls} size={b.cls === "apple" ? 19 : 18} />
              <span>{b.label}</span>
            </button>
          ))}
        </div>
      </>
    );
  } else if (step === "wechat") {
    body = (
      <div className="mk mk-wx">
        <div className="mk-wx-app"><span className="mk-wx-logo">🧘</span>{t.wxAuthTitle}</div>
        <div className="mk-wx-body">{t.wxAuthBody}</div>
        <div className="mk-wx-user"><span className="mk-avatar">微</span>微信用户</div>
        <div className="mk-row">
          <button className="mk-btn ghost" onClick={onClose}>{t.wxDeny}</button>
          <button className="mk-btn wx" disabled={busy} onClick={() => finish("wechat", "微信用户")}>{busy ? "…" : t.wxAllow}</button>
        </div>
      </div>
    );
  } else if (step === "apple") {
    body = (
      <div className="mk mk-apple">
        <div className="mk-apple-logo"><AppleLogo size={38} /></div>
        <div className="mk-title">{t.appleTitle}</div>
        <div className="muted">{t.appleBody(appName)}</div>
        <div className="mk-options">
          <button className={`mk-opt ${!hideEmail ? "on" : ""}`} onClick={() => setHideEmail(false)}>
            <span>{t.appleShare}</span><small>j•••@icloud.com</small>
          </button>
          <button className={`mk-opt ${hideEmail ? "on" : ""}`} onClick={() => setHideEmail(true)}>
            <span>{t.appleHide}</span><small>x7k2•••@privaterelay.appleid.com</small>
          </button>
        </div>
        <button className="mk-btn apple" disabled={busy} onClick={() => finish("apple", "Apple user")}>{busy ? "…" : t.appleContinue}</button>
        <button className="mk-link" onClick={() => setStep("choose")}>{t.cancel}</button>
      </div>
    );
  } else if (step === "google") {
    const acct = { name: "Demo User", mail: "demo.user@gmail.com" };
    body = (
      <div className="mk mk-google">
        <div className="mk-g"><GoogleLogo size={34} /></div>
        <div className="mk-title">{t.googleTitle}</div>
        <div className="muted">{t.googleSub(appName)}</div>
        <button className="mk-acct" disabled={busy} onClick={() => finish("google", acct.name)}>
          <span className="mk-avatar g">D</span>
          <span className="mk-acct-text"><b>{acct.name}</b><small>{acct.mail}</small></span>
          {busy && <span>…</span>}
        </button>
        <button className="mk-acct" onClick={() => onError(t.loginNote)}>
          <span className="mk-avatar">+</span>
          <span className="mk-acct-text"><b>{t.googleAnother}</b></span>
        </button>
        <button className="mk-link" onClick={() => setStep("choose")}>{t.cancel}</button>
      </div>
    );
  } else if (step === "email") {
    body = (
      <form
        className="mk"
        onSubmit={(e) => {
          e.preventDefault();
          if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return onError(t.badEmail);
          setStep("code");
        }}
      >
        <div className="mk-title">{t.emailTitle}</div>
        <input className="mk-input" type="email" inputMode="email" autoComplete="email" placeholder={t.emailPlaceholder} value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
        <button className="mk-btn dark" type="submit">{t.sendCode}</button>
        <button className="mk-link" type="button" onClick={() => setStep("choose")}>{t.cancel}</button>
      </form>
    );
  } else {
    body = (
      <form
        className="mk"
        onSubmit={(e) => {
          e.preventDefault();
          if (code !== "123456") return onError(t.badCode);
          finish("email", email.split("@")[0], email.trim());
        }}
      >
        <div className="mk-title">{t.codeTitle}</div>
        <div className="muted">{t.codeSent(email)}</div>
        <input
          className="mk-input code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
          autoFocus
        />
        <div className="mk-hint">{t.demoCode}</div>
        <button className="mk-btn dark" type="submit" disabled={busy || code.length !== 6}>{busy ? "…" : t.verify}</button>
        <button className="mk-link" type="button" onClick={() => setStep("email")}>{t.back}</button>
      </form>
    );
  }

  return (
    <Sheet open={open} onClose={onClose}>
      <div className="u-login-sheet">
        {body}
        <div className="u-note">{t.loginNote}</div>
      </div>
    </Sheet>
  );
}

/** Top-right account entry: guests see "Sign in", members see their name (tap to sign out). */
export function AccountButton({ session }: { session: Session }) {
  const { t } = useL();
  const [menu, setMenu] = useState(false);
  const u = session.user;
  if (!u?.is_member) {
    return <button className="u-account" onClick={session.openLogin}>{t.signIn}</button>;
  }
  return (
    <>
      <button className="u-account member" onClick={() => setMenu(true)}>
        <span className="mk-avatar sm">{(u.nickname || "M").slice(0, 1).toUpperCase()}</span>
        {u.nickname}
      </button>
      <Sheet open={menu} onClose={() => setMenu(false)}>
        <div className="sheet-menu">
          <div className="u-account-head">
            <span className="mk-avatar">{(u.nickname || "M").slice(0, 1).toUpperCase()}</span>
            <div><b>{u.nickname}</b><div className="muted">{t.memberBadge}</div></div>
          </div>
          <button onClick={async () => { setMenu(false); await session.logout(); }}>{t.logout}</button>
          <button className="cancel" onClick={() => setMenu(false)}>{t.cancel}</button>
        </div>
      </Sheet>
    </>
  );
}

function Shell({ init, say, toast, session }: { init: View[]; say: (t: string) => void; toast: string | null; session: Session }) {
  const { view, push, back, depth } = useStack(init);
  const [pos, setPos] = useState<Pos | undefined>(undefined); // undefined = not asked yet

  let page: React.ReactNode;
  if (view.name === "venues") {
    page = <VenuesView pos={pos} setPos={setPos} openVenue={(id) => push({ name: "venue", id })} account={<AccountButton session={session} />} />;
  } else if (view.name === "venue") {
    page = <VenueView id={view.id} pos={pos} back={back} openMachine={(deviceId) => push({ name: "machine", deviceId })} />;
  } else if (view.name === "machine") {
    page = (
      <MachineView
        deviceId={view.deviceId}
        say={say}
        session={session}
        canBack={depth > 1}
        back={back}
        openOrder={(id) => push({ name: "order", id })}
        openOrders={() => push({ name: "orders" })}
        openVenue={(id) => push({ name: "venue", id })}
        openNearby={() => push({ name: "venues" })}
      />
    );
  } else if (view.name === "order") {
    page = <OrderView id={view.id} back={back} session={session} />;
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

function NavBar({ title, back }: { title: string; back: () => void }) {
  const { t } = useL();
  return (
    <div className="navbar">
      <div className="navbar-side">
        <button className="icon-btn" onClick={back} aria-label={t.back}>‹</button>
      </div>
      <div className="navbar-title">{title}</div>
      <div className="navbar-side" />
    </div>
  );
}

function MemberPill({ session, wallet }: { session: Session; wallet: Wallet }) {
  const L = useL();
  const { t } = L;
  if (session.user?.is_member) {
    const until = wallet.monthly_until ? new Date(wallet.monthly_until * 1000).toLocaleDateString(t.locale, { month: "numeric", day: "numeric" }) : null;
    return <div className="u-member on">🎟 {t.walletLine(wallet.credits_left, until)}</div>;
  }
  return (
    <button className="u-member" onClick={session.openLogin}>
      <span className="u-member-tag">{t.guestBadge}</span>
      {t.loginForPass} ›
    </button>
  );
}

/** Credit packs / monthly pass. Guests are asked to sign in first (credits belong to an account). */
function PassesCard({ products, session, selected, onBuy }: {
  products: PassProduct[]; session: Session; selected?: string; onBuy: (p: PassProduct) => void;
}) {
  const { t } = useL();
  const [picked, setPicked] = useState<string | undefined>(); // highlight survives until the sheet / login closes
  useEffect(() => {
    if (selected) setPicked(selected);
  }, [selected]);
  useEffect(() => {
    if (!selected && !session.loginOpen) setPicked(undefined);
  }, [selected, session.loginOpen]);
  return (
    <Card>
      <div className="card-title">{t.passesTitle}</div>
      <div className="mode-grid">
        {products.map((p) => (
          <button
            key={p.product}
            className={`mode pass ${p.product === "monthly" ? "hot" : ""} ${picked === p.product ? "selected" : ""}`}
            onClick={() => {
              setPicked(p.product);
              if (session.user?.is_member) onBuy(p);
              else session.openLogin();
            }}
          >
            <span className="mode-label">{t.passName[p.product]}</span>
            <span className="u-price">{money(p.price_cents, p.currency)}</span>
            <span className="mode-desc">{p.per_clean_cents != null ? t.perClean(money(p.per_clean_cents, p.currency)) : t.days30}</span>
          </button>
        ))}
      </div>
      <div className="muted u-pass-note">{t.passesNote}</div>
    </Card>
  );
}

function MachineView({
  deviceId, say, session, canBack, back, openOrder, openOrders, openVenue, openNearby,
}: {
  deviceId: string; say: (t: string) => void; session: Session; canBack: boolean; back: () => void;
  openOrder: (id: string) => void; openOrders: () => void; openVenue: (id: string) => void; openNearby: () => void;
}) {
  const L = useL();
  const { t } = L;
  const [m, setM] = useState<Machine | null>(null);
  const [err, setErr] = useState("");
  const [mode, setMode] = useState<string>("STANDARD");
  const [order, setOrder] = useState<Order | null>(null); // pending payment
  const [paying, setPaying] = useState(false);
  const [matOpen, setMatOpen] = useState(false); // "feed your mat" step (NFC check)
  const [buying, setBuying] = useState<PassProduct | null>(null); // pass checkout
  const memberNow = !!session.user?.is_member; // refresh wallet right after signing in

  const load = useCallback(async () => {
    try {
      const r = await userApi.machine(deviceId, L.region);
      setM(r);
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId, L.region, memberNow]);

  useEffect(() => {
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [load]);

  if (err && !m) return <div className="page"><div className="empty">{err}</div></div>;
  if (!m) return <div className="page"><div className="empty">{t.loading}</div></div>;

  const sel = m.modes.find((x) => x.mode === mode) ?? m.modes[1];
  const busyMachine = m.online && (m.status === "RUNNING" || m.status === "PREPARING" || m.status === "PAUSED");
  const active = m.my_order && m.my_order.status !== "CREATED" ? m.my_order : null;
  const reason = t.reasons[m.reason_code] ?? m.reason;
  const cur = m.currency;

  // Called after the machine has read the mat: studio mat -> order starts immediately (free);
  // personal / other studio's mat -> order awaits payment.
  const createAfterDetect = async () => {
    const o = await userApi.createOrder(deviceId, sel.mode, L.region);
    setMatOpen(false);
    if (o.billed_to === "venue" || o.billed_to === "pass") openOrder(o.id); // free at the machine, already running
    else setOrder(o);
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
      {canBack && <NavBar title={t.machineTitle} back={back} />}
      {m.venue && (
        <div className="u-venue-card">
          <button className="u-venue-info" onClick={() => openVenue(m.venue!.id)}>
            <div className="u-venue-name">📍 {L.venueName(m.venue)}</div>
            <div className="u-venue-score">
              <b>{m.venue.stars != null ? m.venue.stars.toFixed(1) : "--"}</b>
              <span className="u-venue-stars">{"★★★★★".slice(0, Math.round(m.venue.stars ?? 0))}<i>{"★★★★★".slice(Math.round(m.venue.stars ?? 0))}</i></span>
              <span>{t.cleanScore} · {t.grades[m.venue.grade_key] ?? m.venue.grade} ›</span>
            </div>
          </button>
          <button className="u-nearby-btn" onClick={openNearby}>
            {t.nearbyTitle}
            <span>{t.venuesCount(m.venue.venue_count)}</span>
          </button>
        </div>
      )}
      <section className="hero">
        <DeviceArt size={170} active={m.status === "RUNNING"} dim={!m.online} />
        <div className="hero-status" style={{ marginTop: 8 }}>{t.machineName}</div>
        <div className="hero-sub">
          {t.idLabel} {deviceId} ·{" "}
          <span className={m.available ? "u-ok" : "u-bad"}>{!m.online ? t.offline : m.available ? t.statusFree : busyMachine ? t.statusBusy(fmt(m.remaining_time)) : reason}</span>
        </div>
      </section>

      <MemberPill session={session} wallet={m.wallet} />

      {active && (
        <button className="banner u-banner" onClick={() => openOrder(active.id)}>
          {t.activeOrder(t.orderStatus[active.status] ?? "")}
        </button>
      )}

      <Card>
        <div className="card-title">{t.chooseMode}</div>
        <div className="mode-grid">
          {m.modes.map((x) => (
            <button key={x.mode} className={`mode ${mode === x.mode ? "selected" : ""}`} onClick={() => setMode(x.mode)}>
              <span className="mode-label">{L.modeLabel(x)}</span>
              <span className="mode-desc">{t.aboutSec(x.seconds)}</span>
              <span className="u-price">{money(x.price_cents, cur)}</span>
            </button>
          ))}
        </div>
      </Card>

      <PassesCard products={m.products} session={session} selected={buying?.product} onBuy={setBuying} />

      <Card className="u-tips">
        {t.tips.map((tip, i) => (
          <div key={i}>{i + 1}. {tip}</div>
        ))}
      </Card>

      <div className="u-links">
        <button className="u-link" onClick={openOrders}>{t.myOrders} ›</button>
        <button className="u-link" onClick={openNearby}>{t.nearbyLink} ›</button>
      </div>

      <div className="u-bar">
        <div className="u-total">
          <span className="muted">{t.total} </span>
          <b>{m.wallet.monthly_until ? t.paidByPass("monthly") : m.wallet.credits_left > 0 ? t.paidByPass("credit") : money(sel.your_price_cents, cur)}</b>
        </div>
        <button className="u-pay" disabled={!m.available || paying} onClick={() => setMatOpen(true)}>
          {m.available ? t.startClean : reason || t.unavailable}
        </button>
      </div>

      <MatSheet
        open={matOpen}
        onClose={() => setMatOpen(false)}
        deviceId={deviceId}
        price={money(sel.your_price_cents, cur)}
        venueName={m.venue ? L.venueName(m.venue) : ""}
        wallet={m.wallet}
        onBuyPass={() => {
          setMatOpen(false);
          if (!session.user?.is_member) session.openLogin();
          else setBuying(m.products[1]);
        }}
        onConfirm={createAfterDetect}
        onError={say}
      />

      <Sheet open={!!order} onClose={() => setOrder(null)}>
        {order && (
          <div className={`u-paysheet ${L.region}`}>
            <div className="u-paytitle">{t.paySheetTitle}</div>
            <div className="muted">{t.payMerchant} · {L.modeLabel(m.modes.find((x) => x.mode === order.mode) ?? sel)}</div>
            <div className="u-amount">{money(order.amount_cents, order.currency)}</div>
            {t.payMethods.map((pm) => (
              <button key={pm.key} className={`u-paybtn ${pm.cls}`} disabled={paying} onClick={confirmPay}>
                {paying ? t.paying : (
                  <>
                    <BrandIcon kind={pm.cls} size={pm.cls === "applepay" ? 20 : 18} />
                    <span>{pm.label}</span>
                  </>
                )}
              </button>
            ))}
            <div className="u-note">{t.payNote}</div>
          </div>
        )}
      </Sheet>

      <Sheet open={!!buying} onClose={() => setBuying(null)}>
        {buying && (
          <div className={`u-paysheet ${L.region}`}>
            <div className="u-paytitle">{t.buyPassTitle(t.passName[buying.product])}</div>
            <div className="muted">{t.payMerchant} · {buying.per_clean_cents != null ? t.perClean(money(buying.per_clean_cents, buying.currency)) : t.days30}</div>
            <div className="u-amount">{money(buying.price_cents, buying.currency)}</div>
            {t.payMethods.map((pm) => (
              <button
                key={pm.key}
                className={`u-paybtn ${pm.cls}`}
                disabled={paying}
                onClick={async () => {
                  setPaying(true);
                  try {
                    await passApi.buy(buying.product, L.region);
                    say(t.bought(t.passName[buying.product]));
                    setBuying(null);
                    load();
                  } catch (e) {
                    say((e as Error).message);
                  } finally {
                    setPaying(false);
                  }
                }}
              >
                {paying ? t.paying : (
                  <>
                    <BrandIcon kind={pm.cls} size={pm.cls === "applepay" ? 20 : 18} />
                    <span>{pm.label}</span>
                  </>
                )}
              </button>
            ))}
            <div className="u-note">{t.payNote}</div>
          </div>
        )}
      </Sheet>
    </div>
  );
}

/**
 * "Feed your mat" step. The machine's NFC reader tells studio mats (tagged, free — billed to the studio) from
 * personal mats (no tag, paid). Until the hardware reader exists, a demo picker simulates the reading.
 */
function MatSheet({ open, onClose, deviceId, price, venueName, wallet, onBuyPass, onConfirm, onError }: {
  open: boolean; onClose: () => void; deviceId: string; price: string; venueName: string; wallet: Wallet;
  onBuyPass: () => void; onConfirm: () => Promise<void>; onError: (e: string) => void;
}) {
  const L = useL();
  const { t } = L;
  const [det, setDet] = useState<MatDetection | null>(null);
  const [mats, setMats] = useState<{ tag: string; label: string }[]>([]);
  const [simulate, setSimulate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(0); // seconds the current reading stays valid (40 s)

  // countdown; when it runs out the reading is void and we go back to "waiting for a mat"
  useEffect(() => {
    if (!det) return;
    const until = Date.now() + (det.expires_in ?? 40) * 1000;
    const tick = () => {
      const s = Math.max(0, Math.round((until - Date.now()) / 1000));
      setLeft(s);
      if (s === 0) setDet(null);
    };
    tick();
    const id = setInterval(tick, 250);
    return () => clearInterval(id);
  }, [det]);

  // poll the reader while waiting for a mat (real hardware publishes MAT_DETECTED when the mat head enters)
  useEffect(() => {
    if (!open) return;
    setDet(null);
    let stop = false;
    const tick = async () => {
      try {
        const r = await matApi.current(deviceId);
        if (stop) return;
        setSimulate(r.simulate);
        setMats(r.studio_mats ?? []);
        if (r.detection) setDet((cur) => (cur && cur.at === r.detection!.at ? cur : r.detection));
      } catch {}
    };
    tick();
    const id = setInterval(() => !stop && tick(), 1000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, [open, deviceId]);

  const pick = async (tag: string | null) => {
    try {
      setDet(await matApi.simulate(deviceId, tag));
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const go = async () => {
    setBusy(true);
    try {
      await onConfirm();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose}>
      <div className="u-matsheet">
        {!det ? (
          <>
            <div className="u-mat-scan"><span /></div>
            <div className="u-paytitle">{t.insertTitle}</div>
            <div className="muted">{t.insertSub}</div>
            <div className="u-mat-wait">{t.detecting}</div>
          </>
        ) : det.kind === "studio" ? (
          <div className="u-mat-result studio">
            <div className="u-mat-icon">✓</div>
            <div className="u-paytitle">{t.studioFound(t.matLabel(det.label ?? ""))}</div>
            <div className="u-mat-sub">{t.studioPays(venueName || (L.region === "oversea" ? det.venue_name_en ?? "" : det.venue_name ?? ""))}</div>
            <button className="u-paybtn" disabled={busy} onClick={go}>{busy ? "…" : t.startFree}</button>
          </div>
        ) : (
          <div className="u-mat-result personal">
            <div className="u-mat-icon">🧘</div>
            <div className="u-paytitle">{det.kind === "foreign" ? t.foreignFound : t.personalFound}</div>
            <button className="u-paybtn personal" disabled={busy} onClick={go}>
              {busy ? "…" : wallet.monthly_until ? t.useMonthly : wallet.credits_left > 0 ? t.useCredit(wallet.credits_left) : t.payAndStart(price)}
            </button>
            {!wallet.monthly_until && wallet.credits_left === 0 && (
              <button className="mk-link" onClick={onBuyPass}>{t.buyPassLink}</button>
            )}
          </div>
        )}
        {det && (
          <>
            <div className={`u-valid ${left <= 10 ? "low" : ""}`}>{t.validFor(left)}</div>
            <button className="mk-link" onClick={() => setDet(null)}>{t.rescan}</button>
          </>
        )}
        {simulate && !det && (
          <div className="u-sim">
            <div className="u-sim-title">{t.simTitle}</div>
            <div className="chips">
              {mats.map((m) => (
                <button key={m.tag} className="chip" onClick={() => pick(m.tag)}>{t.matLabel(m.label)}</button>
              ))}
              <button className="chip own" onClick={() => pick(null)}>{t.personalChip}</button>
            </div>
          </div>
        )}
      </div>
    </Sheet>
  );
}

function OrderView({ id, back, session }: { id: string; back: () => void; session: Session }) {
  const L = useL();
  const { t } = L;
  const [o, setO] = useState<(Order & { machine: Machine }) | null>(null);

  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const r = await userApi.order(id);
        if (stop) return;
        setO(r);
        if (FINAL.includes(r.status)) return;
      } catch {}
      timer = setTimeout(tick, 2000);
    };
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [id]);

  if (!o) return <div className="page"><div className="empty">{t.loading}</div></div>;
  const done = FINAL.includes(o.status);
  const ok = o.status === "COMPLETED";
  const pct = ok ? 100 : o.status === "RUNNING" ? o.machine.progress : 0;
  const label = o.status === "RUNNING" && o.machine.status === "PREPARING" ? t.preparing : t.orderStatus[o.status] ?? o.status;
  const modeObj = o.machine.modes.find((x) => x.mode === o.mode);

  return (
    <div className={`page device ${ok ? "tone-active" : ""}`}>
      <NavBar title={t.progressTitle} back={back} />
      <section className="hero">
        <Ring percent={pct}>
          {!done ? (
            <div className="ring-text">
              <div className="ring-num">{pct}<span>%</span></div>
              <div className="ring-label">{t.remainingAbout(fmt(o.machine.remaining_time))}</div>
            </div>
          ) : (
            <div className={`u-done ${ok ? "ok" : ""}`}>{ok ? "✓" : "!"}</div>
          )}
        </Ring>
        <div className="hero-status" style={{ marginTop: 16 }}>{label}</div>
        <div className="hero-sub">{done ? t.orderMsg[o.status] ?? o.message : t.doNotOpen}</div>
      </section>
      <Card className="list">
        <Row k={t.orderNo} v={o.id} />
        <Row k={t.machine} v={o.device_id} />
        <Row k={t.mode} v={modeObj ? L.modeLabel(modeObj) : o.mode} />
        <Row
          k={t.amount}
          v={o.billed_to === "venue" ? t.studioBilled : o.billed_to === "pass" ? t.paidByPass(o.pay_channel) : `${money(o.amount_cents, o.currency)}${t.simulatedPay}`}
        />
      </Card>
      {ok && o.summary && <DoneCard o={o} session={session} />}
      {done && (o.status === "COMPLETED" || o.status === "STOPPED" || o.status === "INTERRUPTED") && (
        <RatePanel orderId={o.id} initial={o.rating} />
      )}
      {done && <button className="u-pay u-full" onClick={back}>{ok ? t.done : t.back}</button>}
    </div>
  );
}

function OrdersView({ back, open }: { back: () => void; open: (id: string) => void }) {
  const L = useL();
  const { t } = L;
  const [list, setList] = useState<Order[] | null>(null);
  useEffect(() => {
    userApi.orders().then(setList).catch(() => setList([]));
  }, []);
  return (
    <div className="page">
      <NavBar title={t.myOrders} back={back} />
      {list && list.length === 0 && <div className="empty">{t.noOrders}</div>}
      <Card className="list">
        {list?.map((o) => (
          <button key={o.id} className="list-row" onClick={() => open(o.id)}>
            <span className="list-title">{o.device_id} · {L.dateTime(o.created_at)}</span>
            <span className="list-value">
              {o.billed_to === "venue" ? t.studioBilled : o.billed_to === "pass" ? t.paidByPass(o.pay_channel) : money(o.amount_cents, o.currency)} · {t.orderStatus[o.status] ?? o.status}
            </span>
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

// Positive, factual copy only — no health/disease claims, no statistics without a source (docs/清洁功效宣传调研.md).
function DoneCard({ o, session }: { o: Order & { machine: Machine }; session: Session }) {
  const L = useL();
  const { t } = L;
  const sm = o.summary!;
  const h = o.id.split("").reduce((a, ch) => a + ch.charCodeAt(0), 0);
  const cheer = t.cheers[h % t.cheers.length];
  const fact = t.facts[h % t.facts.length];
  const modeObj = o.machine.modes.find((x) => x.mode === o.mode);
  const venue = o.machine.venue ? L.venueName(o.machine.venue) : t.thisVenue;
  return (
    <div className="card done-card">
      <div className="done-title">✨ {cheer}</div>
      <div className="done-grid">
        <div>
          <b>{sm.duration_seconds}<small>{t.sec}</small></b>
          <span>{t.durationOf(modeObj ? L.modeLabel(modeObj) : "")}</span>
        </div>
        <div>
          <b>{sm.my_completed}<small>{t.times}</small></b>
          <span>{t.totalRefreshed}</span>
        </div>
        <div>
          <b>{t.rankToday(sm.venue_rank_today)}<small>{t.rankUnit}</small></b>
          <span>{t.todayAt(venue)}</span>
        </div>
      </div>
      {sm.claim ? (
        <div className="done-claim">
          {sm.claim.text}
          <span>{t.claimSource}{sm.claim.source}</span>
        </div>
      ) : (
        <div className="done-tip">{t.tip}{fact}</div>
      )}
      {!session.user?.is_member && (
        <button className="u-member done-cta" onClick={session.openLogin}>
          {t.guestSaveCta} ›
        </button>
      )}
    </div>
  );
}
