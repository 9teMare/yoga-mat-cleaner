// Inline line icons (24x24, stroke = currentColor). No icon font / external assets.

type P = { size?: number; className?: string };
const base = (size = 24) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
});

export const IconBack = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M15 5l-7 7 7 7" /></svg>
);
export const IconMore = ({ size, className }: P) => (
  <svg {...base(size)} className={className} fill="currentColor" stroke="none">
    <circle cx="5" cy="12" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="19" cy="12" r="1.8" />
  </svg>
);
export const IconChevron = ({ size = 18, className }: P) => (
  <svg {...base(size)} className={className}><path d="M9 6l6 6-6 6" /></svg>
);
export const IconPlay = ({ size, className }: P) => (
  <svg {...base(size)} className={className} fill="currentColor" stroke="none"><path d="M8 5.5v13a1 1 0 001.5.86l10.5-6.5a1 1 0 000-1.72L9.5 4.64A1 1 0 008 5.5z" /></svg>
);
export const IconPause = ({ size, className }: P) => (
  <svg {...base(size)} className={className} fill="currentColor" stroke="none">
    <rect x="6.5" y="5" width="4" height="14" rx="1.2" /><rect x="13.5" y="5" width="4" height="14" rx="1.2" />
  </svg>
);
export const IconStop = ({ size, className }: P) => (
  <svg {...base(size)} className={className} fill="currentColor" stroke="none"><rect x="6" y="6" width="12" height="12" rx="2.5" /></svg>
);
export const IconRefresh = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M20 11a8 8 0 10-2.3 5.7M20 5v6h-6" /></svg>
);
export const IconWrench = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M14.7 6.3a4 4 0 00-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 005.4-5.4l-2.5 2.5-2.5-2.5 2.5-2.5z" /></svg>
);
export const IconDrop = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M12 3.5c3 4 6 7.2 6 10.5a6 6 0 01-12 0c0-3.3 3-6.5 6-10.5z" /></svg>
);
export const IconThermo = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M10 14.5V5a2 2 0 114 0v9.5a4 4 0 11-4 0z" /><path d="M12 9v7" /></svg>
);
export const IconWifi = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M2.5 9a14 14 0 0119 0M5.5 12.5a9.5 9.5 0 0113 0M8.7 16a5 5 0 016.6 0" /><circle cx="12" cy="19.5" r="1" fill="currentColor" /></svg>
);
export const IconFan = ({ size, className }: P) => (
  <svg {...base(size)} className={className}>
    <circle cx="12" cy="12" r="2" />
    <path d="M12 10c0-4 1-6 3-6s3 2 1 4-4 2-4 2zM14 12c4 0 6 1 6 3s-2 3-4 1-2-4-2-4zM12 14c0 4-1 6-3 6s-3-2-1-4 4-2 4-2zM10 12c-4 0-6-1-6-3s2-3 4-1 2 4 2 4z" />
  </svg>
);
export const IconBolt = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M13 3L5 13.5h6L10 21l8-10.5h-6L13 3z" /></svg>
);
export const IconLeaf = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M5 19c0-8 5-13 14-14-1 9-6 14-14 14zM5 19l7-7" /></svg>
);
export const IconSparkle = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3zM19 16l.7 1.8 1.8.7-1.8.7L19 21l-.7-1.8-1.8-.7 1.8-.7L19 16z" /></svg>
);
export const IconClock = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></svg>
);
export const IconList = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M9 6h11M9 12h11M9 18h11" /><circle cx="4.5" cy="6" r="1" /><circle cx="4.5" cy="12" r="1" /><circle cx="4.5" cy="18" r="1" /></svg>
);
export const IconInfo = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 8h.01" /></svg>
);
export const IconAlert = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M12 4l9 16H3l9-16zM12 10v4M12 17h.01" /></svg>
);
export const IconMic = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0013 0M12 17.5V21" /></svg>
);
export const IconKeyboard = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><rect x="3" y="6" width="18" height="12" rx="2.5" /><path d="M7 10h.01M10.5 10h.01M14 10h.01M17.5 10h.01M8 14h8" /></svg>
);
export const IconClose = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M6 6l12 12M18 6L6 18" /></svg>
);
export const IconSpeaker = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5H4zM15.5 9a4 4 0 010 6M18 6.5a7.5 7.5 0 010 11" /></svg>
);
export const IconSend = ({ size, className }: P) => (
  <svg {...base(size)} className={className}><path d="M4 12l16-8-6 16-2.5-6.5L4 12z" /></svg>
);
