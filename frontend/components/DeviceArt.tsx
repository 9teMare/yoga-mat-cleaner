// Stylised illustration of the cleaner (original artwork). `active` animates the mat + water drops.

export default function DeviceArt({ size = 160, active = false, dim = false, tight = false }: { size?: number; active?: boolean; dim?: boolean; tight?: boolean }) {
  // tight: crop the empty band above the machine (where the water drops animate) so the drawing is optically centred
  const vb = tight && !active ? { y: 30, h: 115 } : { y: 0, h: 150 };
  return (
    <svg width={size} height={(size * vb.h) / 200} viewBox={`0 ${vb.y} 200 ${vb.h}`} className={`device-art ${active ? "active" : ""} ${dim ? "dim" : ""}`} aria-hidden>
      <defs>
        <linearGradient id="da-body" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#e6e9ec" />
        </linearGradient>
        <linearGradient id="da-mat" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#7fd8cf" />
          <stop offset="1" stopColor="#3fbfb2" />
        </linearGradient>
        <radialGradient id="da-shadow" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#000" stopOpacity="0.18" />
          <stop offset="1" stopColor="#000" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="100" cy="136" rx="82" ry="9" fill="url(#da-shadow)" />
      {/* mat coming out of the front slot */}
      <g className="da-mat">
        <path d="M30 118 L170 118 L188 132 L12 132 Z" fill="url(#da-mat)" />
        <path d="M30 118 L170 118" stroke="#2aa79b" strokeWidth="1.5" />
      </g>
      {/* body */}
      <rect x="28" y="40" width="144" height="80" rx="22" fill="url(#da-body)" stroke="#d5dadf" />
      <rect x="40" y="104" width="120" height="6" rx="3" fill="#cfd5db" />
      {/* top slot */}
      <rect x="48" y="40" width="104" height="8" rx="4" fill="#cfd5db" />
      {/* display */}
      <rect x="76" y="62" width="48" height="24" rx="8" fill="#1f2a30" />
      <circle className="da-led" cx="100" cy="74" r="4" />
      {/* water drops */}
      <g className="da-drops" fill="#5cc8bd">
        <path d="M70 22c3 4 5 6 5 9a5 5 0 01-10 0c0-3 2-5 5-9z" />
        <path d="M100 12c3 4 5 6 5 9a5 5 0 01-10 0c0-3 2-5 5-9z" />
        <path d="M130 22c3 4 5 6 5 9a5 5 0 01-10 0c0-3 2-5 5-9z" />
      </g>
    </svg>
  );
}
