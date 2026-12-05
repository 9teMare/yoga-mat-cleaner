"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { fmtDistance } from "@/lib/geo";
import { useL } from "@/lib/i18n";
import type { VenueSummary } from "@/lib/userApi";

/**
 * Simulated map (no map SDK / API key): venues are placed by their real coordinates on a stylised,
 * procedurally drawn city background. Drag to pan, +/- (or mouse wheel) to zoom. Labelled "示意地图".
 */

const W = 1000;
const H = 1400; // ~ phone card aspect; rendered with "slice" so it always fills the card
const PAD = 170;

type Pt = { lat: number; lng: number };

function mulberry32(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function tone(score: number | null) {
  if (score == null) return "#9aa0a6";
  return score >= 90 ? "#14b8a6" : score >= 75 ? "#3b9be6" : score >= 60 ? "#ff9f0a" : "#f5483b";
}

/** Fit all points into the W x H canvas (equirectangular, lng scaled by cos(lat)). */
function useProjection(points: Pt[]) {
  return useMemo(() => {
    const lats = points.map((p) => p.lat);
    const lngs = points.map((p) => p.lng);
    const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const k = Math.cos((midLat * Math.PI) / 180);
    const minX = Math.min(...lngs) * k, maxX = Math.max(...lngs) * k;
    const minY = Math.min(...lats), maxY = Math.max(...lats);
    const spanX = Math.max(maxX - minX, 0.004), spanY = Math.max(maxY - minY, 0.004);
    const scale = Math.min((W - 2 * PAD) / spanX, (H - 2 * PAD) / spanY); // px per degree (lat)
    const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    const project = (p: Pt) => ({ x: W / 2 + (p.lng * k - cx) * scale, y: H / 2 - (p.lat - cy) * scale });
    const kmPerPx = 111.32 / scale;
    return { project, kmPerPx };
  }, [points]);
}

function Background({ seed }: { seed: number }) {
  // a stable, pseudo-random city: water on one side, parks, a road grid with a few arterials
  const el = useMemo(() => {
    const r = mulberry32(seed);
    const minor: string[] = [];
    const major: string[] = [];
    const ext = 1400; // drawn beyond the canvas so panning reveals more city
    for (let x = -ext; x < W + ext; x += 70 + r() * 60) minor.push(`M${x + r() * 20},${-ext} L${x - 60 + r() * 120},${H + ext}`);
    for (let y = -ext; y < H + ext; y += 70 + r() * 60) minor.push(`M${-ext},${y + r() * 20} L${W + ext},${y - 60 + r() * 120}`);
    for (let i = 0; i < 4; i++) {
      const y = H * (0.15 + 0.23 * i) + r() * 60;
      major.push(`M${-ext},${y} C${W * 0.3},${y - 80 + r() * 160} ${W * 0.7},${y - 80 + r() * 160} ${W + ext},${y + r() * 40}`);
    }
    for (let i = 0; i < 3; i++) {
      const x = W * (0.2 + 0.3 * i) + r() * 60;
      major.push(`M${x},${-ext} C${x - 60 + r() * 120},${H * 0.4} ${x - 60 + r() * 120},${H * 0.6} ${x + r() * 40},${H + ext}`);
    }
    const parks = Array.from({ length: 7 }, () => ({ x: -200 + r() * (W + 400), y: -200 + r() * (H + 400), w: 80 + r() * 160, h: 60 + r() * 130 }));
    return { minor, major, parks };
  }, [seed]);

  return (
    <g>
      <rect x={-3000} y={-3000} width={W + 6000} height={H + 6000} className="mm-land" />
      <path className="mm-water" d={`M-3000,${H * 0.78} C${W * 0.2},${H * 0.7} ${W * 0.35},${H * 0.95} ${W * 0.55},${H * 1.05} L${W * 0.6},${H + 3000} L-3000,${H + 3000} Z`} />
      {el.parks.map((p, i) => (
        <rect key={i} x={p.x} y={p.y} width={p.w} height={p.h} rx={28} className="mm-park" />
      ))}
      {el.minor.map((d, i) => (
        <path key={`m${i}`} d={d} className="mm-road-minor" />
      ))}
      {el.major.map((d, i) => (
        <path key={`M${i}`} d={d} className="mm-road-major" />
      ))}
    </g>
  );
}

export default function MiniMap({
  venues,
  me,
  center,
  selected,
  onSelect,
  onOpen,
}: {
  venues: VenueSummary[];
  me: Pt | null;
  center: Pt;
  selected: string | null;
  onSelect: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const L = useL();
  const { t } = L;
  const points = useMemo(() => [...venues.map((v) => ({ lat: v.lat, lng: v.lng })), me ?? center], [venues, me, center]);
  const { project, kmPerPx } = useProjection(points);
  const [view, setView] = useState({ s: 1, tx: 0, ty: 0 });
  const boxRef = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 360, h: 560 });
  const drag = useRef<{ x: number; y: number; tx: number; ty: number; moved: boolean } | null>(null);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // preserveAspectRatio="xMidYMid slice": one canvas unit = pxPerUnit screen pixels
  const pxPerUnit = Math.max(box.w / W, box.h / H);
  const unitsPerPx = () => 1 / pxPerUnit;

  const zoom = (f: number) =>
    setView((v) => {
      const s = Math.min(4, Math.max(0.6, v.s * f));
      // zoom around canvas centre
      const k = s / v.s;
      return { s, tx: W / 2 - (W / 2 - v.tx) * k, ty: H / 2 - (H / 2 - v.ty) * k };
    });

  const scr = (p: Pt) => {
    const { x, y } = project(p);
    return { x: x * view.s + view.tx, y: y * view.s + view.ty };
  };

  // scale bar: pick a round distance close to 160px on the canvas
  const kmPerUnit = kmPerPx / view.s;
  const nice = [0.2, 0.5, 1, 2, 5, 10].find((d) => d / kmPerUnit >= 110) ?? 10;
  const barLen = nice / kmPerUnit;

  const sel = venues.find((v) => v.id === selected) ?? null;
  const mePt = scr(me ?? center);
  const ordered = [...venues].sort((a, b) => (a.id === selected ? 1 : 0) - (b.id === selected ? 1 : 0)); // selected on top

  return (
    <div className="mm" ref={boxRef}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="xMidYMid slice"
        className="mm-svg"
        onPointerDown={(e) => (drag.current = { x: e.clientX, y: e.clientY, tx: view.tx, ty: view.ty, moved: false })}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          const dx = (e.clientX - d.x) * unitsPerPx();
          const dy = (e.clientY - d.y) * unitsPerPx();
          if (Math.abs(dx) + Math.abs(dy) > 8) d.moved = true;
          if (d.moved) setView((v) => ({ ...v, tx: d.tx + dx, ty: d.ty + dy }));
        }}
        onPointerUp={() => setTimeout(() => (drag.current = null), 0)}
        onPointerLeave={() => (drag.current = null)}
        onWheel={(e) => zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15)}
      >
        <g transform={`translate(${view.tx} ${view.ty}) scale(${view.s})`}>
          <Background seed={7} />
        </g>

        {/* me */}
        <g transform={`translate(${mePt.x} ${mePt.y})`}>
          <circle r={34} className="mm-me-pulse" />
          <circle r={13} className="mm-me" />
        </g>

        {ordered.map((v) => {
          const p = scr(v);
          const on = v.id === selected;
          const c = tone(v.score);
          return (
            <g
              key={v.id}
              transform={`translate(${p.x} ${p.y}) scale(${on ? 1.25 : 1})`}
              className="mm-pin"
              onClick={() => !drag.current?.moved && onSelect(v.id)}
            >
              <path d="M0,0 C-10,-22 -36,-38 -36,-64 A36,36 0 1 1 36,-64 C36,-38 10,-22 0,0 Z" fill={c} opacity={v.demo ? 0.85 : 1} stroke="#fff" strokeWidth={5} />
              <text y={-56} textAnchor="middle" className="mm-pin-text">
                {v.stars != null ? v.stars.toFixed(1) : "--"}
              </text>
              {on && (
                <text y={-118} textAnchor="middle" className="mm-pin-label">
                  {L.venueName(v).split(" · ")[0]}
                </text>
              )}
            </g>
          );
        })}
      </svg>

      <div className="mm-badge">{t.mapBadge}</div>
      <div className="mm-zoom">
        <button onClick={() => zoom(1.3)} aria-label="+">＋</button>
        <button onClick={() => zoom(1 / 1.3)} aria-label="-">－</button>
        <button onClick={() => setView({ s: 1, tx: 0, ty: 0 })} aria-label="reset">◎</button>
      </div>
      <div className="mm-scale">
        <div style={{ width: barLen * pxPerUnit }} />
        <span>{nice < 1 ? `${nice * 1000} m` : `${nice} km`}</span>
      </div>

      {sel && (
        <button className="mm-card" onClick={() => onOpen(sel.id)}>
          <div className="mm-card-main">
            <div className="venue-name">
              {L.venueName(sel)}
              {sel.demo && <span className="tag">{t.demoTag}</span>}
            </div>
            <div className="venue-sub">
              <span className="pill">{L.venueType(sel)}</span>
              {sel.distance_km != null && <span>{fmtDistance(sel.distance_km)}</span>}
              <span>· {sel.available ? t.freeCount(sel.available) : t.noFree}</span>
            </div>
          </div>
          <div className="mm-card-score" style={{ color: tone(sel.score) }}>
            {sel.stars != null ? sel.stars.toFixed(1) : "--"}
            <span>{t.view}</span>
          </div>
        </button>
      )}
    </div>
  );
}
