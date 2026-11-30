// Original line illustrations for empty and error states (drawn in code; no external artwork).
import { cn } from "../lib/utils";

export type IllustrationKind = "fleet" | "inbox" | "clear" | "map" | "error" | "camera" | "search";

function Frame({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <svg viewBox="0 0 160 110" className={cn("h-24 w-36", className)} fill="none" aria-hidden>
      <defs>
        <linearGradient id="ill-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--fcs-accent)" />
          <stop offset="1" stopColor="var(--fcs-accent-2)" />
        </linearGradient>
        <radialGradient id="ill-floor" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="var(--fcs-accent)" stopOpacity="0.18" />
          <stop offset="1" stopColor="var(--fcs-accent)" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="80" cy="92" rx="70" ry="14" fill="url(#ill-floor)" />
      {children}
    </svg>
  );
}

export function Illustration({ kind, className }: { kind: IllustrationKind; className?: string }) {
  const s = { stroke: "url(#ill-g)", strokeWidth: 2.2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  const m = { stroke: "var(--fcs-subtle)", strokeWidth: 1.4, strokeLinecap: "round" as const, opacity: 0.6 };
  switch (kind) {
    case "fleet":
      return (
        <Frame className={className}>
          {/* An AGV in isometric-ish outline waiting on a grid. */}
          <path d="M30 80 L80 60 L130 80 L80 100 Z" {...m} />
          <path d="M55 70 L80 60 L105 70" {...m} strokeDasharray="3 4" />
          <path d="M58 62 L82 52 L106 62 L82 72 Z" {...s} />
          <path d="M58 62 V70 L82 80 V72 M106 62 V70 L82 80" {...s} />
          <circle cx="82" cy="46" r="3" {...s} />
          <path d="M82 49 V52" {...s} />
          <path d="M120 30 a10 10 0 0 1 14 0 M116 25 a16 16 0 0 1 22 0" {...m} />
        </Frame>
      );
    case "clear":
      return (
        <Frame className={className}>
          <path d="M80 18 L108 28 V52 C108 70 95 82 80 88 C65 82 52 70 52 52 V28 Z" {...s} />
          <path d="M68 52 L77 61 L94 42" {...s} strokeWidth={3} />
        </Frame>
      );
    case "map":
      return (
        <Frame className={className}>
          <path d="M36 30 L64 22 L96 32 L124 24 V78 L96 86 L64 76 L36 84 Z" {...s} />
          <path d="M64 22 V76 M96 32 V86" {...m} />
          <path d="M48 60 C60 50 70 66 84 54 S108 46 114 50" {...s} strokeDasharray="4 5" />
          <circle cx="114" cy="50" r="4" {...s} />
        </Frame>
      );
    case "camera":
      return (
        <Frame className={className}>
          <rect x="44" y="34" width="60" height="42" rx="8" {...s} />
          <path d="M104 48 L120 40 V70 L104 62" {...s} />
          <circle cx="74" cy="55" r="10" {...m} />
        </Frame>
      );
    case "error":
      return (
        <Frame className={className}>
          <path d="M80 20 L118 84 H42 Z" stroke="#ef4444" strokeWidth={2.2} strokeLinejoin="round" />
          <path d="M80 44 V62 M80 72 V73" stroke="#ef4444" strokeWidth={3} strokeLinecap="round" />
        </Frame>
      );
    case "search":
      return (
        <Frame className={className}>
          <circle cx="72" cy="50" r="22" {...s} />
          <path d="M88 66 L106 84" {...s} strokeWidth={3} />
        </Frame>
      );
    default:
      return (
        <Frame className={className}>
          <path d="M40 54 L54 30 H106 L120 54 V80 H40 Z" {...s} />
          <path d="M40 54 H64 L70 62 H90 L96 54 H120" {...s} />
        </Frame>
      );
  }
}
