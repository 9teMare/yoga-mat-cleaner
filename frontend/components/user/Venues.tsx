"use client";

import { useCallback, useEffect, useState } from "react";
import { Card } from "@/components/ui";
import MiniMap from "./MiniMap";
import { amapNavUrl, fmtDistance, locate } from "@/lib/geo";
import { ago, venueApi, type VenueDetail, type VenueSummary } from "@/lib/userApi";

function gradeTone(score: number | null) {
  if (score == null) return "none";
  return score >= 90 ? "a" : score >= 75 ? "b" : score >= 60 ? "c" : "d";
}

function Stars({ value }: { value: number | null }) {
  const v = value ?? 0;
  return (
    <span className="stars" aria-label={`${v} 分`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <span key={i} className="star">
          <span className="star-fill" style={{ width: `${Math.max(0, Math.min(1, v - i + 1)) * 100}%` }}>★</span>★
        </span>
      ))}
    </span>
  );
}

export function ScoreBadge({ v, big = false }: { v: VenueSummary; big?: boolean }) {
  return (
    <div className={`score ${big ? "big" : ""} tone-${gradeTone(v.score)}`}>
      <div className="score-num">{v.stars != null ? v.stars.toFixed(1) : "--"}</div>
      <div className="score-meta">
        <Stars value={v.stars} />
        <span>清洁评分 · {v.grade}</span>
      </div>
    </div>
  );
}

type Pos = { lat: number; lng: number } | null;

export function VenuesView({ openVenue, pos, setPos }: { openVenue: (id: string) => void; pos: Pos | undefined; setPos: (p: Pos) => void }) {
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
    if (!p) setErr("定位失败：请在浏览器/微信设置中允许定位");
  };

  const shown = list ? [...list].sort((a, b) => (sort === "score" ? (b.score ?? -1) - (a.score ?? -1) : 0)) : null;

  return (
    <div className="page">
      <header className="home-header">
        <div className="home-title">附近门店</div>
        <div className="home-sub">
          {locating ? "定位中…" : pos ? "按距离你最近排序" : "未获取定位，按默认位置（深圳南山）排序"}
          {!locating && !pos && (
            <button className="u-inline" onClick={retry}>
              重新定位
            </button>
          )}
        </div>
      </header>
      <div className="seg-row">
        <div className="seg">
          <button className={mode === "list" ? "on" : ""} onClick={() => setMode("list")}>列表</button>
          <button className={mode === "map" ? "on" : ""} onClick={() => setMode("map")}>地图</button>
        </div>
        {mode === "list" && (
          <div className="seg">
            <button className={sort === "distance" ? "on" : ""} onClick={() => setSort("distance")}>离我最近</button>
            <button className={sort === "score" ? "on" : ""} onClick={() => setSort("score")}>评分最高</button>
          </div>
        )}
      </div>
      {err && <div className="banner danger">{err}</div>}
      {!shown && !err && <div className="empty">加载中…</div>}
      {mode === "map" && list && center && (
        <MiniMap venues={list} me={pos ?? null} center={center} selected={selected} onSelect={setSelected} onOpen={openVenue} />
      )}
      {mode === "list" && shown?.map((v) => (
        <button key={v.id} className="venue-card" onClick={() => openVenue(v.id)}>
          <div className="venue-top">
            <div className="venue-main">
              <div className="venue-name">
                {v.name}
                {v.demo && <span className="tag">演示数据</span>}
              </div>
              <div className="venue-sub">
                <span className="pill">{v.type}</span>
                {v.distance_km != null && <span>{fmtDistance(v.distance_km)}</span>}
                <span>· {v.address}</span>
              </div>
            </div>
            <ScoreBadge v={v} />
          </div>
          <div className="venue-bottom">
            <span className={v.available ? "u-ok" : "muted"}>
              {v.machines} 台清洁机 · {v.available ? `${v.available} 台空闲` : v.online ? "全部使用中" : "暂不可用"}
            </span>
            <span className="muted">最近清洁 {ago(v.last_cleaned_at)}</span>
          </div>
        </button>
      ))}
      <p className="footnote">清洁评分由近 7 天清洁频次、完成率、设备在线率和用户评价综合计算</p>
    </div>
  );
}

export function VenueView({ id, pos, back, openMachine }: { id: string; pos: Pos | undefined; back: () => void; openMachine: (deviceId: string) => void }) {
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
    const t = setInterval(load, 4000); // live machine status
    return () => clearInterval(t);
  }, [id, pos]);

  if (!v) return <div className="page"><div className="empty">{err || "加载中…"}</div></div>;

  return (
    <div className="page">
      <div className="navbar">
        <div className="navbar-side">
          <button className="icon-btn" onClick={back} aria-label="返回">‹</button>
        </div>
        <div className="navbar-title">门店详情</div>
        <div className="navbar-side" />
      </div>

      <Card>
        <div className="venue-name big">
          {v.name}
          {v.demo && <span className="tag">演示数据</span>}
        </div>
        <div className="venue-sub">
          <span className="pill">{v.type}</span>
          <span>营业 {v.hours}</span>
          {v.distance_km != null && <span>· 距你 {fmtDistance(v.distance_km)}</span>}
        </div>
        <div className="venue-addr">{v.address}</div>
        <a className="u-nav" href={amapNavUrl(v.lat, v.lng, v.name)} target="_blank" rel="noreferrer">
          高德地图导航 ›
        </a>
      </Card>

      <Card>
        <ScoreBadge v={v} big />
        <div className="breakdown">
          {v.score_breakdown.map((b) => (
            <div key={b.key} className="bd-row">
              <span className="bd-label">{b.label}</span>
              <div className="bd-bar">
                <div style={{ width: `${b.value ?? 0}%` }} />
              </div>
              <span className="bd-val">{b.value == null ? "暂无" : b.value}</span>
            </div>
          ))}
        </div>
        <div className="bd-facts">
          <div><b>{v.completed_7d}</b><span>近 7 天清洁</span></div>
          <div><b>{v.completion_rate == null ? "--" : `${Math.round(v.completion_rate * 100)}%`}</b><span>完成率</span></div>
          <div><b>{v.rating_avg == null ? "--" : v.rating_avg.toFixed(1)}</b><span>{v.rating_count} 人评价</span></div>
        </div>
        <div className="muted" style={{ marginTop: 10 }}>最近一次清洁：{ago(v.last_cleaned_at)}</div>
      </Card>

      <div className="group-title">清洁机</div>
      <Card className="list">
        {v.demo || !v.devices ? (
          <div className="list-row muted">演示门店，暂不支持下单</div>
        ) : (
          v.devices.map((d) => (
            <button key={d.device_id} className="list-row" onClick={() => openMachine(d.device_id)}>
              <span className={`dot ${d.online ? (d.available ? "on" : "") : ""}`} />
              <span className="list-title">清洁机 {d.device_id}</span>
              <span className={`list-value ${d.available ? "u-ok" : ""}`}>
                {!d.online ? "离线" : d.available ? "空闲 · 去使用" : `使用中 · 剩余 ${d.remaining_time}s`}
              </span>
            </button>
          ))
        )}
      </Card>
    </div>
  );
}

export function RatePanel({ orderId, initial, onRated }: { orderId: string; initial?: number | null; onRated?: () => void }) {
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
      <div className="card-title">{saved ? "感谢评价！" : "这次清洁效果怎么样？"}</div>
      <div className="rate-stars">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} disabled={busy} className={n <= stars ? "on" : ""} onClick={() => submit(n)} aria-label={`${n} 星`}>
            ★
          </button>
        ))}
      </div>
      <div className="muted">你的评价会计入门店的清洁评分</div>
    </Card>
  );
}
