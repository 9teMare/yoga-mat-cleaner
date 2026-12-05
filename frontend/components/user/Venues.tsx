"use client";

import { useCallback, useEffect, useState } from "react";
import { Card } from "@/components/ui";
import MiniMap from "./MiniMap";
import { fmtDistance, locate } from "@/lib/geo";
import { useL } from "@/lib/i18n";
import { venueApi, type VenueDetail, type VenueSummary } from "@/lib/userApi";

function gradeTone(score: number | null) {
  if (score == null) return "none";
  return score >= 90 ? "a" : score >= 75 ? "b" : score >= 60 ? "c" : "d";
}

function Stars({ value }: { value: number | null }) {
  const v = value ?? 0;
  return (
    <span className="stars" aria-label={`${v}`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <span key={i} className="star">
          <span className="star-fill" style={{ width: `${Math.max(0, Math.min(1, v - i + 1)) * 100}%` }}>★</span>★
        </span>
      ))}
    </span>
  );
}

export function ScoreBadge({ v, big = false }: { v: VenueSummary; big?: boolean }) {
  const { t } = useL();
  return (
    <div className={`score ${big ? "big" : ""} tone-${gradeTone(v.score)}`}>
      <div className="score-num">{v.stars != null ? v.stars.toFixed(1) : "--"}</div>
      <div className="score-meta">
        <Stars value={v.stars} />
        <span>{t.cleanScore} · {t.grades[v.grade_key] ?? v.grade}</span>
      </div>
    </div>
  );
}

type Pos = { lat: number; lng: number } | null;

export function VenuesView({ openVenue, pos, setPos, account }: { openVenue: (id: string) => void; pos: Pos | undefined; setPos: (p: Pos) => void; account?: React.ReactNode }) {
  const L = useL();
  const { t } = L;
  const [list, setList] = useState<VenueSummary[] | null>(null);
  const [err, setErr] = useState("");
  const [locating, setLocating] = useState(pos === undefined);
  const [sort, setSort] = useState<"distance" | "score">("distance");
  const [mode, setMode] = useState<"list" | "map">("list");
  const [center, setCenter] = useState<{ lat: number; lng: number } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async (p: Pos) => {
    try {
      const r = await venueApi.nearby(p);
      setList(r.venues);
      setCenter(r.center);
      setSelected((cur) => cur ?? r.venues[0]?.id ?? null); // nearest venue preselected on the map
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
  }, []);

  useEffect(() => {
    if (pos !== undefined) {
      load(pos);
      return;
    }
    locate().then((p) => {
      setPos(p);
      setLocating(false);
      load(p);
    });
  }, [pos, setPos, load]);

  const retry = async () => {
    setLocating(true);
    const p = await locate();
    setLocating(false);
    setPos(p);
    if (!p) setErr(t.locateFailed);
  };

  const shown = list ? [...list].sort((a, b) => (sort === "score" ? (b.score ?? -1) - (a.score ?? -1) : 0)) : null;

  return (
    <div className="page">
      <header className="home-header">
        <div className="home-title-row">
          <div className="home-title">{t.nearbyTitle}</div>
          {account}
        </div>
        <div className="home-sub">
          {locating ? t.locating : pos ? t.sortedByDistance : t.noLocation}
          {!locating && !pos && (
            <button className="u-inline" onClick={retry}>
              {t.relocate}
            </button>
          )}
        </div>
      </header>
      <div className="seg-row">
        <div className="seg">
          <button className={mode === "list" ? "on" : ""} onClick={() => setMode("list")}>{t.list}</button>
          <button className={mode === "map" ? "on" : ""} onClick={() => setMode("map")}>{t.map}</button>
        </div>
        {mode === "list" && (
          <div className="seg">
            <button className={sort === "distance" ? "on" : ""} onClick={() => setSort("distance")}>{t.nearest}</button>
            <button className={sort === "score" ? "on" : ""} onClick={() => setSort("score")}>{t.topRated}</button>
          </div>
        )}
      </div>
      {err && <div className="banner danger">{err}</div>}
      {!shown && !err && <div className="empty">{t.loading}</div>}
      {mode === "map" && list && center && (
        <MiniMap venues={list} me={pos ?? null} center={center} selected={selected} onSelect={setSelected} onOpen={openVenue} />
      )}
      {mode === "list" && shown?.map((v) => (
        <button key={v.id} className="venue-card" onClick={() => openVenue(v.id)}>
          <div className="venue-top">
            <div className="venue-main">
              <div className="venue-name">
                {L.venueName(v)}
                {v.demo && <span className="tag">{t.demoTag}</span>}
              </div>
              <div className="venue-sub">
                <span className="pill">{L.venueType(v)}</span>
                {v.distance_km != null && <span>{fmtDistance(v.distance_km)}</span>}
                <span>· {L.venueAddress(v)}</span>
              </div>
            </div>
            <ScoreBadge v={v} />
          </div>
          <div className="venue-bottom">
            <span className={v.available ? "u-ok" : "muted"}>
              {t.machinesCount(v.machines)} · {v.available ? t.freeCount(v.available) : v.online ? t.allBusy : t.unavailable}
            </span>
            <span className="muted">{t.lastCleaned} {L.ago(v.last_cleaned_at)}</span>
          </div>
        </button>
      ))}
      <p className="footnote">{t.scoreNote}</p>
    </div>
  );
}

export function VenueView({ id, pos, back, openMachine }: { id: string; pos: Pos | undefined; back: () => void; openMachine: (deviceId: string) => void }) {
  const L = useL();
  const { t } = L;
  const [v, setV] = useState<VenueDetail | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    const load = () =>
      venueApi
        .detail(id, pos ?? null)
        .then((d) => {
          setV(d);
          setErr("");
        })
        .catch((e) => setErr(e.message));
    load();
    const timer = setInterval(load, 4000); // live machine status
    return () => clearInterval(timer);
  }, [id, pos]);

  if (!v) return <div className="page"><div className="empty">{err || t.loading}</div></div>;

  return (
    <div className="page">
      <div className="navbar">
        <div className="navbar-side">
          <button className="icon-btn" onClick={back} aria-label={t.back}>‹</button>
        </div>
        <div className="navbar-title">{t.venueDetail}</div>
        <div className="navbar-side" />
      </div>

      <Card>
        <div className="venue-name big">
          {L.venueName(v)}
          {v.demo && <span className="tag">{t.demoTag}</span>}
        </div>
        <div className="venue-sub">
          <span className="pill">{L.venueType(v)}</span>
          <span>{t.hours} {v.hours}</span>
          {v.distance_km != null && <span>· {t.awayFromYou} {fmtDistance(v.distance_km)}</span>}
        </div>
        <div className="venue-addr">{L.venueAddress(v)}</div>
        <a className="u-nav" href={L.navUrl(v.lat, v.lng, L.venueName(v))} target="_blank" rel="noreferrer">
          {t.navigate}
        </a>
      </Card>

      <Card>
        <ScoreBadge v={v} big />
        <div className="breakdown">
          {v.score_breakdown.map((b) => (
            <div key={b.key} className="bd-row">
              <span className="bd-label">{t.breakdown[b.key] ?? b.label}</span>
              <div className="bd-bar">
                <div style={{ width: `${b.value ?? 0}%` }} />
              </div>
              <span className="bd-val">{b.value == null ? t.noData : b.value}</span>
            </div>
          ))}
        </div>
        <div className="bd-facts">
          <div><b>{v.completed_7d}</b><span>{t.recent7d}</span></div>
          <div><b>{v.completion_rate == null ? "--" : `${Math.round(v.completion_rate * 100)}%`}</b><span>{t.completionRate}</span></div>
          <div><b>{v.rating_avg == null ? "--" : v.rating_avg.toFixed(1)}</b><span>{t.reviews(v.rating_count)}</span></div>
        </div>
        <div className="muted" style={{ marginTop: 10 }}>{t.lastCleanFull}{L.ago(v.last_cleaned_at)}</div>
        {v.studio_mats && v.studio_mats.count > 0 && (
          <div className="u-matline">🏷 {t.studioMatsLine(v.studio_mats.count, v.studio_mats.cleaned_today, L.ago(v.studio_mats.last_cleaned_at))}</div>
        )}
      </Card>

      <div className="group-title">{t.machines}</div>
      <Card className="list">
        {v.demo || !v.devices ? (
          <div className="list-row muted">{t.demoNoOrder}</div>
        ) : (
          v.devices.map((d) => (
            <button key={d.device_id} className="list-row" onClick={() => openMachine(d.device_id)}>
              <span className={`dot ${d.online ? (d.available ? "on" : "") : ""}`} />
              <span className="list-title">{t.machineN(d.device_id)}</span>
              <span className={`list-value ${d.available ? "u-ok" : ""}`}>
                {!d.online ? t.offline : d.available ? t.freeGo : t.busyLeft(d.remaining_time)}
              </span>
            </button>
          ))
        )}
      </Card>
    </div>
  );
}

export function RatePanel({ orderId, initial, onRated }: { orderId: string; initial?: number | null; onRated?: () => void }) {
  const { t } = useL();
  const [stars, setStars] = useState<number>(initial ?? 0);
  const [saved, setSaved] = useState<boolean>(!!initial);
  const [busy, setBusy] = useState(false);
  const submit = async (n: number) => {
    setStars(n);
    setBusy(true);
    try {
      await venueApi.rate(orderId, n);
      setSaved(true);
      onRated?.();
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="rate">
      <div className="card-title">{saved ? t.rateThanks : t.rateQ}</div>
      <div className="rate-stars">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} disabled={busy} className={n <= stars ? "on" : ""} onClick={() => submit(n)} aria-label={`${n}`}>
            ★
          </button>
        ))}
      </div>
      <div className="muted">{t.rateNote}</div>
    </Card>
  );
}
